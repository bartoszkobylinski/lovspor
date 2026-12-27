"""The ``slug -> (doc_id, record)`` index both corpus readers share.

The live reader (``CorpusReader._load_slug_index``) and a historical
snapshot (``CorpusSnapshot.slug_index``) build their index here so a
current answer and a historical one never disagree about which record a
slug names for any reason other than the state itself.

A slug that more than one current record claims is *ambiguous*: it is left
out of the unique map and kept, with every candidate, in ``ambiguous``.
Looking it up through :meth:`SlugIndex.resolve` raises
:class:`~lovspor.errors.AmbiguousSlugError` naming the candidates (issue
#243). The old first-wins rule served one record and hid the other with
no signal that a second one existed.

**Short names (issue #585).** A slug carries Lovdata's kortform and its
abbreviation (``folketrygdloven-ftrl``), but a person — and a model —
writes ``folketrygdloven § 8-18`` or ``ftrl. § 8-18``. :func:`slugs_named`
resolves an act's short name when it is exact: the kortform without the
abbreviation, or the abbreviation written with its dot. It is never a
prefix, a near miss (``folketrygd`` names nothing) or a number, and a name that
several slugs carry (``skatteloven-sktl`` beside ``skatteloven-2``) is
ambiguous: the callers refuse it with the candidates instead of guessing.
A word is no name because a slug begins or ends with it: the ``REACH`` of
``reach-forskriften`` and the ``ledd.`` of ``…-fjerde-ledd`` name nothing.
"""

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from functools import cached_property
from itertools import chain, pairwise
from typing import NamedTuple

from lovspor.errors import AmbiguousSlugError, CorpusNotFoundError
from lovspor.marked_text import NAME, SLUG_CHARACTER, title_words
from lovspor.rendering.frontmatter import read_frontmatter
from lovspor.storage.manifest import ManifestRecord

SlugEntry = tuple[str, ManifestRecord]

TextOf = Callable[[ManifestRecord], str | None]
"""The Markdown file of a record, or ``None`` when it cannot be read."""
TextsOf = Callable[[list[ManifestRecord]], Iterable[str | None]]
"""The same for some records at once, in their order."""

TokenIn = Callable[[str, str], bool]
"""The slug-token test: whether a slug stands in a lowercased citation as a word."""

_MIN_SHORT_NAME_CHARS = 4
_MIN_ABBREVIATION_CHARS = 3
_ACT = r"(?:lov(?:en|a)?|forskrift(?:en|a)?|reglement(?:et)?|instruks(?:en)?)"
ENDS_LIKE_AN_ACT = re.compile(rf"{_ACT}$")
# Lovdata's abbreviations stand behind the act's name and are short, a name themselves,
# or end in the l of "lov" or in a year (``…loven-aml``, ``…forskriften-sak10``, but not
# ``…forskriften-jordbruksvarer``); or they end in that l behind a consonant
# (``lov-om-forsvunne-personar-fsvl``). The rest have to be known.
_ENDS_IN_AN_ABBREVIATION = re.compile(
    rf"{_ACT}-(?:[^\W\d_][^-]{{0,2}}|[^-]*(?:l|{_ACT}|\d\d))$|[^\W\d_aeiouyæøål]l$"
    r"|-(?:fel|fiskekspal|fosa|pkk|spn|spu)$"
)
_OWN_ABBREVIATION = re.compile(
    rf"(?:\s[\u2013\u2014-]\s+|{_ACT}\s*[(,]\s*)([^\s(),]+?)\.?\)?$", re.IGNORECASE
)
"""``Arbeidsmiljøloven \u2013 aml``, ``Byggteknisk forskrift (TEK17)``: right behind the name of
the act. ``Deleg. til Arbeidstilsynet etter aml.`` mentions the one of another act."""
_HYPHENATED = re.compile(r"(.+)-((?!m)[^\W\d_]-[^\W\d_]l)")
"""``ehandelsloven-e-hl``. The ``m-fl`` of other slugs is "med flere"."""
_SIDE_BY_SIDE = re.compile(r"(?:[^\w;§]|_)*")
_TWO_CUT_SHORT = re.compile(r"(?<![\w.-])([^\W\d_]{2,}\.|(?!for\b)[^\W\d_]{3,}) (?=([^\W\d_]+\.))")
"""``mil. strl.`` and ``mil strl.``, which can be ``milstrl.`` or ``strl.``. In ``§ 5 f. kjl.``
the ``f.`` is "and the following", and ``for skl.`` is not ``forskl.``."""
_BEHIND_A_DOT = r"(?:(?<![^\W\d_]\.)|(?<=\bjf\.)|(?<=\bjfr\.)|(?<=\bcf\.)|(?<=\biht\.))"
"""``mil.strl.`` is another abbreviation than ``strl.``, and ``jf.strl.`` is not."""
_NAME_BEHIND_A_TITLE = re.compile(r"(?:\s*[(\[][^()\[\]]*[)\]])+\W*$")
"""``Lov om arv (arveloven)``."""
_SEVERAL_CLAIM_IT = (
    "a slug several current documents claim; search_laws lists them with their doc_id"
)
_NOT_THERE_YET = (
    "an act the corpus did not hold at that date; get_law_history shows when it first appeared"
)


class SlugIndex(dict[str, SlugEntry]):
    """``slug -> (doc_id, record)`` for every uniquely claimed current slug.

    A plain dict for the consumers that iterate the namespace; the
    collisions live beside it in ``ambiguous``, in manifest order.
    """

    def __init__(self, texts_of: TextsOf = lambda records: [None] * len(records)) -> None:
        super().__init__()
        self.ambiguous: dict[str, list[SlugEntry]] = {}
        self._texts_of = texts_of
        self._short_titles: dict[str, list[str | None]] = {}

    def resolve(self, slug: str) -> SlugEntry | None:
        """The unique entry for ``slug``, ``None`` when no current record
        claims it, :class:`AmbiguousSlugError` when several do."""
        entry = self.get(slug)
        if entry is None and slug in self.ambiguous:
            raise AmbiguousSlugError(_ambiguity_message(slug, self.ambiguous[slug]))
        return entry

    def claims(self, slug: str) -> list[SlugEntry]:
        """The current records that claim ``slug``: none, one or several."""
        return self.ambiguous.get(slug) or ([self[slug]] if slug in self else [])

    def shares_its_title(self, slug: str) -> bool:
        """Whether another act has the title of ``slug`` too, which then tells neither."""
        return self._titles[self[slug][1].title] > 1

    @cached_property
    def _titles(self) -> Counter[str | None]:
        return Counter(record.title for _doc_id, record in self._every())

    def _every(self) -> Iterator[SlugEntry]:
        return chain(self.values(), *self.ambiguous.values())

    def another_is_called(self, title: list[str], slug: str) -> bool:
        """Whether the words of a ``title`` are the whole one of another act, and not of ``slug``.
        The name in brackets behind it is no part of a title."""
        called = self._acts_by_title.get(" ".join(title), [])
        return bool(called) and slug not in called

    @cached_property
    def _acts_by_title(self) -> dict[str, list[str | None]]:
        acts: dict[str, list[str | None]] = {}
        for _doc_id, record in self._every():
            title = _NAME_BEHIND_A_TITLE.sub("", record.title or "")
            acts.setdefault(" ".join(title_words(title)), []).append(record.slug)
        return acts

    def owners_of(self, abbreviation: str, slugs: list[str]) -> list[str]:
        """Those of ``slugs``, which end in ``abbreviation``, whose act has it as its own.

        All of them if the files do not settle it: one says nothing of a short title, or the
        title of another act has the word itself (``fangst av sel`` beside ``Selskapsloven \u2013
        sel``), so that it may be no abbreviation where it stands.
        """
        self.read_short_titles(slugs)
        if any(None in self._short_titles[slug] for slug in slugs):
            return slugs
        own = [slug for slug in slugs if abbreviation in map(_own, self._short_titles[slug])]
        others = [record for slug in slugs if slug not in own for _, record in self.claims(slug)]
        written_out = any(abbreviation in _words(record.title or "") for record in others)
        return slugs if own and written_out else own

    def read_short_titles(self, slugs: Iterable[str]) -> None:
        """Read what the files of ``slugs`` have for a short title: each file once, and all that
        are new at once, since a past state starts a process to read any."""
        new = [slug for slug in dict.fromkeys(slugs) if slug not in self._short_titles]
        entries = [(slug, record) for slug in new for _doc_id, record in self.claims(slug)]
        texts = self._texts_of([record for _slug, record in entries]) if entries else []
        titles: dict[str, list[str | None]] = {slug: [] for slug in new}
        for (slug, _record), text in zip(entries, texts, strict=True):
            titles[slug].append(_short_title(text or ""))
        self._short_titles |= titles


def _short_title(text: str) -> str | None:
    """The short title in a file, empty when it says that there is none."""
    fields = read_frontmatter(text)
    return str(fields["short_title"] or "") if "short_title" in fields else None


def _own(short_title: str | None) -> str | None:
    found = _OWN_ABBREVIATION.search(short_title or "")
    return found[1].lower() if found else None


def _words(title: str) -> list[str]:
    return re.findall(r"[^\W_]+", title.lower())


def build_slug_index(
    documents: Mapping[str, ManifestRecord],
    text_of: TextOf = lambda _record: None,
    texts_of: TextsOf | None = None,
) -> SlugIndex:
    """Index the current, slugged records of one manifest. Their files say which act has an
    abbreviation as its own; ``texts_of`` reads many of them faster than ``text_of``."""
    index = SlugIndex(texts_of or (lambda records: map(text_of, records)))
    claims: dict[str, list[SlugEntry]] = {}
    for doc_id, record in documents.items():
        if record.status != "current" or record.slug is None:
            continue
        claims.setdefault(record.slug, []).append((doc_id, record))
    for slug, entries in claims.items():
        if len(entries) == 1:
            index[slug] = entries[0]
        else:
            index.ambiguous[slug] = entries
    return index


def _ambiguity_message(slug: str, entries: list[SlugEntry]) -> str:
    # No MCP tool takes a doc_id (checked 2026-09-23), so the only honest
    # pointer is the tool that shows both records side by side.
    candidates = ", ".join(f"{doc_id} ({record.doc_type})" for doc_id, record in entries)
    return (
        f"slug {slug!r} names {len(entries)} current documents: {candidates}; "
        f"no tool accepts a doc_id yet, so none of them can be fetched by slug — "
        f"search_laws lists them all with their doc_id and dataset"
    )


def slugs_named(slugs: Collection[str], name: str, index: SlugIndex | None = None) -> list[str]:
    """The slugs an exact short name identifies (#585), in namespace order.

    ``name`` is the slug itself, the kortform without Lovdata's abbreviation
    (``folketrygdloven`` names ``folketrygdloven-ftrl``), or the abbreviation
    written with its dot (``ftrl.``). Short tokens are words, not names, and so
    is what does not look like a name or an abbreviation; the slug itself always
    counts. ``17a.`` is a number at the end of a sentence, though a slug may end in it.

    ``index`` knows whose abbreviation it is; without one it names every act that ends in it.
    """
    key, named, ending = _slugs_called(slugs, name)
    return named or (ending if index is None else index.owners_of(key, ending))


def _slugs_called(slugs: Collection[str], name: str) -> tuple[str, list[str], list[str]]:
    """``name`` as a slug has it, the slugs that it names, and if there are none, those that end
    in it as an abbreviation, whosever that is."""
    key = name.lower().rstrip(".")
    abbreviated = name.endswith(".") and not key[:1].isdigit()
    if len(key) < (_MIN_ABBREVIATION_CHARS if abbreviated else _MIN_SHORT_NAME_CHARS):
        return key, [], []
    named = [slug for slug in slugs if slug.startswith(key) and _is_name(key, slug)]
    if named or not abbreviated:
        return key, named, []
    ending = [slug for slug in slugs if slug.endswith(f"-{key}") and _parted(slug)[1] == key]
    # One slug that shows it is an abbreviation keeps every other: fewer would be a guess.
    return key, [], ending if any(map(_ENDS_IN_AN_ABBREVIATION.search, ending)) else []


def _is_name(key: str, slug: str) -> bool:
    """Whether ``key`` is ``slug`` itself, or a name that leaves off its last part.

    A name of one word must end like that of an act, unless only a number is left
    off (``tolltariffen-2026``).
    """
    if key == slug:
        return True
    kortform, left_off = _parted(slug)
    if kortform != key:
        return False
    return "-" in key or left_off.isdigit() or ENDS_LIKE_AN_ACT.search(key) is not None


def _parted(slug: str) -> tuple[str, str]:
    """The kortform in a slug, and its last part, which is the abbreviation if it has one."""
    kortform, _, last = slug.rpartition("-")
    hyphenated = _HYPHENATED.fullmatch(slug) if last.endswith("l") else None
    return (hyphenated[1], hyphenated[2]) if hyphenated else (kortform, last)


def abbreviation_in(slug: str) -> str | None:
    """``aml`` of ``arbeidsmiljøloven-aml``: the one that stands behind the name of the act."""
    kortform, last = _parted(slug)
    is_one = ENDS_LIKE_AN_ACT.search(kortform) and _ENDS_IN_AN_ABBREVIATION.search(slug)
    return last if is_one else None


def short_name_entry(index: SlugIndex, name: str) -> SlugEntry | None:
    """The one entry an exact short name identifies; ``None`` when none does.

    Several is a refusal naming them all, and a slug several records claim
    (``index.ambiguous``) counts as one of them: a short name is resolved
    only when it cannot pick the wrong act, and never hides a collision.
    """
    named = slugs_named([*index, *index.ambiguous], name, index)
    if len(named) > 1:
        raise CorpusNotFoundError(
            f"short name {name!r} names {len(named)} laws: {', '.join(named)}; "
            f"cite the canonical slug"
        )
    return index.resolve(named[0]) if named else None


class CitedNames(NamedTuple):
    """The names of acts in one citation. Each means the same throughout the citation.

    A slug means its act and counts before any short name (#585), which can mean several.
    """

    acts: Mapping[str, list[str]]
    """The acts that each name can mean, by their slugs."""
    slugs: Mapping[str, str]
    """The names that are a slug, each with its act."""
    closed: Mapping[str, str]
    """The acts that no ``§`` can be looked up in, each with the reason."""
    then: Mapping[str, str]
    """The slug an act had in the earlier state, for every act that only today's names tell."""
    state: SlugIndex = SlugIndex()
    """The corpus state itself, which knows the titles of its acts."""

    def acts_in(self, text: str) -> tuple[list[str], str | None]:
        """The acts named in ``text``, a lowercased part of the citation, or why none is told.

        The slugs there count, else the short names. The second element is the refusal when
        those mean more than one act, or one of ``closed``; the first is then empty.
        """
        named = self._named_in(text)
        by_slug = dict.fromkeys(self.slugs[name] for name in named if name in self.slugs)
        if by_slug:
            return list(by_slug), None
        named = _by_the_sure_name(named)
        acts = list(dict.fromkeys(act for found in named.values() for act in found))
        if len(acts) > 1:
            return [], _short_name_ambiguity(named)
        if acts and acts[0] in self.closed:
            return [], _closed_act(acts[0], list(named), self.closed[acts[0]])
        return acts, None

    def each_told_in(self, text: str) -> list[str]:
        """Every act that some name in ``text`` means alone, whatever kind of name that is."""
        named = _by_the_sure_name(self._named_in(text))
        return list(dict.fromkeys(acts[0] for acts in named.values() if len(acts) == 1))

    def only(self, act: str) -> "CitedNames":
        """The names of ``act``, none of which means another one."""
        slugs = {name: slug for name, slug in self.slugs.items() if slug == act}
        return self._replace(
            acts={name: [act] for name, acts in self.acts.items() if act in acts}, slugs=slugs
        )

    def _named_in(self, text: str) -> dict[str, list[str]]:
        """The names in ``text``, in their order, with the acts each can mean."""
        places = {name: re.search(as_a_word(name), text) for name in self.acts}
        there = sorted((place.start(), name) for name, place in places.items() if place)
        return {name: self.acts[name] for _place, name in there}

    def name_of(self, act: str) -> str:
        """The first name of ``act``: one of the state before one of today, a slug before others."""
        name = next(name for name, acts in self.acts.items() if act in acts)
        return name.rstrip(".") if name in self.slugs else name


def as_a_word(name: str) -> str:
    """The pattern of ``name`` where it is no part of a longer word."""
    # "strl.-forskriften" is a name of its own.
    before, behind = (
        (_BEHIND_A_DOT, r"(?!-\w)") if name.endswith(".") else ("", f"(?!{SLUG_CHARACTER})")
    )
    return f"(?<!{SLUG_CHARACTER}){before}{re.escape(name)}{behind}"


def names_in(
    slugs: Collection[str],
    citation_lower: str,
    token_in: TokenIn,
    claimed: Collection[str] = (),
) -> CitedNames:
    """The names in a citation that one corpus state knows.

    ``claimed`` are the slugs several records claim, which a name may mean but never
    resolve to.
    """
    acts, own = _read_names([*slugs, *claimed], slugs, citation_lower, token_in)
    state = slugs if isinstance(slugs, SlugIndex) else SlugIndex()
    names = CitedNames(acts, own, dict.fromkeys(claimed, _SEVERAL_CLAIM_IT), {}, state)
    return _settled(names, citation_lower)


def names_then(
    state: SlugIndex, today: SlugIndex, citation_lower: str, token_in: TokenIn
) -> CitedNames:
    """The names in a citation of an earlier state: those of that day, then those of today.

    A name the state knows is never read by the names of today. An act that only today's
    names tell goes by its slug of today, as the citation has it. One the state does not hold
    is a second act beside another one; alone it is a historical negative, and names nothing.
    """
    every = [[*index, *index.ambiguous] for index in (state, today)]
    acts, slugs = _read_names(every[0], state, citation_lower, token_in)
    later, later_slugs = _read_names(every[1], today, citation_lower, token_in)
    found = _ActsThen(state, today, {act for named in acts.values() for act in named})
    later = {name: found.of(named) for name, named in later.items() if name not in acts}
    slugs |= {name: later[name][0] for name in later_slugs if name in later}
    closed = dict.fromkeys(state.ambiguous, _SEVERAL_CLAIM_IT)
    closed |= dict.fromkeys(found.absent, _NOT_THERE_YET)
    names = CitedNames(acts | later, slugs, closed, found.then, state)
    names = _settled(names, citation_lower)
    left = {act for named in names.acts.values() for act in named}
    return names._replace(acts={}) if len(left) == 1 and left <= found.absent else names


class _ActsThen:
    """The acts that have a slug today, found by their ids in an earlier state."""

    def __init__(self, state: SlugIndex, today: SlugIndex, named: Collection[str]) -> None:
        """``named`` are the acts that the citation names as that day."""
        self._state, self._today, self._named = state, today, named
        every = [*state, *state.ambiguous]
        self._held = {doc_id: slug for slug in every for doc_id, _record in state.claims(slug)}
        self.then: dict[str, str] = {}
        self.absent: set[str] = set()

    def of(self, slugs: Iterable[str]) -> list[str]:
        """The acts of some slugs of today, each once."""
        return list(dict.fromkeys(act for slug in slugs for act in self._acts_of(slug)))

    def _acts_of(self, slug: str) -> list[str]:
        held = [self._held.get(doc_id) for doc_id, _record in self._today.claims(slug)]
        if None in held:
            self.absent.add(slug)
        only = held[0] if len(held) == 1 else None
        if only is not None and only in self._state and only not in self._named:
            self.then[slug] = only
            return [slug]
        return [had or slug for had in held]


def _read_names(
    every: Collection[str], unique: Collection[str], citation_lower: str, token_in: TokenIn
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """The names in a citation with every act that each can mean, and those that are a slug.

    Those come first, and first of its acts the one whose slug a name is.
    """
    words = dict.fromkeys(NAME.findall(citation_lower))
    there = [slug for slug in unique if token_in(slug, citation_lower)]
    slugs = {word: slug for word in words if (slug := word.rstrip(".")) in there}
    # A manifest can hold a slug with a character that none of the words has.
    slugs |= {slug: slug for slug in there if slug not in slugs.values()}
    acts = {word: [slug] for word, slug in slugs.items()}
    joined = {
        f"{first} {last}": first.rstrip(".") + last
        for first, last in _TWO_CUT_SHORT.findall(citation_lower)
    }
    index = unique if isinstance(unique, SlugIndex) else None
    named = _named_by({**{word: word for word in words}, **joined}, every, index)
    for name, called in named.items():
        # "mil. strl." is one name only beside "strl.", which is another.
        if called and (name in words or name.rpartition(" ")[2] in acts):
            acts[name] = list(dict.fromkeys([*acts.get(name, ()), *called]))
    return acts, slugs


def _named_by(
    names: Mapping[str, str], slugs: Collection[str], index: SlugIndex | None
) -> dict[str, list[str]]:
    """What :func:`slugs_named` says of each of ``names``, by how the citation writes it."""
    called = {written: _slugs_called(slugs, name) for written, name in names.items()}
    if index is None:
        return {written: named or ending for written, (_key, named, ending) in called.items()}
    index.read_short_titles(chain.from_iterable(ending for _key, _named, ending in called.values()))
    return {
        written: named or index.owners_of(key, ending)
        for written, (key, named, ending) in called.items()
    }


def _settled(names: CitedNames, citation_lower: str) -> CitedNames:
    """``names`` with one act for each slug: its own, or the one the name right beside it means.

    ``forvaltningsloven`` is the slug of one act and a short name of another. In
    ``forvaltningsloven-fvl (forvaltningsloven)`` it means the other: the only act that both
    names can mean.
    """
    acts = {**names.acts, **{name: [act] for name, act in names.slugs.items()}}
    for name, beside in _side_by_side(citation_lower):
        both = [act for act in names.acts.get(name, ()) if act in names.acts.get(beside, ())]
        if name in names.slugs and len(both) == 1:
            acts[name] = both
    slugs = {
        name: act
        for name, act in names.slugs.items()
        if acts[name] == [act] and act not in names.closed
    }
    return names._replace(acts=acts, slugs=slugs)


def _side_by_side(citation_lower: str) -> Iterator[tuple[str, str]]:
    """Every two words with no other word, no ``§`` and no ``;`` between them, both ways."""
    words = [word for word in NAME.finditer(citation_lower) if word[0].strip("-.")]
    for first, second in pairwise(words):
        if _SIDE_BY_SIDE.fullmatch(citation_lower, first.end(), second.start()):
            yield first[0], second[0]
            yield second[0], first[0]


def _closed_act(slug: str, names: list[str], why: str) -> str:
    """Every name in the citation means ``slug``, an act no ``§`` can be looked up in."""
    who = " and ".join(repr(name) for name in names)
    verb = "names" if len(names) == 1 else "name"
    return f"ambiguous citation: {who} {verb} {slug!r}, {why}"


def _by_the_sure_name(named: dict[str, list[str]]) -> dict[str, list[str]]:
    """``arbeidsmiljøloven (aml.)``: the name of one act says which of six ``aml.`` means."""
    sure = {found[0] for found in named.values() if len(found) == 1}
    return {
        name: [slug for slug in found if slug in sure] or found for name, found in named.items()
    }


def _short_name_ambiguity(named: dict[str, list[str]]) -> str:
    if len(named) == 1:
        ((token, slugs),) = named.items()
        return (
            f"ambiguous citation: {token!r} names {len(slugs)} acts: {', '.join(slugs)}; "
            f"cite the canonical slug"
        )
    parts = "; ".join(f"{token!r} names {', '.join(slugs)}" for token, slugs in named.items())
    return f"ambiguous citation: {parts}; cite the canonical slug"
