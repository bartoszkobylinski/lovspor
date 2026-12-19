"""What a data.stortinget.no publication id and an Innst. reference prove (#1373).

The publication id, such as ``inns-202425-078l``, is the upstream identity of an
Innst. L. From the 2016-2017 session on, the id's ``l`` suffix states the family.
Earlier ids carry no suffix (``inns-200910-356``), so they are refused here: the
family must then be read inside the document, which this module does not do. An
id with the suffix but an earlier session is not one the source issues, and is
refused too.
The reference the document states, ``Innst. 78 L (2024-2025)``, is parsed
separately. :func:`require_agreement` refuses a pair that names two documents.
Nothing here fetches anything.
"""

import re

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import OfficialReference

API_HOST = "data.stortinget.no"
_ID = re.compile(r"inns-(?P<first>\d{4})(?P<second>\d{2})-(?P<number>\d{3,4})l")
_REFERENCE = re.compile(
    r"Innst\.\s+(?P<number>[1-9]\d{0,3})\s+L\s+\((?P<first>\d{4})[\u2013-](?P<second>\d{4})\)"
)
_PREFIX = "stortinget-"
#: The first session whose ids carry the family suffix; an earlier id with one is not real.
FIRST_SUFFIXED_SESSION = 2016


def parse_publication_id(publication_id: str) -> OfficialReference:
    """The Innst. L ``publication_id`` names, whole or not at all.

    Raises:
        ForarbeiderRefusedError: not an Innst. L id with a consistent session.
    """
    match = _ID.fullmatch(publication_id)
    if match is None:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, publication_id)
    first = int(match["first"])
    if first < FIRST_SUFFIXED_SESSION:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, publication_id)
    if (first + 1) % 100 != int(match["second"]):
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, publication_id)
    number = int(match["number"])
    if number < 1:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, publication_id)
    return OfficialReference(
        document_type="innst-l", session=f"{first}-{first + 1}", proposition_number=number
    )


def parse_reference(text: str) -> OfficialReference:
    """The reference a document states, such as ``Innst. 142\\nL (2024-2025)``.

    The source may break the line between number and letter, so any run of
    whitespace separates the parts.

    Raises:
        ForarbeiderRefusedError: not an Innst. L reference, or an impossible session.
    """
    match = _REFERENCE.fullmatch(text.strip())
    if match is None:
        raise ForarbeiderRefusedError(RefusalReason.REFERENCE_MISSING, "Innst. L reference")
    first, second = int(match["first"]), int(match["second"])
    if second != first + 1:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, f"{first}-{second}")
    return OfficialReference(
        document_type="innst-l",
        session=f"{first}-{second}",
        proposition_number=int(match["number"]),
    )


def require_agreement(publication_id: str, stated: str) -> OfficialReference:
    """The reference both the id and the document state.

    Raises:
        ForarbeiderRefusedError: either is unreadable, or they name two documents.
    """
    from_id = parse_publication_id(publication_id)
    if parse_reference(stated) != from_id:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, publication_id)
    return from_id


def document_id(publication_id: str) -> str:
    """The corpus id, ``stortinget-inns-202425-078l``, of a valid publication id.

    Raises:
        ForarbeiderRefusedError: ``publication_id`` is not an Innst. L id.
    """
    parse_publication_id(publication_id)
    return _PREFIX + publication_id


def publication_url(publication_id: str) -> str:
    """The API URL the document's text is read from.

    Raises:
        ForarbeiderRefusedError: ``publication_id`` is not an Innst. L id.
    """
    parse_publication_id(publication_id)
    return f"https://{API_HOST}/eksport/publikasjon?publikasjonid={publication_id}"
