"""The crosswalk manifest, written by the tool from the file it describes (#610, P5).

Everything in it is derived from the checked JSONL bytes and from fixed facts
recorded in this module (each with the date it was read). It has no wall clock,
so the same file always gives the same manifest. The rights blockers stay in it
until the owner resolves them. There is no `released` state: the file-level
`release_state` is `release_candidate` only if a current record is one, and
such a manifest is written only when every current candidate is reproduced from
the given capture, raw bytes included, and the file is proven to be the gate's
output under a signed owner approval (`approval.prove_candidates`, #792): a
hand-edited `release_state` gets no manifest, and neither does a file holding a
candidate revision that is no longer current, whose past authorization nothing
here can check yet (proposed A1.5). `build_manifest` takes the proof
as given; only `prove_candidates` makes one, so the operator path is the CLI.
A research manifest written without a capture says so in its `provenance`
block. `verified` means the file was checked against the named capture and
every current candidate was reproduced from it;
`fully_reproduced` says whether every current record was, so research drift is
never hidden behind `verified`. Nothing here publishes.
"""

import json
from collections import Counter
from functools import partial
from hashlib import sha256

from lovspor.crosswalk.approval import CandidateProof
from lovspor.crosswalk.besl_o_ruling import pinned, ruling_sha256
from lovspor.crosswalk.canonical import Record, canonical_json, canonical_record, parse_records
from lovspor.crosswalk.check import (
    CheckReport,
    check,
    current_records,
    fully_reproduced,
    require_passed,
)
from lovspor.crosswalk.composition import (
    Captures,
    Source,
    baseline_candidates,
    capture_sha256,
    require_baseline,
    source_sha256,
)
from lovspor.crosswalk.contract import RC2_SCHEMA_VERSION, SCHEMA_VERSION, require_release_schema
from lovspor.crosswalk.errors import CrosswalkError

MANIFEST_VERSION = 1
_pretty = partial(json.dumps, indent=2, sort_keys=True, ensure_ascii=False)
LOVDATA_SOURCE = {
    "source": "Lovdata",
    "licensor": "Stiftelsen Lovdata",
    "dataset": "Norsk Lovtidend, Avdeling I",
    "dataset_url": "https://data.norge.no/datasets/c0c6a87c-f597-3735-965f-650be23426a0",
    "source_url": "https://api.lovdata.no/v1/publicData/",
    "licence": "NLOD-2.0",
    "licence_url": "https://data.norge.no/nlod/no/2.0",
}
ATTRIBUTION = {
    "nb": (
        "Kilde: Lovdata. Inneholder data under Norsk lisens for offentlige data (NLOD) 2.0 "
        "tilgjengeliggjort av Stiftelsen Lovdata, fra datasettet «Norsk Lovtidend, Avdeling I» "
        "(https://api.lovdata.no/v1/publicData/), og data under NLOD tilgjengeliggjort av "
        "Stortinget (https://data.stortinget.no/). Lisens: https://data.norge.no/nlod/no/2.0. "
        "Dataene er endret av Lovspor: koblingene mellom lover, lovvedtak og saker er utledet "
        "av Lovspor og gjengir ikke kildetekstene. Lovdata og Stortinget har ikke godkjent "
        "eller anbefalt Lovspor."
    ),
    "en": (
        "Source: Lovdata. Contains data under the Norwegian Licence for Open Government Data "
        '(NLOD) 2.0 made available by Stiftelsen Lovdata, from the dataset "Norsk Lovtidend, '
        'Avdeling I", and data under NLOD made available by Stortinget. Changed by Lovspor: '
        "the links between acts, decisions and cases are derived by Lovspor and do not "
        "reproduce the source texts. Lovdata and Stortinget have not approved or endorsed "
        "Lovspor."
    ),
    "sources": [LOVDATA_SOURCE],
    "changes": (
        "Lovspor parsed the announcements and the Stortinget records and derived identifiers, "
        "dates and links from them; no source text is reproduced"
    ),
    "licence_of_source_data": (
        "Data derived from Lovdata stay under NLOD 2.0; this file grants no other licence for them"
    ),
    "basis": "NLOD 2.0 section 5 and Lovdata brukervilkår 2.3, read 2026-11-07 (ADR-0021)",
}
SOURCE_TERMS = [
    {
        "source": "Stiftelsen Lovdata, publicData",
        "terms_url": "https://api.lovdata.no/om-api-tjenesten/",
        "read_on": "2026-11-07",
        "licence": "NLOD-2.0",
        "statement": (
            "Datasettet til Norsk Lovtiden avd. 1 finner du på Data.norge.no. "
            "Det kan fritt benyttes til alle formål uten vederlag. "
            "Dataene er lisensiert under NLOD 2.0."
        ),
    },
    {
        "source": "Stiftelsen Lovdata, data.norge.no dataset Norsk Lovtidend, Avdeling I",
        "terms_url": "https://data.norge.no/datasets/c0c6a87c-f597-3735-965f-650be23426a0",
        "read_on": "2026-11-07",
        "licence": "NLOD-2.0",
        "statement": "distribution licence NLOD_2_0; fetched by /list then /get/, two parts",
    },
    {
        "source": "Stiftelsen Lovdata, brukervilkår",
        "terms_url": "https://lovdata.no/info/vilkar",
        "read_on": "2026-11-07",
        "licence": "NLOD-2.0",
        "statement": "2.3: Regelverk i Norsk Lovtidend, if Lovdata is named as source",
    },
    {
        "source": "Stortinget, data.stortinget.no eksport",
        "terms_url": "https://data.stortinget.no/om-datatjenesten/bruksvilkar/",
        "read_on": "2026-11-02",
        "licence": "NLOD (current version; the terms name none)",
    },
]
BLOCKERS = [
    "R4: regjeringen.no reuse basis and attribution unruled; no correction is captured",
    "Publication, dataset repository and tags are separate owner steps; none is taken here",
]
COVERAGE = "Covers exactly the acts listed in this file; no claim beyond them."
UNVERIFIED = {
    "verified": False,
    "fully_reproduced": False,
    "note": (
        "research_only: contract, invariants and canonical form checked; the evidence was "
        "not reproduced from a capture"
    ),
}


def _counts(records: list[Record]) -> dict[str, object]:
    current = list(current_records(records).values())
    return {
        "revisions": len(records),
        "acts": len(current),
        "status": dict(sorted(Counter(r["status"] for r in current).items())),
        "release_state": dict(sorted(Counter(r["release_state"] for r in current).items())),
        "record_state": dict(sorted(Counter(r["record_state"] for r in current).items())),
    }


def _pins(records: list[Record]) -> list[Record]:
    """Each distinct archive pin once, by URL then content; a re-pinned archive keeps both."""
    unique = {canonical_json(p): p for r in records for p in r["source_pins"]["lovdata_archives"]}
    return sorted(unique.values(), key=lambda pin: (pin["source_url"], canonical_json(pin)))


def _commits(records: list[Record], name: str) -> list[str]:
    return sorted({r["source_pins"][name] for r in records})


def _parsers(records: list[Record]) -> list[str]:
    return sorted({item["parser_version"] for r in records for item in r["evidence"]})


def _release_state(records: list[Record]) -> str:
    states = {r["release_state"] for r in current_records(records).values()}
    return "release_candidate" if "release_candidate" in states else "research_only"


def _provenance(report: CheckReport, cache: Source | None) -> dict[str, object]:
    if cache is None:
        return UNVERIFIED
    return {
        "verified": True,
        "fully_reproduced": fully_reproduced(report),
        # check refuses a composition below 2.0.0-rc, so this is one capture's manifest.
        "capture_manifest_sha256": source_sha256(cache),
        "not_reproduced": report.unverified,
        "raw_bytes_not_in_capture": report.drifted,
    }


def _candidates(report: CheckReport) -> set[str]:
    current = current_records(report.records)
    return {law for law, r in current.items() if r["release_state"] == "release_candidate"}


HISTORICAL = (
    "release_candidate revisions that are no longer current claim a past owner "
    "authorization this tool cannot verify yet (proposed A1.5): no manifest for {}"
)


def _refuse_historical_candidates(report: CheckReport) -> None:
    """A superseded candidate claims an authorization as much as a current one does.

    It is neither erased nor blessed: the file keeps it, and gets no manifest until
    evidence for that past authorization can be checked.
    """
    latest = {law: r["record_revision"] for law, r in current_records(report.records).items()}
    past = [
        f"{r['amending_lov_id']}@{r['record_revision']}"
        for r in report.records
        if r["release_state"] == "release_candidate"
        and r["record_revision"] < latest[r["amending_lov_id"]]
    ]
    if past:
        raise CrosswalkError(HISTORICAL.format(", ".join(sorted(past))))


def _require_verified_candidates(report: CheckReport, cache: Source | None) -> None:
    candidates = _candidates(report)
    if candidates and cache is None:
        raise CrosswalkError(
            "a release_candidate manifest needs verified source provenance: give the capture"
        )
    blocked = [
        f"release candidates {name}: {sorted(candidates & set(laws))}"
        for name, laws in (
            ("not reproduced from the capture", report.unverified),
            ("raw bytes not in this capture", report.drifted),
        )
        if candidates & set(laws)
    ]
    if blocked:
        raise CrosswalkError("; ".join(blocked))


NO_PROOF = (
    "a release_candidate manifest needs the owner's signed approval and the approved input: "
    "give --approval-proof"
)


def _approval_block(
    data: bytes, report: CheckReport, cache: Source | None, proof: CandidateProof | None
) -> dict[str, dict[str, str | None]]:
    """The approval a release_candidate file was proven against; nothing for research files."""
    if not _candidates(report):
        return {}
    if proof is None or cache is None:
        raise CrosswalkError(NO_PROOF)
    if proof.candidate_sha256 != sha256(data).hexdigest():
        raise CrosswalkError("the approval proof is for other bytes than this file")
    if proof.capture_manifest_sha256 != source_sha256(cache):
        raise CrosswalkError("the approval proof was replayed against another capture")
    return {"approval": proof.block}


def build_manifest(
    data: bytes, filename: str, cache: Source | None = None, proof: CandidateProof | None = None
) -> dict[str, object]:
    """The manifest of one checked file; refuses a file that does not pass `check`."""
    report = check(data, cache=cache)
    require_passed(report)
    require_release_schema(report.records)
    _require_verified_candidates(report, cache)
    _refuse_historical_candidates(report)
    approval = _approval_block(data, report, cache, proof)
    if _candidates(report):
        require_baseline(report.records, cache)
    if report.records and report.records[0]["schema_version"] == RC2_SCHEMA_VERSION:
        return {**approval, **_manifest_rc2(data, filename, report, cache)}
    records = [canonical_record(r) for r in report.records]
    return {
        **approval,
        "manifest_version": MANIFEST_VERSION,
        "schema_version": SCHEMA_VERSION,
        "release_state": _release_state(records),
        "provenance": _provenance(report, cache),
        "files": [{"name": filename, "sha256": sha256(data).hexdigest(), "size_bytes": len(data)}],
        **_described(records),
    }


def _described(records: list[Record]) -> dict[str, object]:
    return {
        "counts": _counts(records),
        "producer_commits": _commits(records, "producer_commit"),
        "lovverk_commits": _commits(records, "lovverk_commit"),
        "lovdata_archives": _pins(records),
        "parser_versions": _parsers(records),
        "source_terms": SOURCE_TERMS,
        "attribution": ATTRIBUTION,
        "unresolved_blockers": BLOCKERS,
        "coverage": COVERAGE,
    }


# --- manifest_version 2: the 2.0.0-rc contract (E19.01, D6) -------------------------

MANIFEST_VERSION_RC2 = 2
STORTINGET_SOURCE = {
    "source": "Stortinget",
    "licensor": "Stortinget",
    "dataset": "data.stortinget.no eksport: sak, saker, publikasjoner, moter, dagsorden",
    "source_url": "https://data.stortinget.no/eksport/",
    "licence": "NLOD (current version; the terms name none)",
    "terms_url": "https://data.stortinget.no/om-datatjenesten/bruksvilkar/",
}
CONFIRMATIONS = (
    "A Besl. O. link rests on two records of Stortinget's one system: the case export "
    "(eksport/sak) and the Lagting agenda (eksport/dagsorden). They are not two independent "
    "institutions, and a shared origin in Stortinget's case database is not excluded "
    "(ADR-0032 A1, a risk the owner accepted in O-A1). The links are derived by Lovspor, "
    "case-level only: no vote, division, representative or paragraph is inferred from them. "
    "No raw Stortinget body is published."
)
ATTRIBUTION_RC2 = {
    **ATTRIBUTION,
    "sources": [LOVDATA_SOURCE, STORTINGET_SOURCE],
    "confirmations": CONFIRMATIONS,
}
BLOCKERS_RC2 = [
    *BLOCKERS,
    (
        "Besl. O.: publication is governed by ADR-0032 (accepted 2026-12-21); a Besl. O. "
        "record is a release candidate only under the ruling pinned in the producer and an "
        "owner approval that signs its digest (besl_o_ruling_sha256)"
    ),
]


def _ruling() -> dict[str, object] | None:
    ruling = pinned()
    if ruling is None:
        return None
    return {"value": ruling.model_dump(mode="json"), "sha256": ruling_sha256(ruling)}


def _kinds(records: list[Record]) -> dict[str, dict[str, dict[str, int]]]:
    """Current acts by decision kind, then status, then release state."""
    found: dict[str, dict[str, Counter[str]]] = {}
    for r in current_records(records).values():
        kind = (r["decision"] or {}).get("kind", "none")
        found.setdefault(kind, {}).setdefault(r["status"], Counter())[r["release_state"]] += 1
    return {
        kind: {status: dict(sorted(c.items())) for status, c in sorted(by_status.items())}
        for kind, by_status in sorted(found.items())
    }


def _captures_of(cache: Source) -> list[str]:
    if isinstance(cache, Captures):
        return [part.capture_manifest_sha256 for part in cache.composition.parts]
    return [capture_sha256(cache)]


def _provenance_rc2(report: CheckReport, cache: Source | None) -> dict[str, object]:
    if cache is None:
        return UNVERIFIED
    return {
        "verified": True,
        "fully_reproduced": fully_reproduced(report),
        "capture_manifest_sha256s": _captures_of(cache),
        "composition_sha256": cache.composition_sha256 if isinstance(cache, Captures) else None,
        "not_reproduced": report.unverified,
        "raw_bytes_not_in_capture": report.drifted,
    }


def _composition(cache: Source | None) -> dict[str, object] | None:
    if not isinstance(cache, Captures):
        return None
    parts = [
        {
            "records_sha256": part.records_sha256,
            "capture_manifest_sha256": part.capture_manifest_sha256,
            "decision_kinds": part.decision_kinds,
            "acts": len(part.act_ids),
        }
        for part in cache.composition.parts
    ]
    return {"sha256": cache.composition_sha256, "parts": parts}


def _baseline(cache: Source | None) -> dict[str, object] | None:
    """The deployed release whose links the file keeps; check compared them link by link."""
    if not isinstance(cache, Captures) or cache.baseline is None:
        return None
    named = cache.composition.baseline
    kept = len(baseline_candidates(parse_records(cache.baseline)))
    if named is None or named.preserved_acts != kept:
        raise CrosswalkError("the composition misstates the baseline links it keeps")
    return {**named.model_dump(), "preserved_acts": kept}


def _manifest_rc2(
    data: bytes, filename: str, report: CheckReport, cache: Source | None
) -> dict[str, object]:
    records = [canonical_record(r) for r in report.records]
    described = _described(records)
    return {
        **described,
        "manifest_version": MANIFEST_VERSION_RC2,
        "schema_version": RC2_SCHEMA_VERSION,
        "release_state": _release_state(records),
        "provenance": _provenance_rc2(report, cache),
        "files": [{"name": filename, "sha256": sha256(data).hexdigest(), "size_bytes": len(data)}],
        "counts": {**_counts(records), "decision_kinds": _kinds(records)},
        "attribution": ATTRIBUTION_RC2,
        "unresolved_blockers": BLOCKERS_RC2,
        "composition": _composition(cache),
        "baseline": _baseline(cache),
        "besl_o_ruling": _ruling(),
    }


def render_manifest(manifest: dict[str, object]) -> bytes:
    return (_pretty(manifest) + "\n").encode()
