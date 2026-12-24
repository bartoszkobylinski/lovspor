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
from collections.abc import Callable, Collection, Iterable, Mapping

from lovspor.errors import AmbiguousSlugError, CorpusNotFoundError
from lovspor.storage.manifest import ManifestRecord

SlugEntry = tuple[str, ManifestRecord]

_MIN_SHORT_NAME_CHARS = 4
_MIN_ABBREVIATION_CHARS = 3
# A slug-shaped token with the dot an abbreviation is written with (``ftrl.``).
_NAME_TOKEN = re.compile(r"[a-z0-9æøåäöü-]+\.?")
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


class SlugIndex(dict[str, SlugEntry]):
    """``slug -> (doc_id, record)`` for every uniquely claimed current slug.

    A plain dict for the consumers that iterate the namespace; the
    collisions live beside it in ``ambiguous``, in manifest order.
    """

    def __init__(self) -> None:
        super().__init__()
        self.ambiguous: dict[str, list[SlugEntry]] = {}

    def resolve(self, slug: str) -> SlugEntry | None:
        """The unique entry for ``slug``, ``None`` when no current record
        claims it, :class:`AmbiguousSlugError` when several do."""
        entry = self.get(slug)
        if entry is None and slug in self.ambiguous:
            raise AmbiguousSlugError(_ambiguity_message(slug, self.ambiguous[slug]))
        return entry


def build_slug_index(documents: Mapping[str, ManifestRecord]) -> SlugIndex:
    """Index the current, slugged records of one manifest."""
    index = SlugIndex()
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


def slugs_named(slugs: Iterable[str], name: str) -> list[str]:
    """The slugs an exact short name identifies (#585), in namespace order.

    ``name`` is the slug itself, the kortform without Lovdata's abbreviation
    (``folketrygdloven`` names ``folketrygdloven-ftrl``), or the abbreviation
    written with its dot (``ftrl.``). Short tokens are words, not names, and so
    is what does not look like a name or an abbreviation; the slug itself always
    counts. ``17a.`` is a number at the end of a sentence, though a slug may end in it.
    """
    key = name.lower().rstrip(".")
    abbreviated = name.endswith(".") and not key[:1].isdigit()
    if len(key) < (_MIN_ABBREVIATION_CHARS if abbreviated else _MIN_SHORT_NAME_CHARS):
        return []
    named = [slug for slug in slugs if slug.startswith(key) and _is_name(key, slug)]
    if named or not abbreviated:
        return named
    ending = [
        slug for slug in slugs if slug.endswith(key) and slug.rpartition("-")[1:] == ("-", key)
    ]
    # One slug that shows it is an abbreviation keeps every other: fewer would be a guess.
    return ending if any(_ENDS_IN_AN_ABBREVIATION.search(slug) for slug in ending) else []


def _is_name(key: str, slug: str) -> bool:
    """Whether ``key`` is ``slug`` itself, or a name that leaves off its last part.

    A name of one word must end like that of an act, unless only a number is left
    off (``tolltariffen-2026``).
    """
    if key == slug:
        return True
    kortform, _, left_off = slug.rpartition("-")
    if kortform != key:
        return False
    return "-" in key or left_off.isdigit() or ENDS_LIKE_AN_ACT.search(key) is not None


def short_name_entry(index: SlugIndex, name: str) -> SlugEntry | None:
    """The one entry an exact short name identifies; ``None`` when none does.

    Several is a refusal naming them all, and a slug several records claim
    (``index.ambiguous``) counts as one of them: a short name is resolved
    only when it cannot pick the wrong act, and never hides a collision.
    """
    named = slugs_named([*index, *index.ambiguous], name)
    if len(named) > 1:
        raise CorpusNotFoundError(
            f"short name {name!r} names {len(named)} laws: {', '.join(named)}; "
            f"cite the canonical slug"
        )
    return index.resolve(named[0]) if named else None


def cited_acts(
    slugs: Collection[str],
    citation_lower: str,
    token_in: Callable[[str, str], bool],
    claimed: Collection[str] = (),
) -> tuple[list[str], str | None]:
    """The acts a citation names: its exact slug tokens, else its exact short names.

    ``token_in(slug, citation_lower)`` is the caller's slug-token test;
    ``claimed`` are the slugs several records claim, which a short name may
    name but never resolve to. The second element is the refusal when short
    names name more than one act or a claimed one; the first is then empty.
    """
    candidates = [slug for slug in slugs if token_in(slug, citation_lower)]
    if candidates:
        return candidates, None
    named = _by_the_sure_name(_short_names_in([*slugs, *claimed], citation_lower))
    acts = list(dict.fromkeys(slug for found in named.values() for slug in found))
    if len(acts) > 1:
        return [], _short_name_ambiguity(named)
    if acts and acts[0] in claimed:
        return [], _claimed_slug_ambiguity(acts[0], list(named))
    return acts, None


def names_in(
    index: SlugIndex, citation_lower: str, token_in: Callable[[str, str], bool]
) -> dict[str, list[str]]:
    """``name -> slugs`` for every name in a citation: the acts of ``index`` it can mean.

    :func:`cited_acts` judges the whole citation and refuses two short names. Here each
    is read on its own, so a second act in the text hides none.
    """
    exact = {slug: [slug] for slug in index if token_in(slug, citation_lower)}
    return _short_names_in([*index, *index.ambiguous], citation_lower) | exact


def aliases_in(
    state: SlugIndex, today: SlugIndex, citation_lower: str, token_in: Callable[[str, str], bool]
) -> tuple[dict[str, str], list[str]]:
    """What the names of today in a citation mean in an earlier state that does not know them.

    First the acts by the slug they have today, each with the one it had then. Then the
    acts no § can be looked up in, because the name means several or the state does not
    hold the act: beside another act such a name is a second act, alone it is a
    historical negative. A name the state reads itself comes first and is in neither.
    """
    own = names_in(state, citation_lower, token_in)
    read = {slug for slugs in own.values() for slug in slugs}
    then = {doc_id: slug for slug, (doc_id, _record) in state.items()}
    aliases: dict[str, str] = {}
    unread: dict[str, None] = {}
    for name, slugs in names_in(today, citation_lower, token_in).items():
        if name in own:
            continue
        entry = today.get(slugs[0]) if len(slugs) == 1 else None
        slug = then.get(entry[0]) if entry else None
        if slug is None:
            unread |= dict.fromkeys(slugs)
        elif slug not in read:
            aliases[slugs[0]] = slug
    rest = [slug for slug in unread if slug not in aliases]
    return aliases, rest if len(read) + len(aliases) + len(rest) > 1 else []


def name_in(citation_lower: str, slug: str, token_in: Callable[[str, str], bool]) -> str:
    """The word of a citation that names ``slug``: the slug itself, else a short name."""
    if token_in(slug, citation_lower):
        return slug
    words = _NAME_TOKEN.findall(citation_lower)
    return next((word for word in words if slugs_named([slug], word)), slug)


def _claimed_slug_ambiguity(slug: str, names: list[str]) -> str:
    """Every name in the citation resolved to ``slug``, which several records claim."""
    who = " and ".join(repr(name) for name in names)
    verb = "names" if len(names) == 1 else "name"
    return (
        f"ambiguous citation: {who} {verb} {slug!r}, a slug several current "
        f"documents claim; search_laws lists them with their doc_id"
    )


def _short_names_in(slugs: Collection[str], citation_lower: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for token in _NAME_TOKEN.findall(citation_lower):
        named = slugs_named(slugs, token)
        if named and token not in found:
            found[token] = named
    return found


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
