"""What the forarbeider tools add for an Innst. L (#1373, D10 Innst. L C2, C4, C4a, C5).

An Innst. L is a Storting committee's recommendation, published from
data.stortinget.no by ``lovspor ops forarbeider-publish`` like a Prop. L. Its
file states more than a Prop.'s, and every answer about it carries that:

- **notice (C4)**: the file opens with the owner-decided notice
  (:data:`lovspor.status_labels.INNST_NOTICE`). Every answer states it as
  ``status_notice``, first, and a part's body opens with it. A file of type
  ``innst-l`` without the notice line is refused, never served without it;
- **adoption (C5)**: the state the publication read from the vote record, with
  the vote ids and references it rests on, every vote and record fact with
  the digest of the source body (``link_sources``) it was read from. A file
  whose state is ``ikke fulgt`` must carry the label «Innstillingen ble ikke
  fulgt av Stortinget», and a file carrying that label must be ``ikke fulgt``;
  any other pairing is refused;
- **source (C2)**: ``source_terms`` names the API's terms, which are the
  licence of the data.stortinget.no source, never the basis of the text (that
  stays åndsverkloven § 14), and ``stortinget_page_url`` the Innst.'s page on
  www.stortinget.no when the case's typed reference gave it, else null;
- **snippet (C4a)**: see :func:`remark_snippet`;
- **origin labels** (Q2 rule 2, #1391 variant D): a quotation proved only
  against its announced wording in Norsk Lovtidend (``verified-quotation/2``)
  is followed in the file by its label
  (:data:`lovspor.status_labels.QUOTATION_ORIGIN`), which says the wording is not
  verified to have been in force. A whole body or part holding the quotation
  holds the label line; a search snippet inside the quotation carries the label
  after it (:func:`with_origin_label`). A file whose labels are not exactly
  those its ``quotations`` proofs give is refused (:func:`check_origin_labels`).

Like :mod:`lovspor.mcp_forarbeider`, this reads the published file only and
imports nothing from ``lovspor.forarbeider`` (ADD-ONLY G4).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.errors import ForarbeiderCorpusError
from lovspor.status_labels import (
    INNST_NOT_FOLLOWED,
    INNST_NOTICE,
    is_notice,
    origin_label,
    origin_label_of,
    quoted,
)

INNST = "innst-l"
AdoptionState = Literal["vedtatt", "delvis vedtatt", "ikke fulgt", "ikke fastslått"]
#: How much of a paragraph's opening a snippet inside it shows (C4a). The longest speaker
#: words seen in the Storting fixtures, a whole committee by name, are 524 characters.
OPENING = 600
_ELLIPSIS = " … "
#: The rule whose proofs prove a quotation's announced wording only.
ORIGIN_RULE = "verified-quotation/2"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Adoption(_Model):
    """The C5 state, the vote ids and typed references, and the full evidence (#1391).

    ``votes`` lists every vote of the case with how it counted and the digest of the
    voteringer body it came from; ``record`` every fact of the case record with the
    digest it was read from. Both are served as published.
    """

    state: AdoptionState
    vote_ids: tuple[int, ...]
    references: tuple[str, ...]
    votes: tuple[dict[str, Any], ...] = ()
    record: tuple[dict[str, Any], ...] = ()


class SourceTerms(_Model):
    terms: str
    attribution: str


class InnstFields(BaseModel):
    """The front matter an Innst. L adds, each served as a field of its own."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    source_terms: SourceTerms
    stortinget_page_url: str | None = None
    parliamentary_case: int | None
    committee: str | None
    proposals: tuple[dict[str, Any], ...]
    law_decisions: tuple[dict[str, Any], ...]
    adoption: Adoption
    amended_acts: tuple[str, ...]
    link_sources: tuple[dict[str, Any], ...] = ()


#: Front matter keys :class:`InnstFields` serves; they are never repeated under ``labels``.
KEYS = frozenset(InnstFields.model_fields)


def innst_fields(
    document_type: str, fields: dict[str, Any], opening: list[str], label: str | None
) -> InnstFields | None:
    """The Innst. L fields of a file, checked against its notice and its label.

    ``opening`` is the body's lines before its first part. A file that is not an
    Innst. L has none, and may not carry the Innst. label either.

    Raises:
        ForarbeiderCorpusError: an Innst. L without the notice, without readable
            Innst. fields, or whose label does not match its adoption state.
    """
    if document_type != INNST:
        if label == INNST_NOT_FOLLOWED:
            raise ForarbeiderCorpusError(f"{INNST_NOT_FOLLOWED!r} on a {document_type}")
        return None
    if not any(is_notice(line) for line in opening):
        raise ForarbeiderCorpusError("an innst-l without the Innst. L notice")
    try:
        read = InnstFields.model_validate(fields)
    except ValidationError as error:
        raise ForarbeiderCorpusError(f"no servable innst-l fields: {error}") from error
    if (read.adoption.state == "ikke fulgt") != (label == INNST_NOT_FOLLOWED):
        msg = f"adoption {read.adoption.state!r} does not match the published label {label!r}"
        raise ForarbeiderCorpusError(msg)
    return read


def served(read: InnstFields | None) -> dict[str, Any]:
    """The fields an answer states after the listing fields; none for another document."""
    return {} if read is None else read.model_dump(mode="json")


def notice_lines(read: InnstFields | None) -> tuple[str, ...]:
    """The notice a part's body opens with, as published; none for another document."""
    return () if read is None else (quoted(INNST_NOTICE), "")


def remark_snippet(line: str, start: int, end: int) -> str:
    """The snippet ``line[start:end]`` of an Innst. L paragraph, with its opening (C4a).

    A committee remark opens with its speaker words as the source writes them
    ("Komiteens flertall, medlemmene fra ..."). The published file does not
    mark where they end, so the rule takes no guess at it: a snippet that does
    not start at its paragraph's start is shown with the paragraph's first
    :data:`OPENING` characters, exactly as published. When the window starts
    within them, the snippet simply starts at the paragraph's start; otherwise
    it is the opening, `` … ``, then the window. Nothing is resolved or
    inferred: a back-reference ("Flertallet", "Disse medlemmer") is shown as
    written, and a remark whose speaker words are in an earlier paragraph is
    shown with its own paragraph's opening only.
    """
    if start <= OPENING:
        return line[:end].strip()
    return f"{line[:OPENING].rstrip()}{_ELLIPSIS}{line[start:end].strip()}"


def check_origin_labels(fields: dict[str, Any], body: str) -> None:
    """The body's origin labels are exactly those the front matter's origin proofs give.

    Raises:
        ForarbeiderCorpusError: a proof without its label, a label without its proof,
            or a proof list the server cannot read.
    """
    proofs = fields.get("quotations", [])
    if not isinstance(proofs, list) or not all(isinstance(item, dict) for item in proofs):
        raise ForarbeiderCorpusError("quotations is not a list of proofs")
    try:
        expected = {
            origin_label(str(item.get("announcement")))
            for item in proofs
            if item.get("rule") == ORIGIN_RULE
        }
    except ValueError as error:
        raise ForarbeiderCorpusError(f"an origin proof names no announcement: {error}") from error
    found = {label for line in body.split("\n") if (label := origin_label_of(line))}
    if expected != found:
        raise ForarbeiderCorpusError("origin labels do not match the quotations' proofs")


def with_origin_label(lines: list[str], index: int, snippet: str) -> str:
    """``snippet`` of ``lines[index]``, followed by the origin label when that line is part of
    a quotation the label ends: a quoted line whose quotation, read on over quoted and
    empty lines, is followed by the label line."""
    if not lines[index].startswith(">"):
        return snippet
    following = (line for line in lines[index + 1 :] if line and not line.startswith(">"))
    label = origin_label_of(next(following, ""))
    return snippet if label is None else f"{snippet}\n\n{label}"
