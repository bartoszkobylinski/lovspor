"""#1311: the simple publication path, from a staged document to one file in lovverk.

Synthetic pages only (the invented Prop. 901 L). Every D10 binding here is
made up by the test: no key, signature or real assessment is involved. The
command writes files and prints git commands; it never runs git.
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from lovspor import __version__
from lovspor.cli import app
from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_evaluation import decision_text, evaluate_policy_v2
from lovspor.forarbeider.publication_policy import PublicationPolicyV2, policy_text
from lovspor.forarbeider.publication_render import render_published, render_version
from lovspor.forarbeider.simple_publish import (
    PUBLICATION_PATH,
    D10Binding,
    D10Request,
    D10Verifier,
    StagedDocument,
    check_publishable,
    no_d10_verifier,
    render,
)
from lovspor.forarbeider.simple_publish_commands import (
    SEALED_MAIN,
    document_path,
    publish_impl,
    read_staged,
)
from lovspor.forarbeider.version_manifest import Evidence, build_version_manifest, manifest_text
from lovspor.forarbeider.version_release_models import PolicyReference
from tests.unit.forarbeider_version_support import evidence, landing, pages, with_body
from tests.unit.test_forarbeider_policy_evaluation import renamed
from tests.unit.test_forarbeider_policy_v2 import ASSESSMENT, policy_v2

RECORD = "b" * 64
DOCUMENT = "regjeringen-9000001"


def clean_evidence(given: list[SourcePage] | None = None) -> Evidence:
    """A version FC7 v2 allows whole: every chapter titled as a statute proposal."""
    chosen = [renamed(page) for page in (given or pages())]
    return evidence(chosen, landing_page=renamed(landing()))


def staged(source: Evidence, policy: PublicationPolicyV2 | None = None) -> StagedDocument:
    chosen = policy or policy_v2()
    decision = evaluate_policy_v2(source, chosen)
    raws = [page.payload for page in (*source.pages, *source.captures)]
    raws += [] if source.landing is None else [source.landing.payload]
    return StagedDocument(
        manifest_text(build_version_manifest(source)).encode(),
        policy_text(chosen).encode(),
        decision_text(decision).encode(),
        {hashlib.sha256(raw).hexdigest(): raw for raw in raws},
    )


def binding(source: Evidence, **changes: Any) -> D10Binding:
    version = build_version_manifest(source).version_id
    fields = {
        "record_sha256": RECORD,
        "assessment_sha256": ASSESSMENT,
        "documents": ((DOCUMENT, version),),
    }
    return D10Binding(**{**fields, **changes})


def fake(answer: D10Binding) -> D10Verifier:
    """A stand-in for the A3 verifier: it answers ``answer`` whatever it is asked."""
    return lambda _: answer


def refused_with(reason: RefusalReason) -> Any:
    return pytest.raises(ForarbeiderRefusedError, match=reason.value)


# --- the gate ---------------------------------------------------------------------


def test_a_complete_allowed_bound_version_is_publishable() -> None:
    source = clean_evidence()
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    assert checked.decision.document_id == DOCUMENT
    assert checked.manifest.version_id == binding(source).documents[0][1]


def test_an_incomplete_source_is_refused() -> None:
    source = clean_evidence(pages(1, 2, 3))
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "source_state:source_incomplete"


def test_a_decision_bound_to_another_assessment_is_refused() -> None:
    source = clean_evidence()
    with refused_with(RefusalReason.D10_MISMATCH):
        check_publishable(staged(source), RECORD, fake(binding(source, assessment_sha256="c" * 64)))


def test_a_version_outside_the_d10_scope_is_refused() -> None:
    source = clean_evidence()
    for documents in (((DOCUMENT, "d" * 64),), (("regjeringen-1", "d" * 64),), ()):
        with refused_with(RefusalReason.D10_OUT_OF_SCOPE):
            check_publishable(staged(source), RECORD, fake(binding(source, documents=documents)))


def test_a_privacy_hit_is_refused_as_privacy() -> None:
    body = "<p>Departementet varsler oppdiktet@example.invalid.</p>"
    source = clean_evidence([*pages(1, 3, 4), with_body(2, body)])
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "privacy"


def test_a_span_fc7_does_not_allow_is_refused() -> None:
    source = evidence(pages(), landing_page=landing())
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "fc7:entries_unresolved:2"


def test_a_decision_not_reproduced_from_the_evidence_is_refused() -> None:
    source = clean_evidence()
    given = staged(source)
    other = policy_text(policy_v2(policy_id="other-policy")).encode()
    with refused_with(RefusalReason.SCHEMA_INVALID):
        check_publishable(given._replace(policy=other), RECORD, fake(binding(source)))


def test_a_missing_source_is_refused() -> None:
    source = clean_evidence()
    given = staged(source)
    kept = dict(list(given.sources.items())[1:])
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        check_publishable(given._replace(sources=kept), RECORD, fake(binding(source)))


# --- the D10 seam -----------------------------------------------------------------


def test_until_a3_lands_every_d10_record_is_refused() -> None:
    source = clean_evidence()
    with refused_with(RefusalReason.D10_UNVERIFIED):
        check_publishable(staged(source), RECORD, no_d10_verifier)


def test_a_verifier_answering_for_another_record_is_refused() -> None:
    source = clean_evidence()
    other = fake(binding(source, record_sha256="e" * 64))
    with refused_with(RefusalReason.D10_UNVERIFIED):
        check_publishable(staged(source), RECORD, other)


def test_the_verifier_is_asked_about_the_reproduced_version() -> None:
    source = clean_evidence()
    asked: list[D10Request] = []

    def verifier(request: D10Request) -> D10Binding:
        asked.append(request)
        return binding(source)

    checked = check_publishable(staged(source), RECORD, verifier)
    (request,) = asked
    assert request.record_sha256 == RECORD
    assert (request.manifest, request.decision) == (checked.manifest, checked.decision)


# --- the bytes --------------------------------------------------------------------


def test_front_matter_carries_what_a_later_attestation_rechecks() -> None:
    source = clean_evidence()
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    text = render(checked).decode()
    front = text.split("---")[1]
    assert f'd10_record_sha256: "{RECORD}"' in front
    assert f'd10_assessment_sha256: "{ASSESSMENT}"' in front
    assert f'engine_version: "{__version__}"' in front
    assert f'publication_path: "{PUBLICATION_PATH}"' in front
    assert 'basis: "åndsverkloven § 14"' in front
    assert "source_license: null" in front
    sources = sorted(hashlib.sha256(page.payload).hexdigest() for page in source.pages)
    assert all(digest in front for digest in sources)
    assert "Forslag til lov om d" not in text


def test_rendering_is_deterministic() -> None:
    source = clean_evidence()
    first = render(check_publishable(staged(source), RECORD, fake(binding(source))))
    assert render(check_publishable(staged(source), RECORD, fake(binding(source)))) == first


# --- the command ------------------------------------------------------------------


def write_staged(directory: Path, given: StagedDocument) -> Path:
    (directory / "pages").mkdir(parents=True)
    named = (("manifest.json", given.manifest), ("policy.json", given.policy))
    for name, raw in (*named, ("decision.json", given.decision)):
        _private(directory / name, raw)
    for digest, raw in given.sources.items():
        _private(directory / "pages" / f"{digest}.html", raw)
    return directory


def _private(path: Path, raw: bytes) -> None:
    path.write_bytes(raw)
    path.chmod(0o600)


def lovverk(directory: Path) -> Path:
    (directory / ".git").mkdir(parents=True)
    (directory / "lover").mkdir()
    return directory


def test_the_command_writes_one_file_and_prints_the_operator_commands(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    corpus = lovverk(tmp_path / "lovverk")
    report = publish_impl(given, RECORD, corpus, fake(binding(source)))
    target = corpus / document_path(DOCUMENT)
    assert target.read_bytes() == render(
        check_publishable(read_staged(given), RECORD, fake(binding(source)))
    )
    assert oct(target.stat().st_mode & 0o777) == "0o644"
    assert sorted(p.relative_to(corpus).as_posix() for p in corpus.rglob("*.md")) == [
        f"forarbeider/documents/{DOCUMENT}.md"
    ]
    lines = report.splitlines()
    assert lines[0] == f"wrote forarbeider/documents/{DOCUMENT}.md"
    assert lines[2] == f"git -C {corpus} add -- forarbeider/documents/{DOCUMENT}.md"
    version = binding(source).documents[0][1]
    assert lines[3] == f"git -C {corpus} commit -m 'forarbeider: publish {DOCUMENT} {version[:12]}'"
    assert lines[-1] == SEALED_MAIN


def test_the_same_input_twice_writes_identical_bytes_once(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    corpus = lovverk(tmp_path / "lovverk")
    other = lovverk(tmp_path / "other")
    publish_impl(given, RECORD, corpus, fake(binding(source)))
    publish_impl(given, RECORD, other, fake(binding(source)))
    again = publish_impl(given, RECORD, corpus, fake(binding(source)))
    assert again.splitlines()[0].startswith("unchanged ")
    path = document_path(DOCUMENT)
    assert (corpus / path).read_bytes() == (other / path).read_bytes()


def test_a_refusal_writes_nothing(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    corpus = lovverk(tmp_path / "lovverk")
    with refused_with(RefusalReason.D10_OUT_OF_SCOPE):
        publish_impl(given, RECORD, corpus, fake(binding(source, documents=())))
    assert not (corpus / "forarbeider").exists()


def test_a_directory_that_is_not_a_lovverk_checkout_is_refused(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    plain = tmp_path / "plain"
    plain.mkdir()
    linked = lovverk(tmp_path / "linked")
    (tmp_path / "elsewhere").mkdir()
    (linked / "forarbeider").symlink_to(tmp_path / "elsewhere")
    for corpus in (plain, linked):
        with refused_with(RefusalReason.CHECKOUT_UNSAFE):
            publish_impl(given, RECORD, corpus, fake(binding(source)))
    assert list((tmp_path / "elsewhere").iterdir()) == []


def test_a_shared_staged_file_is_refused(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    (given / "decision.json").chmod(0o644)
    with pytest.raises(ForarbeiderRefusedError):
        read_staged(given)


def test_the_cli_refuses_every_record_until_the_verifier_lands(tmp_path: Path) -> None:
    source = clean_evidence()
    given = write_staged(tmp_path / "staged", staged(source))
    corpus = lovverk(tmp_path / "lovverk")
    arguments = ["ops", "forarbeider-publish", "--staged", str(given)]
    arguments += ["--d10-record-sha256", RECORD, "--lovverk", str(corpus)]
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1
    assert "refused: d10_unverified" in result.output
    assert not (corpus / "forarbeider").exists()


def test_provenance_never_replaces_a_fixed_front_matter_field() -> None:
    checked = check_publishable(staged(clean_evidence()), RECORD, fake(binding(clean_evidence())))
    policy = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)
    forged = {"basis": "forged", "source_license": "forged", "extra": 1}
    text = render_published(checked.extraction, "a" * 64, policy, forged).decode()
    assert "forged" not in text
    assert "extra: 1" in text
    plain = render_version(checked.extraction, "a" * 64, policy)
    assert text.replace("extra: 1\n", "").encode() == plain
