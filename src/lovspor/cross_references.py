"""What the text of one section refers to: a link to a section, or a ``§`` without a link.

The renderer keeps Lovdata's references as Markdown links:
``[§ 5-2](lov/1969-06-13-26/§5-2)``. The target names the act and the section exactly,
while the words around it name the act by its date or title, seldom by the slug this
server uses. So a link is checked where it points (#1034), and only a ``§`` outside
links is left to the words around it. Those words can show that it is no section of the
act it stands in (:mod:`lovspor.act_beside`), and then it is not looked up there. A link on
those words says which act they mean.
"""

import re
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from lovspor.act_beside import LINK, Beside, ThisAct, acts_beside, doc_id_of, sign_in
from lovspor.headings import RUNNING_SECTION_ID, canonical_section_id
from lovspor.slug_index import SlugEntry

Verdict = tuple[bool | None, str | None]
Judge = Callable[[str, str], Verdict]
"""Whether a section id is in the act with a slug, and the reason if it is not."""

_REFERENCE = re.compile(rf"{LINK}|§\s*{RUNNING_SECTION_ID.pattern}")
"""A whole link, so that nothing inside it is read as a ``§`` in the text, or such a ``§``."""

_PROSE_TAIL = re.compile(r"(?:(?<!\s)\s+i)?(?:\.\d+)*$")
"""What may follow a section number without being part of it: ``§ 3 i loven``, ``§ 14.3``."""

CONTEXT_CHARS = 80
"""Characters of context on each side of a ``§`` match to scan for
slug tokens during cross-reference resolution. 80 chars typically
captures a cue word (``i``, ``jf.``, ``iht.``) plus the slug
token; longer windows risk picking up an unrelated slug from the
previous sentence and false-positively classifying a same-act
ref as cross-act."""


class KnownActs(set[str]):
    """The slugs of one state's index, and which slug each document has.

    A set, so whatever takes the plain set of slugs keeps working.
    """

    def __init__(self, index: Mapping[str, SlugEntry]) -> None:
        super().__init__(index)
        self.by_doc_id = {doc_id: slug for slug, (doc_id, _record) in index.items()}
        self._index = index

    def act(self, slug: str) -> ThisAct:
        """The act with this slug; the index does not hold a local regulation."""
        if slug not in self._index:
            return ThisAct(slug, None, is_law=False)
        doc_id, record = self._index[slug]
        return ThisAct(slug, doc_id, is_law=record.doc_type == "lov")


class LooseSign(NamedTuple):
    """A ``§`` that no target names, and what the words directly beside it say."""

    text: str
    """The sign and its number, without a preposition: ``§ 3`` of ``§ 3 i loven``."""
    readings: tuple[str, ...]
    """What to look up, the likeliest first: the ``i`` may be a letter of the number."""
    slug: str | None = None
    """The act they name by its slug, or this act; ``None`` leaves it to the wider window."""
    linked: bool = False
    """The act was read from a link beside the sign, or around it."""
    refusal: str | None = None
    """Why it is looked up nowhere."""


def reference_marks(body: str) -> list[re.Match[str]]:
    """The links and the ``§`` signs of a text, in order. A link without a ``§`` is plain text.

    ``[forskrift etter jordlova § 11](forskrift/…)`` is no reference, but like any other mark
    it ends the words that count for its neighbours.
    """
    return [mark for mark in _REFERENCE.finditer(body) if "§" in mark[0]]


def window_of(
    body_lower: str, marks: list[re.Match[str]], idx: int, owner_starts: dict[int, int]
) -> str:
    """The text around ``marks[idx]`` that may name its act.

    Bounded by the surrounding marks so adjacent refs do not share context.
    Without this bound, ``"jf. § 5-13. Likevel kan det iht. § 9-3 i annen-lov"`` would
    resolve § 5-13 to ``annen-lov`` (which sits in § 9-3's clause) and falsely classify a
    same-act ref as cross-act. ``owner_starts`` further trims the AFTER-window when the
    next ``§`` has a slug owner that precedes it (slug-before-§, e.g. ``"annen-lov §
    9-3"``); without that trim, the next ``§``'s slug owner would leak back into it.
    """
    mark = marks[idx]
    prev_end = marks[idx - 1].end() if idx > 0 else 0
    next_start = marks[idx + 1].start() if idx + 1 < len(marks) else len(body_lower)
    if idx in owner_starts:
        next_start = min(next_start, owner_starts[idx])
    start = max(prev_end, mark.start() - CONTEXT_CHARS)
    return body_lower[start : min(next_start, mark.end() + CONTEXT_CHARS)]


def linked_reference(
    link: re.Match[str], acts: KnownActs, this: ThisAct, judge: Judge
) -> dict[str, Any]:
    """A link in ``this`` act to a section: its target says which act and which section."""
    section_id = canonical_section_id(link["section"])
    itself = this.is_linked_by(link["act"])
    slug = this.slug if itself else acts.by_doc_id.get(doc_id_of(link["act"]))
    if slug is not None:
        return _reference(link["text"], slug, section_id, judge(section_id, slug))
    reason = (
        f"the link names {link['act']}, and no current document can be looked up for it in this "
        "corpus state, so its sections cannot be checked here"
    )
    return _reference(link["text"], None, section_id, (None, reason))


def loose_signs(
    marks: list[re.Match[str]], acts: KnownActs, this: ThisAct, slug_in: Callable[[str], str]
) -> dict[int, LooseSign]:
    """The marks that are a ``§`` and name no section by a target, by their place among the marks.

    ``slug_in`` says which slug some words hold, and the slug of this act when they hold none.
    """
    if not marks:
        return {}

    def slug_of(beside: Beside) -> str | None:
        """The act the words name, or ``None`` if that is another one and not known here."""
        if beside.act is not None:
            return acts.by_doc_id.get(doc_id_of(beside.act))
        slug = slug_in(beside.words.lower())
        return None if beside.meaning == "another act" and slug == this.slug else slug

    signs = {}
    for idx, beside in enumerate(acts_beside(marks[0].string, marks, this)):
        written, in_link = sign_in(marks[idx], this), marks[idx]["text"] is not None
        if written is not None:
            signs[idx] = _loose_sign(written, beside, slug_of, in_link)
    return signs


def _loose_sign(
    written: str, beside: Beside | None, slug_of: Callable[[Beside], str | None], in_link: bool
) -> LooseSign:
    text = _PROSE_TAIL.sub("", written)
    if beside is None:
        unread = "the link names no act that can be read" if in_link else None
        return LooseSign(text, (written, text), refusal=unread)
    readings = (text, written) if beside.after_i else (written, text)
    if beside.meaning == "earlier number":
        reason = "the text calls this an earlier number, not a section of today"
        return LooseSign(text, readings, refusal=reason)
    slug = slug_of(beside)
    if slug is None:
        reason = f"the text names another act beside it, {beside.words!r}, so it was not looked up"
        return LooseSign(text, readings, refusal=reason)
    return LooseSign(text, readings, slug, linked=in_link or beside.act is not None)


def loose_reference(sign: LooseSign, slug: str, judge: Judge) -> dict[str, Any]:
    """A ``§`` outside links, looked up in the act the words around it point to.

    Those words seldom name an act in a way that can be looked up. A section that is
    not in that act is therefore most likely another act's, and the answer is left
    open: ``false`` would deny a citation nobody checked.
    """
    section_id = canonical_section_id(sign.text)
    if sign.refusal is not None:
        return _reference(sign.text, None, section_id, (None, sign.refusal))
    for text in sign.readings:
        if judge(canonical_section_id(text), slug)[0]:
            return _reference(text, slug, canonical_section_id(text), (True, None))
    valid, reason = judge(section_id, slug)
    if valid is None:
        return _reference(sign.text, slug, section_id, (None, reason))
    reason = (
        f"the link names {slug!r}, and § {section_id} is not in that act"
        if sign.linked
        else "the text has no link that says which act it means, "
        f"and § {section_id} is not in {slug!r}"
    )
    return _reference(sign.text, None, section_id, (None, reason))


def _reference(text: str, slug: str | None, section_id: str, verdict: Verdict) -> dict[str, Any]:
    valid, reason = verdict
    return {
        "text": text,
        "target_slug": slug,
        "target_section_id": section_id,
        "valid": valid,
        "reason": reason,
    }
