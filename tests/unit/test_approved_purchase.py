"""The owner approves one purchase of vectors that the cost guard refused (#923).

An approval is a number of input tokens, given to the workflow that published the law.
It is the budget of that one run: the documents that wait come first, and a purchase of
theirs that has grown past the number is refused before anything is sent; tonight's get what
is left. The number comes from an estimate that measures the published corpus and buys nothing.
"""

import hashlib
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
import pytest
import yaml  # type: ignore[import-untyped]
from typer.testing import CliRunner

import lovspor.sync.orchestrator as orchestrator_module
from lovspor.cli import app
from lovspor.embeddings.cache import CACHE_DIR_VARIABLE
from lovspor.embeddings.meter import BUDGET_VARIABLE, PROGRESS_VARIABLE, with_meter
from lovspor.embeddings.model import count_input_tokens
from lovspor.embeddings.provider import LEGACY_SPACE_DESCRIPTOR, EmbeddingConfig
from lovspor.errors import EmbeddingBudgetError, MassReembedError
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest
from lovspor.sync.orchestrator import SyncReport, _UpstreamDoc, run_sync
from lovspor.sync.purchase_estimate import PurchaseEstimate, describe, estimate_purchase
from lovspor.sync.reembed_guard import (
    MOST_APPROVED_TOKENS,
    OWNER_APPROVES,
    ReembedScope,
    approve_tokens,
    enforce_reembed_guard,
    number_to_approve,
)
from lovspor.sync.vector_supply import WaitingVectors
from tests.unit.test_cli import _drift_env
from tests.unit.test_delta_embed import _SECTION_ONE, _SECTION_TWO, _TextEmbedder
from tests.unit.test_sync_change_reembed_guard import _state
from tests.unit.test_sync_failure_alert import _WORKFLOW, _step
from tests.unit.test_sync_make_up import _LOUDER, _act, _corpus, _record
from tests.unit.test_sync_orchestrator import _git
from tests.unit.test_sync_waiting_vectors_notice import _NOTICE, _report, _run_step

runner = CliRunner()

_NAMES = [f"lov-{number:03d}" for number in range(100)]
_LONG = " ".join(f"Departementet kan gi forskrift om punkt {number}." for number in range(60))


class _FakeSpace(EmbeddingConfig):
    """The configured space of the fake adapter, whose vectors have four components."""

    dimension: int = 4

    @property
    def descriptor(self) -> str:
        return LEGACY_SPACE_DESCRIPTOR


class _BreaksOff(_TextEmbedder):
    """The provider, failing on every request after the first two."""

    def __init__(self, failure: Exception) -> None:
        super().__init__()
        self.failure, self.requests = failure, 0

    def encode(self, texts: list[str]) -> np.ndarray:
        self.requests += 1
        if self.requests > 2:
            raise self.failure
        return super().encode(texts)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in (BUDGET_VARIABLE, PROGRESS_VARIABLE, CACHE_DIR_VARIABLE):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def published(tmp_path: Path) -> Settings:
    """A hundred acts with their vectors, and the ordinary limits of the guard."""
    acts = (_act(name, _SECTION_ONE, _SECTION_TWO, _LONG) for name in _NAMES)
    return _corpus(tmp_path, *acts).model_copy(update={"embedding": _FakeSpace()})


def _acts(changed: dict[int, str]) -> list[_UpstreamDoc]:
    """The hundred acts, those of ``changed`` with another second section."""
    return [
        _act(name, _SECTION_ONE, changed.get(number, _SECTION_TWO), _LONG)
        for number, name in enumerate(_NAMES)
    ]


def _new_words(first: int, last: int) -> dict[int, str]:
    """Another second section for these acts. None of them is louder than its act."""
    return {number: f"Ny ordlyd nummer {number}." for number in range(first, last + 1)}


def _renamed(act: _UpstreamDoc) -> _UpstreamDoc:
    """``act`` under another name: its record and header change, its sections do not."""
    xml = act.xml_bytes.replace(b"Lov A", b"Lov om noe annet")
    digest = hashlib.sha256(xml).hexdigest()
    return replace(act, xml_bytes=xml, xml_hash=digest, title="Lov om noe annet")


def _sync(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    docs: list[_UpstreamDoc],
    provider: _TextEmbedder | None,
) -> SyncReport:
    """One sync with the adapter chain of production around ``provider``; ``None``: no key."""
    monkeypatch.setattr(orchestrator_module, "create_embedder", lambda _config: provider)
    upstream = {doc.doc_id: doc for doc in docs}
    monkeypatch.setattr(orchestrator_module, "_collect_upstream", lambda *_args: (upstream, ()))
    return run_sync(settings)


def _run(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    docs: list[_UpstreamDoc],
    provider: _TextEmbedder | None = None,
) -> tuple[SyncReport, int]:
    """One sync with a key, and the tokens it sent."""
    provider = provider or _TextEmbedder()
    report = _sync(settings, monkeypatch, docs, provider)
    return report, sum(count_input_tokens(text) for text in provider.paid)


def _approved(settings: Settings) -> Settings:
    """``settings`` with the owner's approval of the number the estimate gives."""
    return approve_tokens(settings, estimate_purchase(settings).number)


def _waiting(settings: Settings) -> list[str]:
    return [name for name in _NAMES if _record(settings, name).embedding_hash is None]


# --- the approval -----------------------------------------------------------


def test_the_approval_is_the_limit_and_the_budget_of_the_run(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, lovverk_repo_path=tmp_path)

    approved = approve_tokens(settings, 5)

    assert approved.purchase_limit == approved.embedding_token_budget == 5
    assert approved.reembed_guard_max_fraction == 1.0
    assert approve_tokens(settings, None) is settings
    assert settings.embedding_token_budget is None
    assert settings.purchase_limit == settings.reembed_guard_max_tokens == 1_000_000


@pytest.mark.parametrize(("outside", "approved"), [("1", 5), ("5", 1)])
def test_a_budget_from_outside_and_an_approval_the_smaller_counts(
    monkeypatch: pytest.MonkeyPatch, outside: str, approved: int
) -> None:
    monkeypatch.setenv(BUDGET_VARIABLE, outside)
    metered = with_meter(_TextEmbedder(), approved)
    assert metered is not None

    with pytest.raises(EmbeddingBudgetError, match="budget 1 "):
        metered.encode(["ord ord"])


def test_the_command_passes_the_approval_and_opens_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The check of the source format (#679) and the 45 minutes stay as on any night."""
    _drift_env(monkeypatch, tmp_path)
    seen: list[tuple[int | None, object]] = []

    def _fake(settings: Settings, **options: object) -> SyncReport:
        seen.append((settings.embedding_token_budget, options["allow_mass_reembed"]))
        return _report(WaitingVectors())

    monkeypatch.setattr("lovspor.cli.run_sync", _fake)

    assert runner.invoke(app, ["sync"]).exit_code == 0
    for number in (1, MOST_APPROVED_TOKENS):
        result = runner.invoke(app, ["sync", "--approve-reembed-tokens", str(number)])
        assert result.exit_code == 0
    assert seen == [(None, False), (1, False), (MOST_APPROVED_TOKENS, False)]


@pytest.mark.parametrize(
    "number",
    [
        *("0", str(MOST_APPROVED_TOKENS + 1), "9" * 5000, "", "-5", "+10", "1_0", "1e6", "5.0"),
        *("2,534,744", "\u09ea", "\uff15", " 5", "05", "5\n"),
    ],
)
def test_a_number_that_could_be_read_in_two_ways_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, number: str
) -> None:
    """The owner approves what the name of the run shows. ``int`` reads \u09ea, which looks like
    an 8, as 4."""
    _drift_env(monkeypatch, tmp_path)
    monkeypatch.setattr("lovspor.cli.run_sync", lambda *_a, **_k: pytest.fail("the sync ran"))

    result = runner.invoke(app, ["sync", "--approve-reembed-tokens", number])

    assert result.exit_code == 2


# --- the estimate -----------------------------------------------------------


def test_the_estimate_is_what_the_approved_run_pays_and_it_touches_nothing(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    tonight = _acts(_new_words(1, 5))
    _refused, nothing = _run(published, monkeypatch, tonight)
    before = _state(published.lovverk_repo_path)

    estimate = estimate_purchase(published)

    assert (nothing, estimate.documents, len(_waiting(published))) == (0, 5, 5)
    assert _state(published.lovverk_repo_path) == before
    report, sent = _run(approve_tokens(published, estimate.number), monkeypatch, tonight)
    assert sent == estimate.tokens > 0
    assert (report.waiting_vectors, _waiting(published)) == (WaitingVectors(), [])
    assert estimate_purchase(published).documents == 0


def test_one_estimate_covers_every_night_that_was_refused(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal of a night names that night's documents only."""
    _run(published, monkeypatch, _acts(_new_words(1, 3)))
    both = _acts(_new_words(1, 6))
    second, _nothing = _run(published, monkeypatch, both)
    assert "3 changed document(s)" in str(second.waiting_vectors.reason)

    _run(_approved(published), monkeypatch, both)

    assert _waiting(published) == []


@pytest.mark.parametrize(
    ("tokens", "number"), [(0, 1), (1, 2), (20, 21), (21, 23), (2_400_000, 2_520_000)]
)
def test_the_number_to_approve_has_room_for_sections_paid_again(tokens: int, number: int) -> None:
    assert number_to_approve(tokens) == number


def test_documents_that_cost_nothing_are_made_up_with_the_number_of_the_estimate(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Five acts got another name on a night without a key. Their share is refused although
    there is nothing to pay, and an approval of 0 is none."""
    tonight = [_renamed(act) if n < 5 else act for n, act in enumerate(_acts({}))]
    _sync(published, monkeypatch, tonight, None)
    estimate = estimate_purchase(published)
    assert (estimate.documents, estimate.tokens, estimate.above is None) == (5, 0, False)

    _report, sent = _run(approve_tokens(published, estimate.number), monkeypatch, tonight)

    assert (sent, _waiting(published)) == (0, [])


def _estimate(documents: int, tokens: int, above: str | None) -> PurchaseEstimate:
    return PurchaseEstimate(
        measured_on="lovverk 4fabd2bc of 2026-12-28",
        documents=documents,
        tokens=tokens,
        tokens_in_full=2 * tokens,
        model_name="text-embedding-3-large",
        above=above,
    )


def test_the_estimate_tells_the_owner_the_price_and_the_command() -> None:
    limits = "1,000,000 tokens or 2.0% of the documents"
    assert describe(_estimate(112, 4_150_746, limits)) == [
        "112 current document(s) wait for vectors of their current text: 4,150,746 input "
        "tokens, $0.54.",
        "With nothing carried from their older vectors: 8,301,492, $1.08.",
        "Measured on lovverk 4fabd2bc of 2026-12-28.",
        "Without an approval the guard lets pass 1,000,000 tokens or 2.0% of the documents. "
        "4,358,284 tokens cover the purchase with 5 % for sections that have to be paid again. "
        "The run sends no more than that, $0.57:",
        "gh workflow run sync.yml --repo bartoszkobylinski/lovspor --ref main "
        "-f approve_reembed_tokens=4358284",
    ]


def test_the_estimate_asks_for_an_approval_only_when_one_helps() -> None:
    assert describe(_estimate(0, 0, None))[0] == "No current document waits for vectors."
    assert describe(_estimate(3, 7, None))[-1] == (
        "The guard lets that pass: the next sync the service answers makes them up."
    )
    most = MOST_APPROVED_TOKENS * 20 // 21
    assert "approve_reembed_tokens=" in describe(_estimate(3, most, "little"))[-1]
    assert describe(_estimate(3, most + 1, "little"))[-1] == (
        "That is more than one approval may hold (25,000,000 tokens)."
    )


def test_the_estimate_asks_for_a_clone_and_nothing_else(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    _drift_env(monkeypatch, published.data_dir)
    for name in ("LOVSPOR_DATA_DIR", "LOVSPOR_OUTPUT_REPO_PATH", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    corpus = str(published.lovverk_repo_path)

    result = runner.invoke(app, ["ops", "embedding-estimate", "--corpus-path", corpus])

    assert result.exit_code == 0, result.output
    assert "5 current document(s) wait for vectors" in result.output
    assert f"lovverk {_head(published)[:8]} of " in result.output
    assert "-f approve_reembed_tokens=" in result.output


def _head(settings: Settings) -> str:
    return _state(settings.lovverk_repo_path)[0].strip()


def test_a_clone_without_its_history_is_refused(published: Settings, tmp_path: Path) -> None:
    """It would count every section as new: 7.6 million tokens instead of 2.4 on the corpus of
    27 December 2026. ``lovspor fetch-corpus`` makes such a clone unless it is told otherwise."""
    shallow = tmp_path / "shallow"
    _git(
        tmp_path, "clone", "-q", "--depth", "1", f"file://{published.lovverk_repo_path}", "shallow"
    )

    result = runner.invoke(app, ["ops", "embedding-estimate", "--corpus-path", str(shallow)])

    assert result.exit_code == 1
    assert "git fetch --unshallow" in result.output
    assert "tokens" not in result.output


def test_a_folder_that_is_no_corpus_is_refused(tmp_path: Path) -> None:
    result = runner.invoke(app, ["ops", "embedding-estimate", "--corpus-path", str(tmp_path)])

    assert result.exit_code == 1
    assert "no clone of lovverk" in result.output


def test_another_space_of_vectors_makes_every_document_wait(published: Settings) -> None:
    """The estimate measures the space that is configured, and says which."""
    other = EmbeddingConfig(model_name="another-model", dimension=4)

    estimate = estimate_purchase(published.model_copy(update={"embedding": other}))

    assert (estimate.documents, estimate.tokens) == (100, estimate.tokens_in_full)
    assert "another-model, 4 numbers" in estimate.measured_on


# --- a purchase that goes wrong ---------------------------------------------


def test_an_act_that_must_be_paid_again_does_not_end_the_purchase(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-pay is known only when the new vector is back (#936). One that is above the
    number waits for the next night, which needs no approval, and holds up nobody else."""
    tonight = _acts({0: _LOUDER} | _new_words(1, 4))
    _run(published, monkeypatch, tonight)
    approved = _approved(published)

    report, sent = _run(approved, monkeypatch, tonight)

    assert sent <= approved.purchase_limit
    assert _waiting(published) == ["lov-000"]
    assert "The next run tries it again." in str(report.waiting_vectors.reason)
    _run(published, monkeypatch, tonight)
    assert _waiting(published) == []


def test_an_approval_of_what_they_cost_in_full_covers_every_act_that_is_paid_again(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the documentation advises after a new renderer version."""
    tonight = _acts({0: _LOUDER} | _new_words(1, 4))
    _run(published, monkeypatch, tonight)
    estimate = estimate_purchase(published)

    approved = approve_tokens(published, estimate.tokens_in_full)
    _report, sent = _run(approved, monkeypatch, tonight)

    assert _waiting(published) == []
    assert estimate.number < sent <= estimate.tokens_in_full


def test_a_purchase_that_has_grown_past_the_number_is_refused_again(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another night was refused between the estimate and the approval."""
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    approved, tonight = _approved(published), _acts(_new_words(1, 10))
    _run(published, monkeypatch, tonight)

    report, sent = _run(approved, monkeypatch, tonight)

    assert (sent, report.waiting_vectors.documents) == (0, 10)
    assert OWNER_APPROVES in str(report.waiting_vectors.reason)
    assert estimate_purchase(published).number > approved.purchase_limit


def test_tonights_law_does_not_keep_back_what_was_approved(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One new act of tonight needs more than the small number, as on one night in four."""
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    approved, tonight = _approved(published), _acts(_new_words(1, 5) | {6: _LONG + " Nytt."})
    assert count_input_tokens(_LONG) > approved.purchase_limit

    report, sent = _run(approved, monkeypatch, tonight)

    assert 0 < sent <= approved.purchase_limit
    assert (report.changed_count, _waiting(published)) == (1, ["lov-006"])
    _run(published, monkeypatch, tonight)
    assert _waiting(published) == []


def test_a_wave_above_the_number_and_above_any_night_is_not_begun(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Something large and new has come in since the estimate: nothing is bought."""
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    approved = _approved(published).model_copy(update={"reembed_guard_max_tokens": 1})

    report, sent = _run(approved, monkeypatch, _acts(_new_words(1, 5) | {6: _LONG + " Nytt."}))

    assert (sent, report.waiting_vectors.documents) == (0, 6)


def test_the_waiting_acts_and_tonights_share_the_number(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard judges the two apart, and the budget holds them together."""
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    approved = _approved(published)

    report, sent = _run(approved, monkeypatch, _acts(_new_words(1, 10)))

    assert 0 < sent <= approved.purchase_limit
    assert 0 < report.waiting_vectors.documents == len(_waiting(published))
    assert "EmbeddingBudgetError" in str(report.waiting_vectors.reason)


def test_what_was_bought_is_not_bought_again(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same approval, given once more by mistake."""
    tonight = _acts(_new_words(1, 5))
    _run(published, monkeypatch, tonight)
    approved = _approved(published)
    _run(approved, monkeypatch, tonight)

    assert _run(approved, monkeypatch, tonight) == (_report_of(100), 0)


def _report_of(unchanged: int) -> SyncReport:
    return SyncReport(new_count=0, changed_count=0, removed_count=0, unchanged_count=unchanged)


def test_a_service_that_fails_halfway_costs_the_rest_of_the_vectors_and_no_text(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    tonight = _acts(_new_words(1, 6))
    down = _BreaksOff(httpx.ConnectError("provider unreachable"))

    report, _sent = _run(_approved(published), monkeypatch, tonight, down)

    assert (report.changed_count, report.waiting_vectors.documents) == (1, 4)
    assert _waiting(published) == ["lov-003", "lov-004", "lov-005", "lov-006"]
    path = published.lovverk_repo_path / _record(published, "lov-006").markdown_path
    assert "Ny ordlyd nummer 6." in path.read_text(encoding="utf-8")
    assert estimate_purchase(published).documents == 4


def test_a_purchase_that_was_killed_is_not_repeated_by_the_schedule(
    published: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In October 2026 a killed night was paid for again the next night (#790)."""
    tonight = _acts(_new_words(1, 5))
    _run(published, monkeypatch, tonight)
    repo, before = published.lovverk_repo_path, _state(published.lovverk_repo_path)
    killed = _BreaksOff(OSError("no space left on device"))
    with pytest.raises(OSError, match="no space left"):
        _run(_approved(published), monkeypatch, tonight, killed)
    assert killed.paid
    _git(repo, "reset", "-q", "--hard", before[0].strip())
    _git(repo, "clean", "-qfd")

    report, sent = _run(published, monkeypatch, tonight)

    assert (sent, report.waiting_vectors.documents) == (0, 5)
    assert _state(repo) == before


# --- the workflow -----------------------------------------------------------


@pytest.mark.parametrize("approved", ["", "2400000", "5 --allow-mass-reembed", "$(id)"])
def test_the_step_hands_the_approval_over_as_one_value(tmp_path: Path, approved: str) -> None:
    calls = _run_step(tmp_path, "Run lovspor sync", {"APPROVED_TOKENS": approved})

    option = ["--approve-reembed-tokens", approved] if approved else []
    assert calls == [["run", "--no-dev", "lovspor", "sync", *option]]


def test_an_approval_counts_once_and_the_run_is_named_after_it() -> None:
    """Failed jobs can be run again without asking the owner (docs/publication-seal.md)."""
    first_attempt = "${{ github.run_attempt == 1 && inputs.approve_reembed_tokens || '' }}"

    assert _step("Run lovspor sync")["env"]["APPROVED_TOKENS"] == first_attempt
    named = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["run-name"]
    assert named == (
        "Sync legal corpus${{ inputs.approve_reembed_tokens && format(', buying vectors for up "
        "to {0} tokens', inputs.approve_reembed_tokens) || '' }}"
    )


@pytest.mark.parametrize(
    ("asked", "approved", "told"), [("5", "", True), ("5", "5", False), ("", "", False)]
)
def test_a_second_attempt_says_that_it_does_not_buy(
    tmp_path: Path, asked: str, approved: str, told: bool
) -> None:
    """Its name still holds the number, so the owner would wait for vectors."""
    (tmp_path / "calls.jsonl").touch()
    script = f"exec > said.txt\n{_step('Run lovspor sync')['run']}"
    env = {"APPROVED_TOKENS": approved, "ASKED_TOKENS": asked, "PATH": os.environ["PATH"]}

    subprocess.run(["bash", "-c", f"uv() {{ :; }}\n{script}"], cwd=tmp_path, env=env, check=True)

    said = (tmp_path / "said.txt").read_text(encoding="utf-8")
    assert said.startswith("::notice::An approval counts for the first attempt only") is told


@pytest.mark.parametrize(
    ("uv", "said"),
    [
        ("#!/bin/sh\necho '5 documents, $0.01'\n", "5 documents, $0.01"),
        ("#!/bin/sh\necho half an answer; exit 3\n", "It could not be measured in this run."),
    ],
)
def test_the_issue_says_what_the_vectors_would_cost(tmp_path: Path, uv: str, said: str) -> None:
    """An estimate that fails does not keep the issue back."""
    env = {"WAITING": "5", "REASON": "r", "RUN_URL": "u", "LOVVERK_PATH": "/corpus"}
    (tmp_path / "existing").write_text("")

    calls = _run_step(tmp_path, _NOTICE, env, uv)

    body = (tmp_path / "waiting-vectors.md").read_text(encoding="utf-8")
    assert calls[-1][:2] == ["issue", "create"]
    assert said in body
    assert "half an answer" not in body


def test_the_issue_asks_the_estimate_as_the_command_takes_it(
    published: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A slip in the step would show nowhere: the issue has a sentence for an estimate that
    fails. So what the step hands over is given to the real command."""
    _run(published, monkeypatch, _acts(_new_words(1, 5)))
    _drift_env(monkeypatch, tmp_path)
    corpus = str(published.lovverk_repo_path)
    env = {"WAITING": "5", "REASON": "r", "RUN_URL": "u", "LOVVERK_PATH": corpus}
    (tmp_path / "existing").write_text("", encoding="utf-8")

    asked = next(call for call in _run_step(tmp_path, _NOTICE, env) if call[0] == "run")

    assert asked[:3] == ["run", "--no-dev", "lovspor"]
    result = runner.invoke(app, asked[3:])
    assert result.exit_code == 0, result.output
    assert "-f approve_reembed_tokens=" in result.output


def test_an_estimate_that_hangs_does_not_hold_up_the_seal() -> None:
    """The seal is made when this job has ended, and a job that is cancelled gets none."""
    asked = [line for line in _step(_NOTICE)["run"].splitlines() if "embedding-estimate --" in line]

    assert len(asked) == 1
    assert "$(timeout 5m uv run " in asked[0]


@pytest.mark.parametrize(
    ("tonight", "tokens", "refused"),
    [(False, 5, False), (False, 6, True), (True, 10, False), (True, 11, True)],
)
def test_approval_and_ordinary_guard_limits_are_inclusive(
    tmp_path: Path, tonight: bool, tokens: int, refused: bool
) -> None:
    settings = approve_tokens(
        Settings(data_dir=tmp_path, lovverk_repo_path=tmp_path, reembed_guard_max_tokens=10), 5
    )
    prior = Manifest(generated_at=datetime.now(UTC), documents={})
    scope = ReembedScope(
        documents=1,
        tokens=tokens,
        noun="documents",
        title="purchase",
        remedy="wait",
        tonight=tonight,
    )

    if refused:
        with pytest.raises(MassReembedError, match="token workload"):
            enforce_reembed_guard(scope, prior, settings, allow=False)
    else:
        enforce_reembed_guard(scope, prior, settings, allow=False)
