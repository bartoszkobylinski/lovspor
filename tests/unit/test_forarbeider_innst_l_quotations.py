"""FC5 for an Innst. L: quotations verified against their source (#1391).

The Innst. is the real Innst. 257 L (2016-2017), signed 2017-04-19, from
``tests/fixtures/stortinget``. The lovverk versions it is checked against are
constructed (``tests/fixtures/lovverk-quotations``, README there): lovverk's
history begins in 2026, so no real version covers 2017. Variants of the
document change one passage of the served bytes, named at each use.
"""

import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider import (
    legal_assessment_commands,
    privacy_clearance_commands,
    simple_publish_commands,
)
from lovspor.forarbeider.document_models import Span, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_stage_commands import (
    INNST_RULES,
    INNST_RULES_V2,
    InnstPolicyRequest,
    innst_policy,
)
from lovspor.forarbeider.policy_evaluation import evaluate_policy_v2, parse_decision_v2
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.publication_policy import (
    PolicyProvenance,
    PublicationPolicy,
    PublicationPolicyV2,
    RightsRule,
    RightsRuleV2,
    parse_policy_v2,
    policy_digest,
    policy_text,
)
from lovspor.forarbeider.quotation_corpus import (
    document_text,
    gather_sources,
    statute_version,
    wanted,
)
from lovspor.forarbeider.quotation_models import (
    OfficialDocument,
    QuotationProof,
    QuotationSources,
    StatuteVersion,
    parse_sources,
    sha256_text,
    sources_text,
)
from lovspor.forarbeider.quotation_verify import (
    quote_context,
    reference,
    signature_date,
    verify_quotation,
)
from lovspor.forarbeider.simple_publish import check_publishable, render
from lovspor.forarbeider.span_assessment_innst import (
    COMMITTEE_SPAN_RULES,
    assess_innstilling,
    assess_innstilling_v2,
)
from lovspor.forarbeider.span_assessment_models import (
    EntryAssessment,
    Evidence,
    PrivacyState,
    RightsClass,
    SpanAssessment,
)
from lovspor.forarbeider.version_manifest import StortingetEvidence
from lovspor.mcp_forarbeider import ForarbeiderDataset
from lovspor.timetravel import RevisionResult, list_revisions, resolve_commit
from tests.unit import test_forarbeider_innst_l_operator_path as operator_path
from tests.unit import test_forarbeider_innst_l_publish as innst
from tests.unit import test_forarbeider_simple_publish as simple
from tests.unit.forarbeider_authorization_support import Key, new_key
from tests.unit.forarbeider_mcp_fixtures import INNST_ID, write
from tests.unit.forarbeider_release_support import private
from tests.unit.test_forarbeider_innst_l_fc5 import extract, payload
from tests.unit.test_forarbeider_innst_l_fc6 import body
from tests.unit.test_forarbeider_simple_d10 import pinned, root_of

CORPUS = Path(__file__).parents[1] / "fixtures" / "lovverk-quotations"
ID = "inns-201617-257l"
DOCUMENT = f"stortinget-{ID}"
LAW = "lover/naturmangfoldloven-nml.md"
OLD, NEW = "a" * 40, "b" * 40
#: Naturmangfoldloven § 18 first to third paragraph, quoted in the summary (chapter 2).
STATUTE_QUOTE = tuple(f"{DOCUMENT}-ch2/region/{n}" for n in range(47, 56))
STATUTE_INTRO = f"{DOCUMENT}-ch2/region/46"
#: The same provision quoted in the remarks, with "nødvendigskje" as the source writes it.
MISTYPED_QUOTE = f"{DOCUMENT}-ch3/region/42"
#: The Prop.'s words, introduced by the majority's own sentence (``Subsek2[3]/A[3]``).
PROP_QUOTE, PROP_INTRO = f"{DOCUMENT}-ch3/region/70", f"{DOCUMENT}-ch3/region/69"
SIGNED = date(2017, 4, 19)
PROP_63 = "Prop. 63 L (2016\u20132017)"


def markdown(name: str) -> str:
    return (CORPUS / name).read_text(encoding="utf-8")


def version(
    name: str = "nml-2016.md", sha: str = OLD, content: str | None = None
) -> StatuteVersion:
    revision = RevisionResult(content or markdown(name), sha, datetime(2026, 4, 26, tzinfo=UTC))
    found = statute_version(revision, LAW, frozenset({"17", "18", "19"}))
    assert found is not None
    return found


def prop(citation: str = PROP_63, text: str | None = None) -> OfficialDocument:
    return OfficialDocument(
        document_id="regjeringen-0000063",
        citation=citation,
        corpus_commit=OLD,
        path="forarbeider/documents/regjeringen-0000063.md",
        version_id="1" * 64,
        text=text or document_text(markdown("prop-63-l.md")),
    )


def sources(
    *statutes: StatuteVersion, documents: tuple[OfficialDocument, ...] = ()
) -> QuotationSources:
    return QuotationSources(document_id=DOCUMENT, statutes=statutes, documents=documents)


def variant(pattern: str, replacement: str) -> bytes:
    """Innst. 257 L with the one passage ``pattern`` matches replaced."""
    text, count = re.subn(pattern, replacement, payload(ID).decode(), count=1)
    assert count == 1
    return text.encode()


def read(given: QuotationSources | None, raw: bytes | None = None) -> dict[str, EntryAssessment]:
    found = assess_innstilling(extract(ID, raw), given)
    return {item.entry_id: item for item in found.entries}


def pair(item: EntryAssessment) -> tuple[RightsClass, Evidence]:
    return item.rights, item.evidence


STATUTE = (RightsClass.STATUTE_TEXT, Evidence.VERIFIED_QUOTATION)
OFFICIAL = (RightsClass.OFFICIAL_TEXT, Evidence.VERIFIED_QUOTATION)
UNKNOWN = (RightsClass.UNKNOWN, Evidence.INSUFFICIENT)


# --- statute quotations ----------------------------------------------------------------


def test_a_statute_quoted_as_in_force_on_the_signing_day_is_statute_text() -> None:
    found = read(sources(version(), version("nml-2017.md", NEW)))
    proofs = {found[i].quotation for i in STATUTE_QUOTE}
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {STATUTE}
    assert all(found[i].evidence_entries == (STATUTE_INTRO,) for i in STATUTE_QUOTE)
    assert all(found[i].rights_reasons == ("quotation", "verified_statute") for i in STATUTE_QUOTE)
    (proof,) = proofs
    assert proof is not None
    provision = next(p for p in version().provisions if p.section == "18")
    assert proof == QuotationProof(
        kind="statute",
        source_document_id="nl-20090619-100",
        locator="§ 18",
        source_version=f"lovverk@{OLD}:{LAW}",
        source_text_sha256=sha256_text(provision.text),
        valid_on=SIGNED,
        match="partial",
    )
    assert proof.rule == "verified-quotation/1"


def test_the_quoted_text_is_kept_as_the_document_writes_it() -> None:
    spans = {e.id: e for p in extract(ID).parts for e in p.entries if isinstance(e, Span)}
    found = read(sources(version()))
    assert spans[STATUTE_QUOTE[1]].text.startswith("a) for å beskytte")
    assert all(found[i].text_sha256 == text_digest(spans[i].text) for i in STATUTE_QUOTE)


def test_a_quotation_of_the_whole_provision_is_a_full_match() -> None:
    whole = markdown("nml-2016.md").replace(
        "Kommunen kan gi tillatelse til uttak av hjortevilt og bever for å avverge skade "
        "etter § 18 første ledd bokstav b.\n",
        "",
    )
    found = read(sources(version(content=whole)))
    assert {found[i].quotation.match for i in STATUTE_QUOTE if found[i].quotation} == {"full"}


def test_a_quotation_that_differs_by_one_space_is_not_verified() -> None:
    found = read(sources(version()))
    assert found[MISTYPED_QUOTE].rights_reasons == ("quotation_origin_unproved",)
    assert pair(found[MISTYPED_QUOTE]) == UNKNOWN


def test_a_quotation_of_a_later_version_than_the_one_in_force_is_not_verified() -> None:
    later = variant(r"kan om nødvendig\s+skje på annens eiendom", "kan skje på andres eiendom")
    found = read(sources(version(), version("nml-2017.md", NEW)), later)
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


def test_no_version_in_force_on_the_signing_day_leaves_it_unknown() -> None:
    found = read(sources(version("nml-2017.md", NEW)))
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


def test_versions_in_force_that_disagree_choose_none() -> None:
    other = markdown("nml-2016.md").replace("Kongen kan ved forskrift", "Kongen kan ved vedtak")
    found = read(sources(version(), version(content=other, sha=NEW)))
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


def test_the_earliest_of_agreeing_versions_is_named() -> None:
    later = markdown("nml-2016.md").replace(
        '"2017-05-02T08:00:00+00:00"', '"2017-05-09T08:00:00+00:00"'
    )
    found = read(sources(version(content=later, sha=NEW), version()))
    assert found[STATUTE_QUOTE[0]].quotation is not None
    assert found[STATUTE_QUOTE[0]].quotation.source_version == f"lovverk@{OLD}:{LAW}"


def test_a_quotation_said_to_be_another_provision_is_not_verified() -> None:
    wrong = variant(r"(257l-71\">Naturmangfoldloven\s+§\s*)18", r"\g<1>19")
    assert {pair(read(sources(version()), wrong)[i]) for i in STATUTE_QUOTE} == {UNKNOWN}
    nineteen = next(p.text for p in version().provisions if p.section == "19").splitlines()[1:]
    context = quote_context(extract(ID), sources(version()))
    assert verify_quotation(nineteen, "Naturmangfoldloven § 18 lyder:", context) is None
    proof = verify_quotation(nineteen, "Naturmangfoldloven § 19 lyder:", context)
    assert proof is not None
    assert proof.locator == "§ 19"


def test_an_act_not_in_the_sources_or_named_by_two_acts_leaves_it_unknown() -> None:
    twin = version().model_copy(update={"act_id": "nl-20090619-999"})
    assert {pair(read(sources())[i]) for i in STATUTE_QUOTE} == {UNKNOWN}
    assert {pair(read(sources(version(), twin))[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


def test_without_a_signature_date_no_version_is_chosen() -> None:
    undated = variant(r"den 19\.\s*april 2017", "")
    assert signature_date(extract(ID, undated)) is None
    assert signature_date(extract(ID)) == SIGNED
    assert {pair(read(sources(version()), undated)[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


def test_a_statute_quoted_in_a_hearing_submission_stays_third_party() -> None:
    hearing = variant(
        r"257l-71\">Naturmangfoldloven",
        '257l-71">Høringsinstansen Naturvernforbundet viser til at naturmangfoldloven',
    )
    found = read(sources(version()), hearing)
    assert {found[i].rights for i in STATUTE_QUOTE} == {RightsClass.THIRD_PARTY_WORK}


def test_a_quotation_mixing_statute_and_other_words_stays_omitted() -> None:
    mixed = variant(r"forskrift om slikt\s+uttak\.»", "forskrift om slikt uttak. Vi mener dette.»")
    assert {pair(read(sources(version()), mixed)[i]) for i in STATUTE_QUOTE} == {UNKNOWN}


# --- official documents ----------------------------------------------------------------


def test_the_props_words_published_in_lovverk_are_official_text() -> None:
    found = read(sources(documents=(prop(),)))
    proof = found[PROP_QUOTE].quotation
    assert pair(found[PROP_QUOTE]) == OFFICIAL
    assert found[PROP_QUOTE].evidence_entries == (PROP_INTRO,)
    assert proof is not None
    assert (proof.kind, proof.source_document_id, proof.locator) == (
        "official_document",
        "regjeringen-0000063",
        "document",
    )
    assert proof.source_version.endswith(f"#version_id={'1' * 64}")
    assert proof.source_text_sha256 == sha256_text(prop().text)
    assert proof.valid_on is None


def test_a_prop_not_published_or_saying_otherwise_leaves_it_unknown() -> None:
    other = prop("Prop. 64 L (2016\u20132017)")
    changed = prop(text=prop().text.replace("tilstrekkelig mange", "mange"))
    for given in (sources(), sources(documents=(other,)), sources(documents=(changed,))):
        assert pair(read(given)[PROP_QUOTE]) == UNKNOWN


def test_proposisjonen_is_the_prop_the_kildedok_names() -> None:
    context = quote_context(extract(ID), sources(documents=(prop(),)))
    assert context.own_proposition == PROP_63
    assert reference("Det står i Prop. 63 L (2016-2017):").citations == {PROP_63}


# --- the committee's own words ---------------------------------------------------------


def test_the_committees_sentence_introducing_a_quotation_stays_its_text() -> None:
    found = read(None)
    assert pair(found[PROP_INTRO]) == (RightsClass.OFFICIAL_TEXT, Evidence.COMMITTEE_AUTHORSHIP)
    assert pair(found[PROP_QUOTE]) == UNKNOWN


def test_a_writer_verb_before_an_inline_quotation_still_leaves_it_unknown() -> None:
    quoting = variant(
        r"at når det gjelder begrepet «andre",
        "at regjeringen skriver at begrepet «andre",
    )
    assert pair(read(None, quoting)[PROP_INTRO]) == UNKNOWN


# --- what does not change --------------------------------------------------------------


def test_without_sources_no_quotation_is_verified_and_no_record_carries_a_proof() -> None:
    reading = assess_innstilling(extract(ID))
    assert reading.rules == COMMITTEE_SPAN_RULES == "stortinget-committee-spans/2"
    assert not any(item.evidence is Evidence.VERIFIED_QUOTATION for item in reading.entries)
    assert all('"quotation"' not in item.model_dump_json() for item in reading.entries)


@pytest.mark.parametrize("publication_id", ["inns-201617-004l", ID, "inns-201920-296l"])
def test_privacy_is_screened_exactly_as_without_sources(publication_id: str) -> None:
    extraction = extract(publication_id)
    given = sources(version(), documents=(prop(),)).model_copy(
        update={"document_id": extraction.document_id}
    )
    plain, checked = assess_innstilling(extraction), assess_innstilling(extraction, given)
    assert [(i.entry_id, i.privacy, i.privacy_reasons) for i in plain.entries] == [
        (i.entry_id, i.privacy, i.privacy_reasons) for i in checked.entries
    ]


def test_sources_gathered_for_another_document_are_refused() -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        assess_innstilling(extract(), sources(version()))
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


def test_the_v2_record_carries_the_proof_and_reads_back() -> None:
    given = StortingetEvidence(body(ID), ID, quotations=sources(version()))
    record = assess_innstilling_v2(given)
    entries = {item.entry_id: item for item in record.entries}
    assert pair(entries[STATUTE_QUOTE[0]]) == STATUTE
    assert entries[STATUTE_QUOTE[0]].model_dump()["quotation"]["locator"] == "§ 18"
    assert record.version_id == assess_innstilling_v2(StortingetEvidence(body(ID), ID)).version_id


# --- the records -----------------------------------------------------------------------


def _entry(**changes: object) -> EntryAssessment:
    proof = QuotationProof(
        kind="statute",
        source_document_id="nl-20090619-100",
        locator="§ 18",
        source_version="lovverk@x",
        source_text_sha256="0" * 64,
        valid_on=SIGNED,
        match="full",
    )
    fields: dict[str, object] = {
        "entry_id": "e",
        "entry": "span",
        "part_id": None,
        "source_sha256": None,
        "text_sha256": None,
        "rights": RightsClass.STATUTE_TEXT,
        "evidence": Evidence.VERIFIED_QUOTATION,
        "rights_reasons": ("quotation",),
        "evidence_entries": (),
        "privacy": PrivacyState.NO_DETECTOR_HIT,
        "privacy_reasons": (),
        "candidate_rights": "quotation_requires_assessment",
        "candidate_privacy": "no_detector_hit",
        "quotation": proof,
    }
    return EntryAssessment.model_validate({**fields, **changes})


def test_a_proof_is_carried_exactly_by_verified_quotation_of_its_class() -> None:
    assert _entry().quotation is not None
    with pytest.raises(ValidationError, match="exactly by verified_quotation"):
        _entry(quotation=None)
    with pytest.raises(ValidationError, match="exactly by verified_quotation"):
        _entry(evidence=Evidence.STRUCTURE)
    with pytest.raises(ValidationError, match="statute_text or official_text by its kind"):
        _entry(rights=RightsClass.OFFICIAL_TEXT)


def test_schema_1_never_carries_a_verified_quotation() -> None:
    fields = {
        "document_id": "d",
        "version_id": "0" * 64,
        "extraction_sha256": "0" * 64,
        "classification_sha256": "0" * 64,
        "source_sha256s": (),
        "source_state": "unknown",
        "entries": (_entry(),),
    }
    with pytest.raises(ValidationError, match="only in span-assessment/2"):
        SpanAssessment.model_validate(fields)


def test_the_sources_record_reads_back_only_as_canonical_bytes() -> None:
    given = sources(version(), documents=(prop(),))
    raw = sources_text(given).encode()
    assert parse_sources(raw) == given
    with pytest.raises(ForarbeiderRefusedError):
        parse_sources(raw.replace(b"\n", b"\n ", 1))
    with pytest.raises(ValidationError, match="in force from before it was recorded"):
        StatuteVersion.model_validate({**version().model_dump(), "in_force_from": date(2018, 1, 1)})


# --- the policy ------------------------------------------------------------------------

_PROVENANCE = PolicyProvenance(drafted_by="owner", drafted_on=date(2026, 12, 22), basis=("x",))


def _policy(*rules: RightsRuleV2, **changes: object) -> PublicationPolicyV2:
    fields: dict[str, object] = {
        "policy_id": "innst-l",
        "policy_version": 2,
        "source_provider": "data.stortinget.no",
        "document_types": ("innst-l",),
        "rights_rules": rules,
        "attachment_rules": (),
        "legal_assessment_sha256": "2" * 64,
        "provenance": _PROVENANCE,
    }
    return PublicationPolicyV2.model_validate({**fields, **changes})


QUOTED_STATUTE = RightsRuleV2(
    rights_class=RightsClass.STATUTE_TEXT,
    accepted_evidence=(Evidence.STRUCTURE, Evidence.VERIFIED_QUOTATION),
)


def test_a_policy_accepts_verified_quotation_only_on_its_terms() -> None:
    assert _policy(QUOTED_STATUTE).rights_rules == (QUOTED_STATUTE,)
    statement = RightsRuleV2(
        rights_class=RightsClass.PUBLIC_STATEMENT, accepted_evidence=(Evidence.VERIFIED_QUOTATION,)
    )
    with pytest.raises(ValidationError, match="statute_text or official_text"):
        _policy(statement)
    with pytest.raises(ValidationError, match="data.stortinget.no only"):
        _policy(QUOTED_STATUTE, source_provider="regjeringen.no", document_types=("prop-l",))
    with pytest.raises(ValidationError, match="needs legal_assessment_sha256"):
        _policy(QUOTED_STATUTE, legal_assessment_sha256=None)
    with pytest.raises(ValidationError, match="needs a schema 2 policy"):
        PublicationPolicy(
            policy_id="prop-l",
            policy_version=1,
            document_types=("prop-l",),
            attachment_rules=(),
            provenance=_PROVENANCE,
            rights_rules=(
                RightsRule(
                    rights_class=RightsClass.STATUTE_TEXT,
                    accepted_evidence=(Evidence.VERIFIED_QUOTATION,),
                ),
            ),
        )


def test_the_innst_l_v1_rules_leave_a_verified_quotation_unresolved() -> None:
    given = StortingetEvidence(body(ID), ID, quotations=sources(version()))
    old = {e.entry_id: e for e in evaluate_policy_v2(given, _policy(*INNST_RULES)).entries}
    rules = (INNST_RULES[0], QUOTED_STATUTE)
    new = {e.entry_id: e for e in evaluate_policy_v2(given, _policy(*rules)).entries}
    assert {old[i].decision for i in STATUTE_QUOTE} == {"unresolved"}
    assert {new[i].decision for i in STATUTE_QUOTE} == {"allow"}
    unchanged = [i for i in old if i not in STATUTE_QUOTE]
    assert [old[i].decision for i in unchanged] == [new[i].decision for i in unchanged]


# --- gathering from a lovverk checkout -------------------------------------------------


def _git(repo: Path, *args: str, when: str = "2026-04-26T12:00:00+00:00") -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def checkout(root: Path) -> Path:
    """A lovverk checkout: two versions of the act, the Prop., and uncommitted files."""
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "commit.gpgsign", "false")
    law, document = root / LAW, root / "forarbeider" / "documents" / "regjeringen-0000063.md"
    law.parent.mkdir(parents=True)
    document.parent.mkdir(parents=True)
    for name, when in (("nml-2016.md", "2026-04-26T12:00:00+00:00"), ("nml-2017.md", "")):
        law.write_text(markdown(name), encoding="utf-8")
        document.write_text(markdown("prop-63-l.md"), encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", name, when=when or "2026-07-01T12:00:00+00:00")
    (root / "lover" / "uncommitted-naturmangfoldloven.md").write_text(
        markdown("nml-2016.md").replace("nl-20090619-100", "nl-0"), encoding="utf-8"
    )
    return root


def test_gather_reads_every_committed_version_and_the_cited_prop(tmp_path: Path) -> None:
    repo = checkout(tmp_path / "lovverk")
    gathered = gather_sources(extract(ID), repo)
    assert [(v.in_force_from, v.recorded_on) for v in gathered.statutes] == [
        (date(2017, 6, 16), date(2017, 7, 3)),
        (date(2016, 11, 18), date(2017, 5, 2)),
    ]
    assert {v.act_id for v in gathered.statutes} == {"nl-20090619-100"}
    assert all([p.section for p in v.provisions] == ["18"] for v in gathered.statutes)
    assert [d.citation for d in gathered.documents] == [PROP_63]
    head = resolve_commit(repo)
    assert len(list_revisions(repo, LAW, head)) == 2
    assert list_revisions(repo, "lover/uncommitted-naturmangfoldloven.md", head) == []
    found = read(gathered)
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {STATUTE}
    assert pair(found[PROP_QUOTE]) == OFFICIAL


def test_a_version_without_its_last_change_in_force_is_not_taken() -> None:
    undated = markdown("nml-2016.md").replace('"2016-11-18"', "null")
    revision = RevisionResult(undated, OLD, datetime(2026, 4, 26, tzinfo=UTC))
    assert statute_version(revision, LAW, frozenset({"18"})) is None


def test_gather_asks_for_what_the_paragraphs_before_quotations_name() -> None:
    asked = wanted(extract(ID))
    assert "naturmangfoldloven" in asked.acts
    assert "18" in asked.sections
    assert PROP_63 in asked.citations


# --- the operator's path ---------------------------------------------------------------


def test_the_operator_stages_the_sources_and_the_decision_reads_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Can the new evidence be reached with supported commands only? Stage, quotations, decide."""
    monkeypatch.setitem(
        operator_path.BODIES,
        f"doc-{ID}.xml",
        f"{operator_path.EXPORT}publikasjon?publikasjonid={ID}",
    )
    desk = operator_path.Desk(tmp_path / "desk")
    operator_path.stage(desk, ID)
    lovverk = checkout(tmp_path / "lovverk")
    staged = desk.staged(ID)
    said = desk.ops(
        "forarbeider-innst-quotations", "--staged", str(staged), "--lovverk", str(lovverk)
    )
    assert said.exit_code == 0, said.output
    assert (
        f"quotations {DOCUMENT}: 2 statute versions, 1 documents; verified 10 spans" in said.output
    )
    written = staged / "quotations.json"
    assert written.stat().st_mode & 0o777 == 0o600
    assert parse_sources(written.read_bytes()) == gather_sources(extract(ID), lovverk)
    for rules, expected in (
        (INNST_RULES, "unresolved"),
        ((INNST_RULES[0], QUOTED_STATUTE), "allow"),
    ):
        chosen = private(
            tmp_path / f"policy-{expected}.json", policy_text(_policy(*rules)).encode()
        )
        operator_path.decide(desk, ID, chosen)
        decision = parse_decision_v2((staged / "decision.json").read_bytes())
        decided = {e.entry_id: e.decision for e in decision.entries}
        assert {decided[i] for i in STATUTE_QUOTE} == {expected}


def test_the_quotations_command_refuses_a_directory_that_is_no_checkout(tmp_path: Path) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    operator_path.stage(desk, operator_path.LINKED)
    staged = str(desk.staged(operator_path.LINKED))
    said = desk.ops("forarbeider-innst-quotations", "--staged", staged, "--lovverk", str(tmp_path))
    assert said.exit_code == 1
    assert "not a lovverk checkout" in said.output


# --- policy version 2 through the supported command ------------------------------------

#: The published innst-l v1 policy (policy_sha256 in the lovverk front matter of the
#: first ten), rebuilt from its own provenance: version 1 bytes did not move.
PUBLISHED_V1 = "449e4a99b8659f4f8c986f326625837dededc4f46b6c852f8e9f13ad17086b2b"
QUOTED_PAIRS = [
    {"rights_class": "statute_text", "evidence": "verified_quotation"},
    {"rights_class": "official_text", "evidence": "verified_quotation"},
]
V1_PAIRS = [
    {"rights_class": "official_text", "evidence": "committee_authorship"},
    {"rights_class": "statute_text", "evidence": "structure"},
]


def test_policy_version_1_keeps_the_published_bytes() -> None:
    request = InnstPolicyRequest(
        policy_id="innst-l",
        policy_version=1,
        drafted_by="owner",
        drafted_on=date(2026, 12, 20),
        basis=(
            "owner decisions O1-O6, #1373 (2026-12-18, 2026-12-19, 2026-12-20)",
            "D10 family assessment d10-family-innst-l-rev1",
        ),
    )
    d10 = "cc71ba090a2b0175f1994712d6234e34aec2ae9a1b8018b5ddf20da8cc2280f7"
    assert policy_digest(innst_policy(request, d10)) == PUBLISHED_V1
    assert innst_policy(request, d10).rights_rules == INNST_RULES


def _policy_command(desk: Any, record: Path, version: int) -> Any:
    fields = {
        "policy_id": "innst-l",
        "policy_version": version,
        "drafted_by": "owner",
        "drafted_on": "2026-12-22",
        "basis": ["D10 Innst. L", "#1391"],
    }
    request = private(
        desk.root / "private" / f"request-{version}.json", json.dumps(fields).encode()
    )
    out = desk.root / "private" / f"policy-{version}.json"
    said = desk.ops(
        "forarbeider-innst-policy",
        "--request",
        str(request),
        "--d10-record",
        str(record),
        "--out",
        str(out),
    )
    return said, out


@pytest.fixture(scope="module")
def owner_key(tmp_path_factory: pytest.TempPathFactory) -> Key:
    return new_key(tmp_path_factory.mktemp("throwaway-keys"), "owner")


@pytest.fixture
def trust(owner_key: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TrustRoot:
    """A synthetic root of a throwaway key, pinned for every command that verifies."""
    chosen = pinned(monkeypatch, root_of(tmp_path / "root", owner_key))
    for module in (legal_assessment_commands, privacy_clearance_commands, simple_publish_commands):
        monkeypatch.setattr(module, "load_trust_root", lambda: chosen)
    return chosen


def test_policy_version_2_needs_a_d10_covering_both_quotation_pairs(
    owner_key: Key, trust: TrustRoot, tmp_path: Path
) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    narrow = operator_path.d10(desk, owner_key, V1_PAIRS)
    said, out = _policy_command(desk, narrow, 2)
    assert said.exit_code == 1
    assert (
        "d10 does not cover official_text/verified_quotation,statute_text/verified_quotation"
        in (said.output)
    )
    assert not out.exists()
    said, out = _policy_command(desk, narrow, 1)
    assert said.exit_code == 0, said.output
    assert parse_policy_v2(out.read_bytes()).rights_rules == INNST_RULES


@pytest.mark.parametrize("version", [0, 3, 99])
def test_a_policy_version_other_than_1_or_2_is_refused(
    owner_key: Key, trust: TrustRoot, tmp_path: Path, version: int
) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    wide = operator_path.d10(desk, owner_key, [*V1_PAIRS, *QUOTED_PAIRS])
    said, out = _policy_command(desk, wide, version)
    assert said.exit_code == 1
    assert "schema_invalid" in said.output
    assert not out.exists()


def test_policy_version_2_writes_the_rules_that_clear_verified_quotations(
    owner_key: Key, trust: TrustRoot, tmp_path: Path
) -> None:
    desk = operator_path.Desk(tmp_path / "desk")
    wide = operator_path.d10(desk, owner_key, [*V1_PAIRS, *QUOTED_PAIRS])
    said, out = _policy_command(desk, wide, 2)
    assert said.exit_code == 0, said.output
    written = parse_policy_v2(out.read_bytes())
    assert written.rights_rules == INNST_RULES_V2
    assert written.legal_assessment_sha256 == hashlib.sha256(wide.read_bytes()).hexdigest()


# --- published provenance --------------------------------------------------------------

LINKED = "inns-202425-142l"
#: Innst. 142 L with its utvalg quotation said to be the Prop.'s: constructed, never served.
PROP_30 = "Prop. 30 L (2024\u20132025)"
QUOTED_LINKED = f"stortinget-{LINKED}-ch4/region/25"


def _cited_linked() -> bytes:
    text, count = re.subn(
        r"og det vises til utvalget,\s+som skrev:",
        "og det vises til Prop. 30 L (2024\u20132025), som skrev:",
        payload(LINKED).decode(),
    )
    assert count == 1
    return text.encode()


def _published_with_quotation(policy: PublicationPolicyV2) -> bytes:
    raw = _cited_linked()
    passage = (
        "En full informasjonstilgang kan bare sikres gjennom at en rekke offentlige organer får "
        "plikt til å utlevere dokumenter til kommisjonen, og til å bistå med å opplyse de sakene "
        "som kommisjonen undersøker."
    )
    document = prop(PROP_30, text=f"6 Departementets vurderinger\n{passage}")
    quoted = sources(documents=(document,)).model_copy(
        update={"document_id": f"stortinget-{LINKED}"}
    )
    source = StortingetEvidence(body(LINKED, raw), LINKED, innst.OFFICIAL_PDF, quoted)
    staged = innst.innst_staged(source, policy=policy)._replace(
        quotations=sources_text(quoted).encode()
    )
    return render(check_publishable(staged, innst.RECORD, innst.fake(innst.innst_binding(source))))


def test_a_published_verified_quotation_carries_its_proof_in_the_front_matter() -> None:
    rules = (INNST_RULES_V2[0], INNST_RULES_V2[1])
    text = _published_with_quotation(innst.innst_policy(rights_rules=rules)).decode()
    (proof,) = innst.front(text)["quotations"]
    assert proof == {
        "part": f"stortinget-{LINKED}-ch4",
        "location": QUOTED_LINKED,
        "rule": "verified-quotation/1",
        "kind": "official_document",
        "source_document_id": "regjeringen-0000063",
        "locator": "document",
        "source_version": f"lovverk@{OLD}:forarbeider/documents/regjeringen-0000063.md"
        f"#version_id={'1' * 64}",
        "source_text_sha256": proof["source_text_sha256"],
        "valid_on": None,
        "match": "partial",
    }
    assert "«En full informasjonstilgang" in innst.body_of(text)


def test_a_verified_quotation_not_published_leaves_no_proof() -> None:
    text = _published_with_quotation(innst.innst_policy()).decode()
    assert "quotations" not in innst.front(text)


#: Innst. 142 L as the simple path publishes it, measured on origin/main 389bf89c.
INNST_142_PIN = "8d27d16e65892606e7f77fc5930b13ff9f6d1ef866230ea6c5dc58238beabf5c"
#: The pinned invented Prop. of test_forarbeider_simple_publish, measured on 389bf89c.
PROP_PIN = "94989b5f1b1a23bb1e71fe46a8c78ec7d68abeb7a865f8d0491313552b1dc60c"


def test_files_without_a_verified_quotation_keep_their_bytes() -> None:
    assert hashlib.sha256(innst.published().encode()).hexdigest() == INNST_142_PIN
    source = simple.clean_evidence()
    checked = check_publishable(
        simple.staged(source), simple.RECORD, simple.fake(simple.binding(source))
    )
    assert hashlib.sha256(render(checked)).hexdigest() == PROP_PIN


def test_mcp_serves_the_proof_as_published_under_labels(tmp_path: Path) -> None:
    rules = (INNST_RULES_V2[0], INNST_RULES_V2[1])
    raw = _published_with_quotation(innst.innst_policy(rights_rules=rules))
    write(tmp_path, INNST_ID, raw)
    (row,) = ForarbeiderDataset(tmp_path).list_forarbeider()["documents"]
    assert row["labels"]["quotations"] == innst.front(raw.decode())["quotations"]


@pytest.mark.parametrize("changed_path", [LAW, "forarbeider/documents/regjeringen-0000063.md"])
@pytest.mark.parametrize("change", ["delete", "replace"])
def test_gather_ignores_working_tree_changes_to_committed_sources(
    tmp_path: Path, changed_path: str, change: str
) -> None:
    repo = checkout(tmp_path / "lovverk")
    expected = gather_sources(extract(ID), repo)
    path = repo / changed_path
    if change == "delete":
        path.unlink()
    else:
        path.write_text("uncommitted replacement\n", encoding="utf-8")

    assert gather_sources(extract(ID), repo) == expected


def test_gather_ignores_stray_untracked_files(tmp_path: Path) -> None:
    """Files no commit holds, one named like the act and one citing the Prop., give nothing."""
    repo = checkout(tmp_path / "lovverk")
    expected = gather_sources(extract(ID), repo)
    stray_law = markdown("nml-2017.md").replace("nl-20090619-100", "nl-20090619-777")
    (repo / "lover" / "stray-naturmangfoldloven.md").write_text(stray_law, encoding="utf-8")
    stray_prop = markdown("prop-63-l.md").replace("regjeringen-0000063", "regjeringen-0000777")
    (repo / "forarbeider" / "documents" / "regjeringen-0000777.md").write_text(
        stray_prop, encoding="utf-8"
    )
    assert gather_sources(extract(ID), repo) == expected
    assert {v.act_id for v in expected.statutes} == {"nl-20090619-100"}
    assert [d.document_id for d in expected.documents] == ["regjeringen-0000063"]
