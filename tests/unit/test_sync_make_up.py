"""What a refused purchase costs later: the changed fragments, once.

A text published without vectors keeps its older sidecar. The rows in it still
hold for every section whose words did not change, but making the vectors up
used to pay for the whole act: 8.8 million tokens for a wave of 285 documents
whose changes held 129 thousand. The older text stands in the corpus history,
beside the sidecar it was embedded in.
"""

import subprocess
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np
import pytest

from lovspor.embeddings.inputs import build_embedding_inputs
from lovspor.embeddings.model import count_input_tokens
from lovspor.errors import EmbeddingResponseError, EmbeddingUnavailableError
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, ManifestRecord, read_manifest, write_manifest
from lovspor.sync import vector_supply
from lovspor.sync.document_io import embeddings_path
from lovspor.sync.earlier_text import earlier_text
from lovspor.sync.orchestrator import (
    SyncReport,
    _UpstreamDoc,
    _with_retrieved_at,
    _write_one,
    run_sync,
)
from tests.unit.test_delta_embed import (
    _SECTION_ONE,
    _SECTION_TWO,
    _SECTION_TWO_NEW,
    _law,
    _TextEmbedder,
)
from tests.unit.test_sync_change_guard_before_backfill import _live_migrations
from tests.unit.test_sync_change_reembed_guard import _OBSERVED, _state
from tests.unit.test_sync_orchestrator import _git, _settings

_SECTION_THREE = "Kongen kan gi nærmere regler."
_LOUDER = "Kongen kan i forskrift gi utfyllende regler 2."
"""Its vector goes beyond the scale of an act that opens with ``_SECTION_ONE``."""


class _DownEmbedder(_TextEmbedder):
    """The provider on a night it cannot be reached."""

    def encode(self, texts: list[str]) -> np.ndarray:
        raise httpx.ConnectError("provider unreachable")


def _answered(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.example/v1/embeddings")
    return httpx.HTTPStatusError(
        "refused", request=request, response=httpx.Response(status, request=request)
    )


class _PickyEmbedder(_TextEmbedder):
    """The provider, failing on every request that holds ``words``."""

    def __init__(self, words: str, failure: Exception | None = None) -> None:
        super().__init__()
        self.words, self.failure, self.requests = words, failure or _answered(400), 0

    def encode(self, texts: list[str]) -> np.ndarray:
        self.requests += 1
        if any(self.words in text for text in texts):
            raise self.failure
        return super().encode(texts)


class _FailingEmbedder(_TextEmbedder):
    """The provider, failing in another way for each act of ``failures``."""

    def __init__(self, failures: dict[str, Exception]) -> None:
        super().__init__()
        self.failures = failures

    def encode(self, texts: list[str]) -> np.ndarray:
        for name, failure in self.failures.items():
            if any(f"Ny ordlyd {name}" in text for text in texts):
                raise failure
        return super().encode(texts)


class _SlowEmbedder(_TextEmbedder):
    """The provider on a night every request takes twenty minutes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__()
        self.minutes = 0
        monkeypatch.setattr(vector_supply, "monotonic", lambda: self.minutes * 60)

    def encode(self, texts: list[str]) -> np.ndarray:
        self.minutes += 20
        return super().encode(texts)


def _act(name: str, *bodies: str, slug: str | None = None) -> _UpstreamDoc:
    return replace(_law(bodies, slug or name), doc_id=name)


def _corpus(tmp_path: Path, *acts: _UpstreamDoc) -> Settings:
    """A committed corpus of ``acts``, embedded by the text-dependent adapter."""
    settings = _settings(tmp_path)
    repo = settings.lovverk_repo_path
    records = {
        act.doc_id: _write_one(
            settings, _with_retrieved_at(act, _OBSERVED), _OBSERVED, _TextEmbedder()
        )[0]
        for act in acts
    }
    write_manifest(Manifest(generated_at=_OBSERVED, documents=records), repo / "manifest.json")
    history = repo / "lover" / "history"
    history.mkdir(parents=True, exist_ok=True)
    (history / ".keep").write_text("", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "publish")
    return settings


def _night(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    embedder: _TextEmbedder,
    *acts: _UpstreamDoc,
    allow: bool = False,
) -> SyncReport:
    _live_migrations(monkeypatch, list(acts), embedder)  # type: ignore[arg-type]
    return run_sync(settings, allow_mass_reembed=allow)


def _refusing(settings: Settings) -> Settings:
    return settings.model_copy(update={"reembed_guard_max_tokens": 1})


def _record(settings: Settings, name: str) -> ManifestRecord:
    return read_manifest(settings.lovverk_repo_path / "manifest.json").documents[name]


def _sidecar(settings: Settings, slug: str) -> bytes:
    return embeddings_path(settings.lovverk_repo_path, "gjeldende-lover", slug).read_bytes()


def _text_of(settings: Settings, name: str, section: int) -> str:
    """The embedding input of one section, as the published act gives it."""
    path = settings.lovverk_repo_path / _record(settings, name).markdown_path
    return build_embedding_inputs(path.read_text(encoding="utf-8"))[section - 1].text


# --- the make-up pays for the changed fragments ------------------------------


@pytest.mark.parametrize("why", ["guard", "service"])
def test_the_make_up_pays_only_for_the_changed_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    before = _act("lov-a", _SECTION_ONE, _SECTION_TWO, slug="lov-å")
    after = _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW, slug="lov-å")
    held, straight = _corpus(tmp_path / "held", before), _corpus(tmp_path / "straight", before)
    if why == "guard":
        _night(_refusing(held), monkeypatch, _TextEmbedder(), after)
    else:
        _night(held, monkeypatch, _DownEmbedder(), after)
    assert _record(held, "lov-a").embedding_hash is None
    embedder = _TextEmbedder()

    report = _night(held, monkeypatch, embedder, after)

    assert embedder.paid == [_text_of(held, "lov-a", 2)]
    assert report.waiting_vectors.documents == 0
    _night(straight, monkeypatch, _TextEmbedder(), after)
    assert _sidecar(held, "lov-å") == _sidecar(straight, "lov-å")
    stamps = {name for name in ManifestRecord.model_fields if "embedding" in name}
    made, expected = _record(held, "lov-a"), _record(straight, "lov-a")
    assert made.model_dump(include=stamps) == expected.model_dump(include=stamps)
    assert _state(held.lovverk_repo_path)[1] == ""


def test_the_guard_sizes_the_make_up_by_what_it_pays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO))
    after = _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW)
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), after)
    delta = count_input_tokens(_text_of(settings, "lov-a", 2))
    tight = settings.model_copy(update={"reembed_guard_max_tokens": delta - 1})

    refused = _night(tight, monkeypatch, _TextEmbedder(), after)
    enough = tight.model_copy(update={"reembed_guard_max_tokens": delta})
    made = _night(enough, monkeypatch, _TextEmbedder(), after)

    assert f"token workload {delta:,} > {delta - 1:,}" in str(refused.waiting_vectors.reason)
    assert refused.waiting_vectors.documents == 1
    assert made.waiting_vectors.documents == 0


def test_an_act_that_changes_again_while_it_waits_pays_for_what_the_sidecar_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO))
    twice = _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW, _SECTION_THREE)
    _night(
        _refusing(settings),
        monkeypatch,
        _TextEmbedder(),
        _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW),
    )
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), twice)
    embedder = _TextEmbedder()

    _night(settings, monkeypatch, embedder, twice)

    assert embedder.paid == [_text_of(settings, "lov-a", 2), _text_of(settings, "lov-a", 3)]


@pytest.mark.parametrize("room", [True, False])
def test_a_louder_section_re_pays_the_act_only_within_the_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, room: bool
) -> None:
    before = _act("lov-a", _SECTION_ONE, _SECTION_TWO)
    after = _act("lov-a", _SECTION_ONE, _LOUDER)
    held, rebuilt = _corpus(tmp_path / "held", before), _corpus(tmp_path / "rebuilt", after)
    _night(_refusing(held), monkeypatch, _TextEmbedder(), after)
    loud = count_input_tokens(_text_of(held, "lov-a", 2))
    carried = count_input_tokens(_text_of(held, "lov-a", 1))
    ceiling = loud + carried - (0 if room else 1)
    settings = held.model_copy(update={"reembed_guard_max_tokens": ceiling})
    embedder = _TextEmbedder()

    report = _night(settings, monkeypatch, embedder, after)

    assert report.waiting_vectors.documents == (0 if room else 1)
    if room:
        assert embedder.paid == [_text_of(held, "lov-a", 2), _text_of(held, "lov-a", 1)]
        assert _sidecar(held, "lov-a") == _sidecar(rebuilt, "lov-a")
    else:
        assert "lov-a" in str(report.waiting_vectors.reason)
        assert "re-paid" in str(report.waiting_vectors.reason)


# --- tonight's own acts ------------------------------------------------------


def test_a_waiting_act_that_changes_tonight_is_bought_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO))
    _night(
        _refusing(settings),
        monkeypatch,
        _TextEmbedder(),
        _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW),
    )
    embedder = _TextEmbedder()

    _night(settings, monkeypatch, embedder, _act("lov-a", _SECTION_ONE, _SECTION_THREE))

    assert embedder.paid == [_text_of(settings, "lov-a", 2)]
    assert "regler" in embedder.paid[0]


def test_a_waiting_act_that_moves_tonight_is_bought_once_at_its_new_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO))
    changed = _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW)
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), changed)
    embedder = _TextEmbedder()

    report = _night(settings, monkeypatch, embedder, replace(changed, slug="lov-b"))

    assert embedder.paid == [_text_of(settings, "lov-a", 2)]
    assert _sidecar(settings, "lov-b")
    assert report.waiting_vectors.documents == 0


def test_a_waiting_act_that_is_removed_tonight_costs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = _act("lov-b", _SECTION_ONE)
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO), other)
    changed = _act("lov-a", _SECTION_ONE, _SECTION_TWO_NEW)
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), changed, other)
    embedder = _TextEmbedder()

    report = _night(settings, monkeypatch, embedder, other)

    assert (report.removed_count, embedder.paid) == (1, [])
    assert report.waiting_vectors.documents == 0


def test_what_a_broken_off_make_up_paid_for_survives_tonights_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write loops end in a manifest of their own, which must not drop the new stamps."""
    acts = [_act(f"lov-{name}", _SECTION_ONE, _SECTION_TWO) for name in "abc"]
    settings = _corpus(tmp_path, *acts)
    changed = [_act(f"lov-{name}", _SECTION_ONE, f"Ny ordlyd {name}.") for name in "ab"]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *changed, acts[2])
    embedder = _PickyEmbedder("Ny ordlyd b", _answered(503))

    report = _night(settings, monkeypatch, embedder, *changed, _act("lov-c", _SECTION_ONE))

    records = {name: _record(settings, f"lov-{name}") for name in "abc"}
    waits = {name: r.embedding_hash != r.xml_hash for name, r in records.items()}
    assert waits == {"a": False, "b": True, "c": False}
    assert report.waiting_vectors.documents == 1
    assert _state(settings.lovverk_repo_path)[1] == ""


# --- a refusal that concerns one act -----------------------------------------


@pytest.mark.parametrize("make_up", [False, True], ids=["tonight", "waiting"])
@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        *(
            (
                _answered(status),
                f"HTTPStatusError: the embedding service answered {status} for lov-a.",
            )
            for status in (400, 413, 422)
        ),
        (EmbeddingResponseError("no rows"), "EmbeddingResponseError for lov-a: no rows"),
    ],
    ids=["400", "413", "422", "not vectors"],
)
def test_an_act_the_service_turns_down_does_not_hold_back_the_others(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_up: bool,
    failure: Exception,
    reason: str,
) -> None:
    acts = [_act(f"lov-{name}", _SECTION_ONE, _SECTION_TWO) for name in "abc"]
    settings = _corpus(tmp_path, *acts)
    changed = [_act(f"lov-{name}", _SECTION_ONE, f"Ny ordlyd {name}.") for name in "abc"]
    if make_up:
        _night(_refusing(settings), monkeypatch, _TextEmbedder(), *changed)

    report = _night(settings, monkeypatch, _PickyEmbedder("Ny ordlyd a", failure), *changed)

    waiting = [n for n in "abc" if _record(settings, f"lov-{n}").embedding_hash is None]
    assert (waiting, report.waiting_vectors.documents) == (["a"], 1)
    assert report.waiting_vectors.reason == reason


def test_a_service_that_turns_down_act_after_act_is_not_asked_for_all_of_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = "abcdefghijkl"
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in names))
    changed = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in names]
    embedder = _PickyEmbedder("Ny ordlyd")

    report = _night(settings, monkeypatch, embedder, *changed)

    assert embedder.requests == 10
    assert report.waiting_vectors.documents == 12


def test_the_same_refused_acts_every_night_do_not_hold_back_tonights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ten acts the service never takes would otherwise end every run before the new law."""
    names = "abcdefghij"
    last = _act("lov-z", _SECTION_ONE, _SECTION_TWO)
    settings = _corpus(
        tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in names), last
    )
    bad = [_act(f"lov-{n}", _SECTION_ONE, f"Uleselig {n}.") for n in names]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *bad, last)
    embedder = _PickyEmbedder("Uleselig")

    report = _night(
        settings, monkeypatch, embedder, *bad, _act("lov-z", _SECTION_ONE, _SECTION_THREE)
    )

    record = _record(settings, "lov-z")
    assert record.embedding_hash == record.xml_hash
    assert (embedder.requests, report.waiting_vectors.documents) == (11, 10)


def test_a_few_acts_the_service_never_takes_do_not_end_the_make_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcd"))
    waiting = [
        *(_act(f"lov-{n}", _SECTION_ONE, f"Uleselig {n}.") for n in "abc"),
        _act("lov-d", _SECTION_ONE, _SECTION_TWO_NEW),
    ]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *waiting)

    report = _night(settings, monkeypatch, _PickyEmbedder("Uleselig"), *waiting)

    assert _record(settings, "lov-d").embedding_hash == _record(settings, "lov-d").xml_hash
    assert report.waiting_vectors.documents == 3


def test_a_waiting_act_that_times_out_every_night_does_not_cost_tonights_vectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = _act("lov-b", _SECTION_ONE, _SECTION_TWO)
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO), second)
    slow = _act("lov-a", _SECTION_ONE, "Treg ordlyd.")
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), slow, second)
    embedder = _PickyEmbedder("Treg", httpx.ReadTimeout("no answer"))

    report = _night(
        settings, monkeypatch, embedder, slow, _act("lov-b", _SECTION_ONE, _SECTION_THREE)
    )

    assert _record(settings, "lov-b").embedding_hash == _record(settings, "lov-b").xml_hash
    assert (embedder.requests, report.waiting_vectors.documents) == (2, 1)


def test_a_waiting_act_that_always_times_out_does_not_hide_those_behind_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcd"))
    waiting = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in "abcd"]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *waiting)

    report = _night(
        settings, monkeypatch, _PickyEmbedder("ordlyd a", httpx.ReadTimeout("no answer")), *waiting
    )

    assert report.waiting_vectors.documents == 1
    assert report.waiting_vectors.reason == (
        "ReadTimeout: the embedding service could not be reached for lov-a."
    )


def test_acts_that_are_turned_down_do_not_count_as_requests_that_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcd"))
    waiting = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in "abcd"]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *waiting)
    failures = {"a": _answered(400), "b": _answered(400), "c": httpx.ReadTimeout("no answer")}

    report = _night(settings, monkeypatch, _FailingEmbedder(failures), *waiting)

    assert report.waiting_vectors.documents == 3
    assert _record(settings, "lov-d").embedding_hash == _record(settings, "lov-d").xml_hash


@pytest.mark.parametrize(
    ("failure", "asked"),
    [
        (httpx.ConnectError("provider unreachable"), 3),
        (httpx.ReadTimeout("no answer"), 3),
        (_answered(503), 3),
        (_answered(401), 1),
        (_answered(429), 1),
        (EmbeddingUnavailableError("no vocabulary"), 1),
    ],
    ids=["no connection", "no answer", "503", "wrong key", "account empty", "no tokenizer"],
)
def test_a_service_that_is_down_is_not_asked_for_every_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, asked: int
) -> None:
    """As often for the waiting acts as for tonight's: the first may only have been too early."""
    settings = _corpus(
        tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcdefgh")
    )
    waiting = [_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO_NEW) for n in "abcd"]
    rest = [_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "efgh"]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *waiting, *rest)
    tonight = [_act(f"lov-{n}", _SECTION_ONE, _SECTION_THREE) for n in "efgh"]
    embedder = _PickyEmbedder("", failure)

    report = _night(settings, monkeypatch, embedder, *waiting, *tonight)

    assert (embedder.requests, report.waiting_vectors.documents) == (2 * asked, 8)


# --- a service that answers, slowly ------------------------------------------


@pytest.mark.parametrize(("allow", "bought"), [(False, 3), (True, 5)])
def test_buying_ends_long_before_the_workflow_ends_the_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allow: bool, bought: int
) -> None:
    """A sync that is ended publishes nothing. An operator who allows a large purchase
    runs it where nothing ends it.
    """
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcde"))
    changed = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in "abcde"]
    embedder = _SlowEmbedder(monkeypatch)

    report = _night(settings, monkeypatch, embedder, *changed, allow=allow)

    assert report.changed_count == 5
    assert sum("Ny ordlyd" in text for text in embedder.paid) == bought
    assert report.waiting_vectors.documents == 5 - bought
    assert ("45 minutes" in str(report.waiting_vectors.reason)) is not allow


def test_the_make_up_ends_in_time_as_well(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcde"))
    waiting = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in "abcd"]
    last = _act("lov-e", _SECTION_ONE, _SECTION_TWO)
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *waiting, last)
    embedder = _SlowEmbedder(monkeypatch)

    report = _night(
        settings, monkeypatch, embedder, *waiting, _act("lov-e", _SECTION_ONE, _SECTION_THREE)
    )

    assert (len(embedder.paid), report.waiting_vectors.documents) == (3, 2)
    assert "45 minutes" in str(report.waiting_vectors.reason)


def test_what_costs_nothing_is_carried_after_the_buying_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, *(_act(f"lov-{n}", _SECTION_ONE, _SECTION_TWO) for n in "abcd"))
    changed = [_act(f"lov-{n}", _SECTION_ONE, f"Ny ordlyd {n}.") for n in "abc"]
    shorter = _act("lov-d", _SECTION_ONE)

    report = _night(settings, monkeypatch, _SlowEmbedder(monkeypatch), *changed, shorter)

    assert _record(settings, "lov-d").embedding_hash == _record(settings, "lov-d").xml_hash
    assert report.waiting_vectors.documents == 0


# --- reading the older text --------------------------------------------------


def test_the_older_text_is_the_one_beside_the_sidecars_last_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE, _SECTION_TWO, slug="lov-å"))
    repo = settings.lovverk_repo_path
    published = (repo / "lover" / "lov-å.md").read_text(encoding="utf-8")
    for body in (_SECTION_TWO_NEW, _SECTION_THREE):
        amended = _act("lov-a", _SECTION_ONE, body, slug="lov-å")
        _night(_refusing(settings), monkeypatch, _TextEmbedder(), amended)

    assert earlier_text(repo, _record(settings, "lov-a")) == published


def test_a_sidecar_no_commit_wrote_has_no_older_text(tmp_path: Path) -> None:
    settings = _corpus(tmp_path, _act("lov-a", _SECTION_ONE))
    repo = settings.lovverk_repo_path
    record = _record(settings, "lov-a")

    assert earlier_text(repo, record.model_copy(update={"slug": "never-written"})) is None
    moved = record.model_copy(update={"markdown_path": "lover/never-written.md"})
    assert earlier_text(repo, moved) is None


def test_the_history_is_walked_once_for_all_waiting_acts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One walk takes three seconds on the published corpus; one per act took a second each."""
    acts = [_act(f"lov-{name}", _SECTION_ONE, _SECTION_TWO) for name in "abcd"]
    settings = _corpus(tmp_path, *acts)
    changed = [_act(f"lov-{name}", _SECTION_ONE, _SECTION_TWO_NEW) for name in "abcd"]
    _night(_refusing(settings), monkeypatch, _TextEmbedder(), *changed)
    calls: list[list[str]] = []
    real = subprocess.run

    def counting(args: list[str], **kwargs: object) -> object:
        calls.append(list(args))
        return real(args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", counting)

    _night(settings, monkeypatch, _TextEmbedder(), *changed)

    assert sum("--name-only" in args and "log" in args for args in calls) == 1
