"""The Besl. O. publication gate: after every other rule, for besl_o records only (ADR-0032 C2).

A 2.0.0-rc Besl. O. record is promoted only when all of these hold, in order:

1. a ruling is pinned in the running code (`besl_o_ruling.pinned()`);
2. the running second-confirmation parser is the one the ruling names, by the
   SHA-256 of its source;
3. the owner's signed approval names that ruling's digest (`besl_o_ruling_sha256`);
4. the record carries its second confirmation as D-A2 requires: outcome
   CONFIRMED_TWICE, `decision_confirmation` evidence read by the ruled parser,
   the session's `confirmation_session` listing, its decision session among the
   ruled sessions, and every Stortinget source among the ruled endpoints.

A signature alone authorises nothing: without the pinned ruling, or with an
approval naming another ruling, every Besl. O. record stays research_only and
Lovvedtak records are promoted as before.
"""

from dataclasses import dataclass

from lovspor.crosswalk.besl_o_ruling import BeslORuling, parser_source_sha256, ruling_sha256
from lovspor.crosswalk.canonical import Record

NOT_RULED = "Besl. O. publication is not ruled (ADR-0030 O3/O5)"
OTHER_PARSER = "the running second-confirmation parser is not the ruled one"
NOT_CONSENTED = "the approval does not name the pinned Besl. O. ruling"
UNCONFIRMED = "has no second confirmation"
_STORTINGET = "https://data.stortinget.no/"


@dataclass(frozen=True)
class Consent:
    """The pinned ruling of the running code and the digest the owner's approval signed."""

    ruling: BeslORuling | None
    signed: str | None


def _endpoint(url: str) -> str:
    return url.split("?", 1)[0]


def _admissible(record: Record, ruling: BeslORuling) -> bool:
    confirmation = record.get("second_confirmation") or {}
    evidence = record["evidence"]
    roles = {(item["role"], item["parser_version"]) for item in evidence}
    session = record["decision"]["session_id"]
    stortinget = [i["source_url"] for i in evidence if i["source_url"].startswith(_STORTINGET)]
    return (
        confirmation.get("outcome") == "CONFIRMED_TWICE"
        and ("decision_confirmation", ruling.second_confirmation_parser) in roles
        and any(item["upstream_id"] == f"moter/{session}" for item in evidence)
        and session in ruling.sessions
        and all(_endpoint(url) in ruling.endpoints for url in stortinget)
    )


def besl_o_ineligibility(record: Record, consent: Consent) -> str | None:
    """Why a 2.0.0-rc Besl. O. record is withheld; None for any other record or when ruled."""
    decision = record["decision"] or {}
    if record["schema_version"] != "2.0.0-rc" or decision.get("kind") != "besl_o":
        return None
    ruling = consent.ruling
    if ruling is None:
        return NOT_RULED
    if ruling.second_confirmation_parser_sha256 != parser_source_sha256():
        return OTHER_PARSER
    if consent.signed != ruling_sha256(ruling):
        return NOT_CONSENTED
    return None if _admissible(record, ruling) else UNCONFIRMED
