"""The acts a Lovvedtak's text names, as LOV-id candidates (#1373).

The API gives no LOV-id for a Lovvedtak. The act it amends is named in its
text, "I midlertidig lov 22. desember 2021 nr. 170 ... gjøres følgende
endringer", so the id is read from the words "lov <d>. <month> <yyyy> nr. <n>"
and nothing else. A candidate is what the text says, never checked against
lovverk here, and a date that does not exist names nothing. The record carries
the SHA-256 of the publication's bytes as read.
"""

import re
from datetime import date

from lxml import etree

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_case_reader import digest, parse_root
from lovspor.forarbeider.innst_link_models import LovvedtakText

_MONTHS = (
    "januar",
    "februar",
    "mars",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "desember",
)
_ACT = re.compile(
    rf"\blov (\d{{1,2}})\. ({'|'.join(_MONTHS)}) (\d{{4}}) nr\. (\d{{1,4}})\b", re.IGNORECASE
)
_NAME = re.compile(r"Lovvedtak (\d{1,4})")
_YEAR = re.compile(r"\((\d{4})[\u2013-](\d{4})\)")


def _act_id(day: str, month: str, year: str, number: str) -> str | None:
    try:
        when = date(int(year), _MONTHS.index(month.lower()) + 1, int(day))
    except ValueError:
        return None
    return f"LOV-{when.isoformat()}-{int(number)}"


def amended_acts(text: str) -> tuple[str, ...]:
    """Every act the text names, as sorted unique LOV-ids."""
    flat = " ".join(text.split())
    found = (_act_id(*match) for match in _ACT.findall(flat))
    return tuple(sorted({act for act in found if act is not None}))


def _own_id(root: etree._Element) -> str:
    name = _NAME.fullmatch((root.findtext("Startseksjon/Navn") or "").strip())
    year = _YEAR.fullmatch((root.findtext("Startseksjon/Aar") or "").strip())
    if name is None or year is None or int(year[2]) != int(year[1]) + 1:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "Lovvedtak heading")
    return f"vedtak-{year[1]}{year[2][2:]}-{int(name[1]):03d}"


def read_lovvedtak(body: bytes) -> LovvedtakText:
    """The Lovvedtak's id from its own heading, and the acts its text names.

    Raises:
        ForarbeiderRefusedError: not a readable Lovvedtak publication.
    """
    root = parse_root(body, "Innstilling")
    text = etree.tostring(root, method="text", encoding="unicode")
    return LovvedtakText(
        export_id=_own_id(root), sha256=digest(body), amended_acts=amended_acts(text)
    )
