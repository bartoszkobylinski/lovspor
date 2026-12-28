"""One name that two current acts bear: one has started, and one has not (#1397).

A new act often carries the name of the act it will replace. The bare name is its slug from
the day it is passed: ``forvaltningsloven`` is the act of 2025, which has not started, and
``forvaltningsloven-fvl`` the act of 1967, which has. In a citation the name means the act
that has started, unless the citation says that it means the new one. A slug given as an
address is never read that way.
"""

import re
from datetime import date
from typing import NamedTuple

from lovspor.act_commencement import ActCommencementStatus, evaluate_act_commencement
from lovspor.slug_index import SlugEntry, SlugIndex, slugs_named

__all__ = ["NamedAct", "SharedName", "shared_name"]

# The short title at the end of a title: "Lov om barn og foreldre (barnelova)".
_SHORT_TITLE = re.compile(r"\(([^()]+)\)\.?\s*$")
# What a title is about: a citation puts the date of the act between "Lov" and "om".
_SUBJECT = re.compile(r"\bom .*")
_YEAR_OF_ID = re.compile(r"[a-z]+-([0-9]{4})[0-9]{4}-")
# "endret ved lov 20. juni 2025 nr. 81" dates an amendment and not the act.
_AMENDED = re.compile(r"\bendr")


class NamedAct(NamedTuple):
    """One of the two acts, and how a citation says that it means this one."""

    slug: str
    doc_id: str
    year: str
    title: str
    """In small letters, from "om" on, and without the short title, which both acts have."""
    cite_as: str


class _Mark(NamedTuple):
    """Words of a citation that belong to one of the two acts."""

    at: int
    minus_length: int
    """Of two titles that begin at one place the longer one is meant."""
    of_the_waiting_act: bool


class SharedName(NamedTuple):
    """The two acts. The slug of the one that has not started is the name itself."""

    waiting: NamedAct
    started: NamedAct

    def in_started_act(self, citation: str) -> str | None:
        """``citation`` with the slug of the act that has started in place of the name.

        ``None`` when it means the act that has not.
        """
        if self._means_the_waiting_act(" ".join(citation.lower().split())):
            return None
        return re.sub(self._name, self.started.slug, citation, flags=re.IGNORECASE)

    @property
    def _name(self) -> str:
        """The bare name as a pattern, and not as a part of a longer word."""
        return rf"(?<![a-z0-9æøåäöü-]){re.escape(self.waiting.slug)}(?![a-z0-9æøåäöü-])"

    def _means_the_waiting_act(self, citation: str) -> bool:
        """The words on one side of the ``§`` with the first name decide: the first that
        belong to one of the two acts. Without any, the Lovdata id of an act does."""
        sides = [side for side in citation.split("§") if re.search(self._name, side)]
        marks = self._marks_beside(sides[0]) if sides else []
        if not marks:
            undated = _AMENDED.split(citation)[0]
            marks = [mark for act in self for mark in self._marks(act, _lovdata_id(act), undated)]
        return bool(marks) and min(marks).of_the_waiting_act

    def _marks_beside(self, side: str) -> list[_Mark]:
        marks = self._marks(self.waiting, rf"\bnye? {self._name}", side)
        for act in self:
            marks += self._marks(act, rf"{self._name} av {act.year}", side)
            marks += self._marks(act, rf"(?<![0-9]){act.year}", _AMENDED.split(side)[0])
            if act.title and self.waiting.title != self.started.title:
                marks += self._marks(act, re.escape(act.title), side)
        return marks

    def _marks(self, act: NamedAct, pattern: str, text: str) -> list[_Mark]:
        """The first place of ``pattern``, if there is one."""
        found = re.search(pattern, text)
        return [_Mark(found.start(), -len(found[0]), act is self.waiting)] if found else []


def _lovdata_id(act: NamedAct) -> str:
    """``nl-20250620-081`` as Lovdata writes it: ``LOV-2025-06-20-81``."""
    day = act.doc_id.partition("-")[2]
    return rf"\blov-{day[:4]}-{day[4:6]}-{day[6:8]}"


def shared_name(index: SlugIndex, slug: str | None, day: date) -> SharedName | None:
    """The two acts, when ``slug`` is a name taken over by an act that has not started.

    ``None`` when it is not, or when the year does not tell the two apart: there would be
    no way left to cite the new one.
    """
    if slug is None or slug not in index:
        return None
    other = _started_namesake(index, slug, day)
    if other is None:
        return None
    new, old = _YEAR_OF_ID.match(index[slug][0]), _YEAR_OF_ID.match(index[other][0])
    if new is None or old is None or new[1] == old[1]:
        return None
    return SharedName(
        waiting=_named_act(index[slug], (slug, new[1], f"{slug} av {new[1]}")),
        started=_named_act(index[other], (other, old[1], other)),
    )


def _named_act(entry: SlugEntry, how: tuple[str, str, str]) -> NamedAct:
    slug, year, cite_as = how
    title = " ".join(_SHORT_TITLE.sub("", entry[1].title or "").lower().split())
    subject = _SUBJECT.search(title)
    return NamedAct(slug, entry[0], year, subject[0] if subject else title, cite_as)


def _started_namesake(index: SlugIndex, slug: str, day: date) -> str | None:
    """The slug of the one act that has started and has the name of ``slug``, which has not.

    Both titles end with the name in brackets. The slugs alone do not show it: they join two
    amending acts of one regulation as well, and those are two acts and not one name. Another
    act of the name that may have started leaves the question open, and so does a slug that
    several acts claim.
    """
    if _short_title(index[slug]) != slug or _has_started(index[slug], day) is not False:
        return None
    named = [other for other in slugs_named([*index, *index.ambiguous], slug) if other != slug]
    if any(other in index.ambiguous for other in named):
        return None
    started = {
        other: _has_started(index[other], day)
        for other in named
        if _short_title(index[other]) == slug
    }
    possible = [other for other, has_started in started.items() if has_started is not False]
    return possible[0] if len(possible) == 1 and started[possible[0]] else None


def _short_title(entry: SlugEntry) -> str | None:
    """The short title in brackets, written the way a slug is."""
    match = _SHORT_TITLE.search(entry[1].title or "")
    return None if match is None else "-".join(match[1].lower().split())


def _has_started(entry: SlugEntry, day: date) -> bool | None:
    """Whether at least a part of the act has started; ``None`` when nothing says so."""
    words = entry[1].commencement_source
    if words is None:
        return None
    status = evaluate_act_commencement(words, day).commencement_status
    if status == ActCommencementStatus.INDETERMINATE:
        return None
    return status != ActCommencementStatus.NOT_IN_EFFECT
