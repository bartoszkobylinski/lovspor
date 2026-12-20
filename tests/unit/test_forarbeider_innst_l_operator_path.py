"""An Innst. L from stored API bodies to a lovverk file through supported commands only (#1373).

The operator's question (CLAUDE.md, "a new field is not shipped until an
operator can reach it"): can every staged file ``forarbeider-publish`` reads be
reached with ``lovspor`` commands alone? Each step below runs the CLI: stage,
link, the D10 prepare and verify, the policy, the decision, the privacy
clearance prepare and verify, and the publication. Signing is the owner's
``ssh-keygen`` and is done here with a throwaway key; the trust root is
synthetic and pinned for the test, as ``test_forarbeider_simple_d10`` does.

The bodies are the real fixtures of ``tests/fixtures/stortinget``; the fetch run
record that names their URLs is written here, with made-up retrieval times. No
request is made.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.forarbeider import (
    legal_assessment_commands,
    privacy_clearance_commands,
    simple_publish_commands,
)
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.innst_stage_commands import INNST_RULES
from lovspor.forarbeider.policy_evaluation import parse_decision_v2
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.publication_policy import parse_policy_v2
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.simple_publish_commands import PRIVACY_CLEARANCE, document_path
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from lovspor.stortinget_fetch.models import FetchOutcome, FetchRecord, FetchRun, RobotsRecord
from tests.unit.forarbeider_authorization_support import Key, new_key, sign
from tests.unit.forarbeider_release_support import private, said_digest
from tests.unit.test_forarbeider_innst_l_fc6 import OFFICIAL_PDF
from tests.unit.test_forarbeider_simple_d10 import lovverk, pinned, root_of

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
EXPORT = "https://data.stortinget.no/eksport/"
LINKED = "inns-202425-142l"
HIT = "inns-201617-004l"
FETCHED_AT = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
#: The bodies and the URLs a fetch run stored them from; the Lovvedtak by its own id.
BODIES = {
    f"doc-{LINKED}.xml": f"{EXPORT}publikasjon?publikasjonid={LINKED}",
    f"doc-{HIT}.xml": f"{EXPORT}publikasjon?publikasjonid={HIT}",
    "sak-100890.xml": f"{EXPORT}sak?sakid=100890",
    "voteringer-100890.xml": f"{EXPORT}voteringer?sakid=100890",
    "doc-vedtak-202425-034.xml": f"{EXPORT}publikasjon?publikasjonid=vedtak-202425-034",
}
CHECK = "2026-12-20T12:00:00+00:00"
_COVERS = re.compile(r"^covers (\S+)$", re.MULTILINE)


@pytest.fixture(scope="module")
def owner(tmp_path_factory: pytest.TempPathFactory) -> Key:
    return new_key(tmp_path_factory.mktemp("throwaway-keys"), "owner")


@pytest.fixture
def root(owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TrustRoot:
    """The synthetic root, pinned and read by every command that verifies a signature."""
    chosen = pinned(monkeypatch, root_of(tmp_path / "root", owner))
    for module in (legal_assessment_commands, privacy_clearance_commands, simple_publish_commands):
        monkeypatch.setattr(module, "load_trust_root", lambda: chosen)
    return chosen


class Desk:
    """The owner's private directories: fetched bodies, staging, the release workspace."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.fetched = root / "fetched"
        self.run = self.fetched / "stortinget-fetch-run-20261218T120000+0000.json"
        self.workspace = root / "workspace"
        self.lovverk = lovverk(root / "lovverk")
        self._fetch()

    def _fetch(self) -> None:
        records = [self._store(name, url) for name, url in BODIES.items()]
        robots = RobotsRecord(
            url="https://data.stortinget.no/robots.txt",
            status=404,
            published=False,
            retrieved_at=FETCHED_AT,
        )
        run = FetchRun(
            user_agent="test",
            started_at=FETCHED_AT,
            robots=robots,
            delay_seconds=2.0,
            records=tuple(records),
        )
        private(self.run, run.model_dump_json(indent=2).encode())

    def _store(self, name: str, url: str) -> FetchRecord:
        payload = (FIXTURES / name).read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        private(self.fetched / f"{digest}.xml", payload)
        return FetchRecord(
            url=url,
            outcome=FetchOutcome.FETCHED,
            retrieved_at=FETCHED_AT,
            status=200,
            sha256=digest,
            size=len(payload),
        )

    def body(self, name: str) -> Path:
        digest = hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest()
        return self.fetched / f"{digest}.xml"

    def staged(self, publication_id: str) -> Path:
        return self.root / "staged" / f"stortinget-{publication_id}"

    def ops(self, *args: str) -> Any:
        return CliRunner().invoke(app, ["ops", *args])

    def policy_desk(self, *args: str) -> Any:
        head = ["forarbeider-release", "--workspace", str(self.workspace)]
        return self.ops(*head, "--ledger", str(self.root / "ledger"), "policy", *args)


def _ok(result: Any) -> str:
    assert result.exit_code == 0, result.output
    return str(result.output)


def stage(desk: Desk, publication_id: str, *pdf: str) -> str:
    (desk.root / "staged").mkdir(exist_ok=True, mode=0o700)
    body = desk.body(f"doc-{publication_id}.xml")
    args = ["--body", str(body), "--run", str(desk.run)]
    return _ok(
        desk.ops("forarbeider-innst-stage", *args, "--out", str(desk.staged(publication_id)), *pdf)
    )


def covers(*outputs: str) -> list[dict[str, str]]:
    """The union of the pairs each stage printed, as the owner's D10 request lists them."""
    pairs = sorted({pair for out in outputs for pair in _COVERS.findall(out)[0].split(",")})
    return [dict(zip(("rights_class", "evidence"), p.split("/"), strict=True)) for p in pairs]


def d10(desk: Desk, owner: Key, pairs: list[dict[str, str]]) -> Path:
    """Prepare the family D10 through the command, sign it as the owner does, verify it."""
    request = {
        "assessment_id": "synthetic-innst-family",
        "decided_on": "2026-12-19",
        "signed_at": "2026-12-19T10:00:00Z",
        "valid_from": "2026-12-19T00:00:00Z",
        "valid_until": "2029-12-19T00:00:00Z",
        "scope": {
            "kind": "family",
            "source_provider": "data.stortinget.no",
            "document_types": ["innst-l"],
            "covers": pairs,
        },
        "answers": [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS],
    }
    request_path = private(desk.root / "private" / "d10-request.json", json.dumps(request).encode())
    text = private(desk.root / "private" / "d10.md", b"# D10 Innst. L (synthetic)\n")
    out = _ok(
        desk.policy_desk(
            "legal-assessment-prepare", "--request", str(request_path), "--text", str(text)
        )
    )
    digest = said_digest(out, "legal_assessment")
    record = desk.workspace / "legal_assessments" / f"{digest}.json"
    private(record.with_name(f"{record.name}.sig"), sign(owner, record.read_bytes()))
    verified = _ok(desk.policy_desk("legal-assessment-verify", "--record", digest, "--at", CHECK))
    assert f"legal_assessment {digest}: verified" in verified
    return record


def policy(desk: Desk, record: Path) -> Path:
    fields = {
        "policy_id": "innst-l-first-ten",
        "policy_version": 1,
        "drafted_by": "owner",
        "drafted_on": "2026-12-19",
        "basis": ["D10 Innst. L", "#1373"],
    }
    request = private(desk.root / "private" / "policy-request.json", json.dumps(fields).encode())
    out = desk.root / "private" / "innst-l-policy.json"
    said = _ok(
        desk.ops(
            "forarbeider-innst-policy",
            "--request",
            str(request),
            "--d10-record",
            str(record),
            "--out",
            str(out),
        )
    )
    assert f"d10 {hashlib.sha256(record.read_bytes()).hexdigest()}" in said
    return out


def decide(desk: Desk, publication_id: str, chosen: Path) -> str:
    staged = str(desk.staged(publication_id))
    return _ok(desk.ops("forarbeider-decide", "--staged", staged, "--policy", str(chosen)))


def publish(desk: Desk, publication_id: str, record: Path) -> Any:
    args = ["--staged", str(desk.staged(publication_id)), "--d10-record", str(record)]
    return desk.ops("forarbeider-publish", *args, "--lovverk", str(desk.lovverk))


def published(desk: Desk, publication_id: str) -> str:
    path = desk.lovverk / document_path(f"stortinget-{publication_id}")
    return path.read_text(encoding="utf-8")


# --- the whole path ---------------------------------------------------------------------


def test_the_operator_takes_two_innst_from_stored_bodies_to_published_files(
    owner: Key, root: TrustRoot, tmp_path: Path
) -> None:
    desk = Desk(tmp_path / "desk")
    linked = stage(desk, LINKED, "--pdf-url", OFFICIAL_PDF)
    hit = stage(desk, HIT)
    bodies = ("sak-100890.xml", "voteringer-100890.xml", "doc-vedtak-202425-034.xml")
    link_args = [arg for name in bodies for arg in ("--body", str(desk.body(name)))]
    staged = str(desk.staged(LINKED))
    said = _ok(
        desk.ops("forarbeider-innst-link", "--staged", staged, "--run", str(desk.run), *link_args)
    )
    assert f"linked {LINKED}: cases 1 votes 1 lovvedtak 1; case 100890; adoption vedtatt" in said
    record = d10(desk, owner, covers(linked, hit))
    chosen = policy(desk, record)
    for publication_id in (LINKED, HIT):
        assert "blockers" in decide(desk, publication_id, chosen)
    _ok(publish(desk, LINKED, record))
    text = published(desk, LINKED)
    assert '"state": "vedtatt"' in text and "parliamentary_case: 100890" in text
    assert OFFICIAL_PDF in text
    assert f'd10_record_sha256: "{hashlib.sha256(record.read_bytes()).hexdigest()}"' in text
    refused = publish(desk, HIT, record)
    assert refused.exit_code == 1 and "privacy" in refused.output
    clear(desk, owner, HIT)
    _ok(publish(desk, HIT, record))
    assert "privacy_clearance_sha256" in published(desk, HIT)


def clear(desk: Desk, owner: Key, publication_id: str) -> None:
    """Prepare the clearance through the command, sign it, verify it, stage it."""
    staged = desk.staged(publication_id)
    args = ["--document", str(staged), "--reason", "Union dues in tax law: no person named."]
    said = _ok(
        desk.policy_desk("privacy-clearance-prepare", *args, "--signed-at", "2026-12-19T11:00:00Z")
    )
    digest = said_digest(said, "privacy_clearance")
    record = desk.workspace / "privacy_clearances" / f"{digest}.json"
    signature = sign(owner, record.read_bytes())
    private(record.with_name(f"{record.name}.sig"), signature)
    verified = _ok(desk.policy_desk("privacy-clearance-verify", "--record", digest, "--at", CHECK))
    assert f"privacy_clearance {digest}: verified" in verified
    private(staged / PRIVACY_CLEARANCE, record.read_bytes())
    private(staged / f"{PRIVACY_CLEARANCE}.sig", signature)


# --- each step's own checks ---------------------------------------------------------------


def test_stage_writes_the_body_and_its_manifest_privately(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    said = stage(desk, LINKED)
    staged = desk.staged(LINKED)
    (page,) = (staged / "pages").iterdir()
    assert page.read_bytes() == (FIXTURES / f"doc-{LINKED}.xml").read_bytes()
    assert page.name == f"{hashlib.sha256(page.read_bytes()).hexdigest()}.xml"
    assert (staged / "manifest.json").stat().st_mode & 0o077 == 0
    assert f"staged stortinget-{LINKED} version " in said
    assert re.search(r"^fc5 [0-9a-f]{64}$", said, re.MULTILINE)
    assert "official_text/committee_authorship" in _COVERS.findall(said)[0]


def test_the_d10_covers_line_names_only_what_the_policy_can_clear(tmp_path: Path) -> None:
    said = stage(Desk(tmp_path / "desk"), LINKED)
    (found,) = re.findall(r"^classes (\S+)$", said, re.MULTILINE)
    (cover,) = _COVERS.findall(said)
    assert "unknown/insufficient" in found.split(",")
    assert set(cover.split(",")) <= {"official_text/committee_authorship", "statute_text/structure"}
    assert set(cover.split(",")) <= set(found.split(","))


def test_staging_the_same_body_twice_is_unchanged(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    first = stage(desk, LINKED)
    assert stage(desk, LINKED) == first


def test_stage_refuses_a_body_the_run_did_not_store(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    stray = private(
        tmp_path / "stray" / "x.xml", (FIXTURES / "doc-inns-202425-106l.xml").read_bytes()
    )
    args = ["--body", str(stray), "--run", str(desk.run), "--out", str(tmp_path / "out")]
    result = desk.ops("forarbeider-innst-stage", *args)
    assert result.exit_code == 1 and RefusalReason.INPUT_UNREADABLE.value in result.output
    assert not (tmp_path / "out").exists()


def test_stage_refuses_a_body_that_is_not_an_innst(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    body = desk.body("doc-vedtak-202425-034.xml")
    args = ["--body", str(body), "--run", str(desk.run), "--out", str(tmp_path / "out")]
    result = desk.ops("forarbeider-innst-stage", *args)
    assert result.exit_code == 1 and "unsupported_document_type" in result.output


def test_stage_refuses_a_pdf_link_of_another_document(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    other = OFFICIAL_PDF.replace(LINKED, "inns-202425-106l")
    body = desk.body(f"doc-{LINKED}.xml")
    args = ["--body", str(body), "--run", str(desk.run), "--out", str(tmp_path / "out")]
    result = desk.ops("forarbeider-innst-stage", *args, "--pdf-url", other)
    assert result.exit_code == 1 and "invalid_source_url" in result.output


def test_stage_refuses_a_target_inside_a_repository(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    body = desk.body(f"doc-{LINKED}.xml")
    args = ["--body", str(body), "--run", str(desk.run)]
    result = desk.ops("forarbeider-innst-stage", *args, "--out", str(desk.lovverk / "staged"))
    assert result.exit_code == 1 and "unsafe_output_path" in result.output


def test_link_refuses_a_body_that_is_not_a_linking_export(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    stage(desk, LINKED)
    staged = str(desk.staged(LINKED))
    body = str(desk.body(f"doc-{HIT}.xml"))
    result = desk.ops(
        "forarbeider-innst-link", "--staged", staged, "--run", str(desk.run), "--body", body
    )
    assert result.exit_code == 1 and "unsupported_document_type" in result.output
    assert not (desk.staged(LINKED) / "linking").exists()


def test_the_innst_policy_has_the_d10_rules_and_names_the_record(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    record = private(tmp_path / "d10" / "record.json", b"{}")
    written = parse_policy_v2(policy(desk, record).read_bytes())
    assert written.source_provider == "data.stortinget.no"
    assert written.document_types == ("innst-l",)
    assert written.legal_assessment_sha256 == hashlib.sha256(b"{}").hexdigest()
    rules = {rule.rights_class: rule for rule in written.rights_rules}
    assert rules[RightsClass.OFFICIAL_TEXT].accepted_evidence == (Evidence.COMMITTEE_AUTHORSHIP,)
    assert rules[RightsClass.OFFICIAL_TEXT].legal_basis == "aandsverkloven_14_1"
    assert rules[RightsClass.STATUTE_TEXT].accepted_evidence == (Evidence.STRUCTURE,)
    assert written.rights_rules == INNST_RULES


def test_the_policy_request_refuses_an_extra_field(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    fields = {
        "policy_id": "p-1",
        "policy_version": 1,
        "drafted_by": "o",
        "drafted_on": "2026-12-19",
    }
    request = private(
        tmp_path / "r.json", json.dumps({**fields, "basis": ["x"], "signed": True}).encode()
    )
    record = private(tmp_path / "d10.json", b"{}")
    out = tmp_path / "policy.json"
    args = ["--request", str(request), "--d10-record", str(record), "--out", str(out)]
    result = desk.ops("forarbeider-innst-policy", *args)
    assert result.exit_code == 1 and "schema_invalid" in result.output
    assert not out.exists()


def test_decide_writes_the_decision_forarbeider_publish_reproduces(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    stage(desk, LINKED, "--pdf-url", OFFICIAL_PDF)
    chosen = policy(desk, private(tmp_path / "d10" / "record.json", b"{}"))
    said = decide(desk, LINKED, chosen)
    staged = desk.staged(LINKED)
    decision = parse_decision_v2((staged / "decision.json").read_bytes())
    assert (staged / "policy.json").read_bytes() == chosen.read_bytes()
    assert decision.document_id == f"stortinget-{LINKED}"
    assert f"decided stortinget-{LINKED} version {decision.version_id}" in said


def test_decide_refuses_a_manifest_the_pages_do_not_rebuild(tmp_path: Path) -> None:
    desk = Desk(tmp_path / "desk")
    stage(desk, LINKED, "--pdf-url", OFFICIAL_PDF)
    chosen = policy(desk, private(tmp_path / "d10" / "record.json", b"{}"))
    (desk.staged(LINKED) / "pages").chmod(0o700)
    (page,) = (desk.staged(LINKED) / "pages").iterdir()
    page.unlink()
    private(page.with_name("other.xml"), (FIXTURES / f"doc-{HIT}.xml").read_bytes())
    staged = str(desk.staged(LINKED))
    result = desk.ops("forarbeider-decide", "--staged", staged, "--policy", str(chosen))
    assert result.exit_code == 1
    assert not (desk.staged(LINKED) / "decision.json").exists()
