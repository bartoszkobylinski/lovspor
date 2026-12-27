"""What ties an operation read for another law to the act (#1106, ADR-0020 D7).

``lov/2024-06-21-47`` V changes the § 9 a that ``lov/2022-04-29-26`` inserts in utlendingsloven:
the reader gives that operation to the intermediate law, and utlendingsloven kept the 2022 wording
with no problem. Until amendments of amendments are read, a source of an operation of a law that
itself amends the act is owed to the act when one of these holds:

- it is worded as an amendment of an amendment and cites no act but that law;
- its address, before any payload and outside «…» quotes, names the act by citation or by the
  short title in the act's own title;
- that law is a pure amending act whose title names the act: its text is its instructions.

An ordinary act that once amended the act in passing is not the act: a change of its own text is
not owed, nor an amendment of an amendment of another act it cites.
"""

import re

from lovspor.legaltime.document import Document, Frozen
from lovspor.legaltime.replay import Event
from lovspor.legaltime.scopes import short_title
from lovspor.legaltime.silence_names import AMENDS_AMENDMENT, mentions, names, unquoted

_PURE = re.compile(
    r"^(?:midlertidig\s+)?lov\s+om\s+(?:\w+\s+)?endring\w*\s+i\b|\bendringslov\b", re.I
)
_PAYLOAD_AT = re.compile(
    r"\bly(?:de|da)(?:\s+slik|\s+som\s+føl(?:ger|gjer|gende))?:"
)  # every written form counted in the pinned Lovtidend archives


def address(text: str) -> str:
    """``text`` up to its first ``lyde:``/``lyda:`` payload."""
    payload = _PAYLOAD_AT.search(text)
    return text[: payload.start()] if payload else text


def amends_amendment_of(text: str, acts: set[str]) -> bool:
    """Its address is worded as an amendment of an amendment, citing no act outside ``acts``."""
    stated = address(text)
    if AMENDS_AMENDMENT.search(stated) is None:
        return False
    return all(any(names({cited}, law) for law in acts) for cited in mentions(stated))


def _names_short(text: str, short: str, act: str) -> bool:
    """``text`` names ``short`` (or its genitive), not followed by a year other than ``act``'s."""
    year = act.rsplit("/", maxsplit=1)[-1][:4]
    other_year = rf"(?!\s*\(?\s*(?!{re.escape(year)}\b)\d{{4}}\b)"
    return re.search(rf"\b{re.escape(short)}s?\b{other_year}", text, re.I) is not None


class Chain(Frozen):
    """The laws that themselves amend the act, and those of them that do nothing else to it.

    ``pure`` holds the amending laws whose title is an amending law's and names the act.
    """

    act: str
    short: str | None
    amending: frozenset[str]
    pure: frozenset[str] = frozenset()

    def names_act(self, text: str) -> bool:
        """``text`` cites the act or names it by short title, before any payload, unquoted."""
        stated = unquoted(address(text))
        if names(mentions(stated), self.act):
            return True
        return self.short is not None and _names_short(stated, self.short, self.act)

    def owes(self, text: str, acts: set[str]) -> bool:
        """A source reading ``text``, of operations of ``acts``, may change the act's amendment."""
        if not any(names(acts, law) for law in self.amending):
            return False
        pure = any(names(acts, law) for law in self.pure)
        return pure or self.names_act(text) or amends_amendment_of(text, acts)


def amending_laws(act: str, amenders: tuple[Document, ...], read: list[Event]) -> frozenset[str]:
    """The laws that themselves amend ``act``: a header listing it, or an operation read for it."""
    listed = {d.header.refid for d in amenders if act in d.header.changes_to_documents}
    return frozenset(listed | {e.law for e in read if e.operation.act == act})


def chain(act: str, title: str, amenders: tuple[Document, ...], read: list[Event]) -> Chain:
    """The laws amending ``act`` (titled ``title``), and the pure amending acts naming it."""
    ties = Chain(act=act, short=short_title(title), amending=amending_laws(act, amenders, read))
    titles = {d.header.refid: d.header.title for d in amenders if d.header.refid in ties.amending}
    pure = {law for law, name in titles.items() if _PURE.search(name) and ties.names_act(name)}
    return ties.model_copy(update={"pure": frozenset(pure)})
