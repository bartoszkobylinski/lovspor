"""Parsed identities: the comparison key across captures (proposal item g, ruling D8).

`body_sha256` says which bytes a run read; the parsed identity says what the
named parser extracted from them, and only that is compared between captures.
The field list is fixed per parser version; a change to it is a new parser
version. The digest is SHA-256 of the canonical JSON (sorted keys, no
whitespace, UTF-8).
"""

from collections.abc import Iterable
from hashlib import sha256
from typing import Any

from lovspor.crosswalk.canonical import canonical_json

Decisions = list[dict[str, Any]]


def identity_sha256(identity: dict[str, Any]) -> str:
    return sha256(canonical_json(identity).encode()).hexdigest()


def law_identity(law_id: str, lovvedtak: Decisions) -> dict[str, Any]:
    """`lovtidend-identity-1`: the act and the Lovvedtak its header cites."""
    return {"law_id": law_id, "lovvedtak": lovvedtak}


def besl_o_identity(law_id: str, besl_o: Decisions) -> dict[str, Any]:
    """`besl-o-header-1`: the act and the Besl. O. its header cites."""
    return {"law_id": law_id, "besl_o": besl_o}


def case_identity(sak_id: int, sak_sesjon: str, lovvedtak: Decisions) -> dict[str, Any]:
    """`sak-xml-2`: the case, its session and its typed Lovvedtak references."""
    return {"sak_id": sak_id, "sak_sesjon": sak_sesjon, "lovvedtak": lovvedtak}


def publication_identity(session_id: str, ids: Iterable[str]) -> dict[str, Any]:
    """`lovvedtak-discovery-2`: the session and the sorted ids of its Lovvedtak list."""
    return {"session_id": session_id, "lovvedtak": sorted(ids)}


def besl_o_hint_identity(
    session_id: str, proposals: Decisions, innst_o_parser_version: str
) -> dict[str, Any]:
    """`besl-o-discovery-4`: the listing's session, its proposal per Innst. O., and
    the version of the parser that read those Innst. O. from the act's header.

    One item per distinct Innst. O. in (session, number) order, each with the sorted,
    distinct cases the listing proposes for it, so the same cases proposed for another
    Innst. O. give another identity and the order of items or of the header does not.
    Another reading of the header (a new Innst. O. parser version) is another identity.
    """
    merged: dict[tuple[str, int], set[int]] = {}
    for item in proposals:
        innst = item["innst_o"]
        merged.setdefault((innst["session_id"], innst["number"]), set()).update(item["sak_ids"])
    found = [
        {"innst_o": {"session_id": session, "number": number}, "sak_ids": sorted(sak_ids)}
        for (session, number), sak_ids in sorted(merged.items())
    ]
    return {
        "session_id": session_id,
        "innst_o_parser_version": innst_o_parser_version,
        "proposals": found,
    }


def besl_o_case_identity(sak_id: int, typed_besl_o: Decisions) -> dict[str, Any]:
    """`sak-besl-o-1`: the case and its direct, typed Odelsting decisions."""
    return {"sak_id": sak_id, "typed_besl_o": typed_besl_o}


def lagting_meetings_identity(session_id: str, meetings: Iterable[int]) -> dict[str, Any]:
    """`lagting-meetings-1`: the session and the sorted ids of its Lagting meetings."""
    return {"session_id": session_id, "lagting_meetings": sorted(meetings)}


def lagting_item_identity(
    decision: dict[str, Any], sak_id: int, innst_o: Decisions, place: tuple[int, int]
) -> dict[str, Any]:
    """`lagting-agenda-1`: the Besl. O. an agenda item heads, its case, Innst. O. and place."""
    mote_id, item_number = place
    return {
        "decision": decision,
        "sak_id": sak_id,
        "innst_o": innst_o,
        "mote_id": mote_id,
        "item_number": item_number,
    }
