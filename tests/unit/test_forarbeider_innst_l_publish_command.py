"""An Innst. L through ``lovspor ops forarbeider-publish``, on a signed family D10 (#1373).

The command reads a staged directory (the API body under ``pages/``, the linking
bodies under ``linking/``), verifies a D10 record of family scope ``innst-l`` on
``data.stortinget.no`` with the A3 verifier, and writes one file into a
temporary lovverk checkout. Throwaway keys and a synthetic trust root only, as
``test_forarbeider_simple_d10`` uses them; the D10 record is made up and
signed by no real key. The MCP reader is asked whether it serves the file.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor import mcp_forarbeider
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.legal_assessment import assessment_digest
from lovspor.forarbeider.legal_assessment_models import LegalAssessment
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.simple_publish_commands import (
    LINKING,
    document_path,
    publish_impl,
    read_staged,
)
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.status_labels import INNST_NOT_FOLLOWED
from tests.unit.forarbeider_authorization_support import (
    SIGNED_AT,
    VALID_FROM,
    VALID_UNTIL,
    Key,
    new_key,
    signed,
)
from tests.unit.test_forarbeider_innst_l_fc6 import OFFICIAL_PDF, given
from tests.unit.test_forarbeider_innst_l_publish import (
    DOCUMENT,
    ID,
    innst_policy,
    innst_staged,
    published,
    rejected,
)
from tests.unit.test_forarbeider_innst_l_publish import (
    LINKING as LINKED,
)
from tests.unit.test_forarbeider_simple_d10 import (
    lovverk,
    offer,
    pinned,
    refused_with,
    root_of,
    write_staged,
)

SOURCE = given(ID, OFFICIAL_PDF)
FOLDERS = {"cases": 0, "votes": 1, "lovvedtak": 2}


@pytest.fixture(scope="module")
def owner(tmp_path_factory: pytest.TempPathFactory) -> Key:
    return new_key(tmp_path_factory.mktemp("throwaway-keys"), "owner")


@pytest.fixture
def root(owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TrustRoot:
    return pinned(monkeypatch, root_of(tmp_path / "root", owner))


def family_assessment(**scope_changes: object) -> LegalAssessment:
    """A family D10 for every Innst. L on the Storting source, covering what FC5 reads."""
    pairs = sorted(
        {(e.rights.value, e.evidence.value) for e in assess_innstilling_v2(SOURCE).entries}
    )
    scope = {
        "kind": "family",
        "source_provider": "data.stortinget.no",
        "document_types": ["innst-l"],
        "covers": [{"rights_class": r, "evidence": e} for r, e in pairs],
    }
    return LegalAssessment.model_validate(
        {
            "assessment_id": "synthetic-innst-family",
            "assessment_text_sha256": "e" * 64,
            "decided_on": date(2026, 12, 18),
            "scope": {**scope, **scope_changes},
            "answers": [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS],
            "signed_at": SIGNED_AT,
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
        }
    )


def staged_dir(directory: Path, record: SignedRecord, linking: bool = True) -> Path:
    policy = innst_policy(legal_assessment_sha256=assessment_digest(record.record))
    given_staged = innst_staged(SOURCE, None, policy)
    write_staged(directory, given_staged)
    if linking:
        _write_linking(directory / LINKING)
    return directory


def _write_linking(directory: Path) -> None:
    for folder, index in FOLDERS.items():
        (directory / folder).mkdir(parents=True)
        for number, raw in enumerate(LINKED[index]):
            target = directory / folder / f"{number}.xml"
            target.write_bytes(raw)
            target.chmod(0o600)


def publish(tmp_path: Path, record: SignedRecord, root: TrustRoot, linking: bool = True) -> str:
    corpus = lovverk(tmp_path / "lovverk")
    publish_impl(staged_dir(tmp_path / "staged", record, linking), corpus, offer(record, root))
    return (corpus / document_path(DOCUMENT)).read_text(encoding="utf-8")


def test_a_signed_family_d10_publishes_the_innst_with_its_link(
    owner: Key, root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(family_assessment(), owner)
    text = publish(tmp_path, record, root)
    assert f'd10_record_sha256: "{assessment_digest(record.record)}"' in text
    assert '"state": "vedtatt"' in text
    assert "parliamentary_case: 100890" in text


def test_without_staged_linking_the_command_publishes_undetermined(
    owner: Key, root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(family_assessment(), owner)
    text = publish(tmp_path, record, root, linking=False)
    assert '"state": "ikke fastslått"' in text
    assert "parliamentary_case: null" in text


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"source_provider": "regjeringen.no"}, RefusalReason.D10_OUT_OF_SCOPE),
        ({"document_types": ["prop-l"]}, RefusalReason.D10_OUT_OF_SCOPE),
    ],
)
def test_a_d10_for_another_source_or_family_is_refused(
    change: dict[str, object], reason: RefusalReason, owner: Key, root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(family_assessment(**change), owner)
    with refused_with(reason):
        publish(tmp_path, record, root)
    assert not (tmp_path / "lovverk" / "forarbeider").exists()


def test_read_staged_reads_the_linking_bodies_folder_by_folder(tmp_path: Path) -> None:
    record = signed(family_assessment(), new_key(tmp_path / "k", "k"))
    staged = read_staged(staged_dir(tmp_path / "staged", record))
    assert staged.linking == LINKED
    assert read_staged(staged_dir(tmp_path / "bare", record, linking=False)).linking is None


def test_a_linking_path_that_is_not_a_folder_is_refused(tmp_path: Path) -> None:
    record = signed(family_assessment(), new_key(tmp_path / "k", "k"))
    directory = staged_dir(tmp_path / "staged", record, linking=False)
    (directory / LINKING).write_bytes(b"")
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        read_staged(directory)


# --- the MCP reader (the serving side is PR 7b) ----------------------------------------


def test_the_mcp_reader_serves_the_file_and_reads_no_label_when_adopted(
    owner: Key, root: TrustRoot, tmp_path: Path
) -> None:
    text = publish(tmp_path, signed(family_assessment(), owner), root)
    served = mcp_forarbeider._parse(DOCUMENT, text.encode())
    assert served.label is None
    assert mcp_forarbeider.count_served([(f"{DOCUMENT}.md", text.encode())]).served == 1


def test_the_mcp_reader_finds_the_not_followed_label_after_the_notice() -> None:
    served = mcp_forarbeider._parse(DOCUMENT, published(rejected()).encode())
    assert served.label == INNST_NOT_FOLLOWED
