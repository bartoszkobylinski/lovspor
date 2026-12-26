"""A dated question is about one act, whoever held its address that day.

A file address is not an identity. When an act leaves the corpus its address goes
to the next one, and ``git log --follow`` joins a new file to any older file with
similar text. ``get_law_at`` and ``diff_law_versions`` ask for an act and get that
act or a refusal. The ``recorded_at`` tools read a name as of the day (ADR-0011
point 5) and say so when it meant another act than it does today.

Each corpus below is a real git repository of whole states: the acts current on a
day, each in its file, and the manifest listing them by id. An act that leaves
keeps its record as ``removed``, the way a sync leaves it. All text is invented.
"""

import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.errors import CorpusNotFoundError
from lovspor.mcp import CorpusReader, build_server
from lovspor.snapshot import CorpusSnapshot, StateIntegrityError
from lovspor.temporal import TEMPORAL_PARSER_VERSION
from lovspor.temporal_attestation import TemporalGateEpoch, write_gate_epoch
from lovspor.timetravel import ShallowHistoryError

OLD, NEW, THIRD = "nl-20090101-001", "nl-20250202-002", "nl-20260303-003"


@dataclass(frozen=True)
class Act:
    """One act as a corpus state holds it.

    ``states`` is the id its front matter carries: its own by default, ``None``
    for a file that carries none. ``filed=False`` lists the act without its file;
    ``unnamed`` names the record fields the manifest leaves empty. ``short`` is the
    short title in its front matter, which has none by default.
    """

    doc_id: str
    slug: str
    text: str
    states: str | None = "its own"
    filed: bool = True
    unnamed: tuple[str, ...] = ()
    short: str | None = None

    @property
    def title(self) -> str:
        return f"Lov {self.doc_id}"

    @property
    def path(self) -> str:
        return f"lover/{self.slug}.md"

    def markdown(self) -> str:
        carried = self.doc_id if self.states == "its own" else self.states
        head = "" if carried is None else f'id: "{carried}"\n'
        head += "" if self.short is None else f'short_title: "{self.short}"\n'
        return (
            f'---\n{head}title: "{self.title}"\n---\n\n# {self.title}\n\n'
            f"## Kapittel 1.\n\n### § 1. Formål\n\n{self.text}\n"
        )

    def record(self) -> dict[str, object]:
        return {
            "doc_type": "lov",
            "xml_hash": f"hash of {self.doc_id}",
            "markdown_path": self.path,
            "source_dataset": "gjeldende-lover",
            "last_seen": "2026-05-01T04:00:00Z",
            "status": "current",
            "slug": self.slug,
            "title": self.title,
            **dict.fromkeys(self.unnamed),
        }


def _wording(word: str, changed: str = "") -> str:
    """Twelve paragraphs no other word's text shares a line with; ``changed`` adds one."""
    return "\n\n".join([*(f"{word} {n} og {word} {n}." for n in range(1, 13)), changed]).strip()


def _git(repo: Path, *args: str, day: str = "2026-05-01") -> str:
    stamp = f"{day}T12:00:00+00:00"
    identity = {
        **{f"GIT_{who}_{key}": "Test" for who in ("AUTHOR", "COMMITTER") for key in ("NAME",)},
        **{f"GIT_{who}_EMAIL": "test@example.com" for who in ("AUTHOR", "COMMITTER")},
        **{f"GIT_{who}_DATE": stamp for who in ("AUTHOR", "COMMITTER")},
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env={**os.environ, **identity},
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _state(repo: Path, day: str, *acts: Act) -> str:
    """Commit one corpus state holding exactly ``acts``; the commit's id."""
    for left in (repo / "lover").glob("*.md"):
        left.unlink()
    (repo / "lover").mkdir(exist_ok=True)
    for act in acts:
        if act.filed:
            (repo / act.path).write_text(act.markdown(), encoding="utf-8")
    manifest = repo / "manifest.json"
    known = json.loads(manifest.read_text("utf-8"))["documents"] if manifest.exists() else {}
    documents = {doc_id: {**record, "status": "removed"} for doc_id, record in known.items()}
    documents |= {act.doc_id: act.record() for act in acts}
    payload = {"version": 1, "generated_at": f"{day}T04:00:00Z", "documents": documents}
    manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", f"sync {day}", day=day)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    _git(corpus, "init", "-b", "main")
    # The engine writes its own notes, and a runner has no identity to lend it.
    _git(corpus, "config", "user.name", "Test")
    _git(corpus, "config", "user.email", "test@example.com")
    return corpus


def _absent(slug: str, day: str) -> str:
    """The words every dated question gets for an act the corpus did not hold that day."""
    return (
        f"law {slug!r} did not exist in the corpus on {day}; "
        f"call get_law_history({slug!r}) to see when it first appeared"
    )


def _refusal(call: Callable[[], object], error: type[Exception] = CorpusNotFoundError) -> str:
    with pytest.raises(error) as excinfo:
        call()
    assert type(excinfo.value) is error
    return str(excinfo.value)


# ---------- get_law_at: the act asked for, or a refusal ----------


@pytest.fixture
def address_of_three(repo: Path) -> CorpusReader:
    """One address: held by an act, then empty, then held by the act of today."""
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", Act(THIRD, "annenloven", _wording("annen")))
    _state(
        repo,
        "2026-05-20",
        Act(THIRD, "annenloven", _wording("annen")),
        Act(NEW, "prøveloven", _wording("ny")),
    )
    return CorpusReader(repo)


def test_the_act_of_today_is_served_from_the_day_it_arrived(address_of_three: CorpusReader) -> None:
    assert "ny 1 og ny 1." in address_of_three.get_law_at("prøveloven", "2026-05-20")


@pytest.mark.parametrize("day", ["2026-05-10", "2026-05-19"])
def test_an_empty_address_is_absence_and_no_git_error(
    address_of_three: CorpusReader, day: str
) -> None:
    """The newest commit on the address deletes the file, so there is no text to
    read there: the caller got git's own exit status."""
    message = _refusal(lambda: address_of_three.get_law_at("prøveloven", day))

    assert message == _absent("prøveloven", day)


def test_an_act_that_left_and_came_back_was_absent_in_between(repo: Path) -> None:
    """Its record stays in the manifest as ``removed``: no damage, it was not there."""
    act = Act(NEW, "prøveloven", _wording("ny"))
    _state(repo, "2026-05-01", act)
    _state(repo, "2026-05-10", Act(THIRD, "annenloven", _wording("annen")))
    _state(repo, "2026-05-20", act)
    reader = CorpusReader(repo)

    message = _refusal(lambda: reader.get_law_at("prøveloven", "2026-05-12"))

    assert message == _absent("prøveloven", "2026-05-12")
    assert "ny 1 og ny 1." in reader.get_law_at("prøveloven", "2026-05-03")


def test_an_address_another_act_held_is_refused_and_names_that_act(
    address_of_three: CorpusReader,
) -> None:
    """``psykisk-helsevernforskriften`` in lovverk: the act of 2011 left, and the
    act of 2026 took its address."""
    message = _refusal(lambda: address_of_three.get_law_at("prøveloven", "2026-05-03"))

    assert message == (
        f"{_absent('prøveloven', '2026-05-03')}. "
        f"Another act held its address that day: {OLD} (Lov {OLD})"
    )


def test_a_holder_without_a_title_is_named_by_its_id(repo: Path) -> None:
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel"), unnamed=("title",)))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    message = _refusal(lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"))

    assert message.endswith(f". Another act held its address that day: {OLD}")


def test_a_new_act_is_not_served_the_text_of_an_older_similar_one(repo: Path) -> None:
    """git reads a new file with much the same text as a copy of the older one and
    walks on in the older act's history."""
    older = Act(OLD, "satser-2025", _wording("sats", "Satsen er 100 kroner."))
    newer = Act(NEW, "satser-2026", _wording("sats", "Satsen er 110 kroner."))
    _state(repo, "2026-05-01", older)
    _state(repo, "2026-05-10", older, newer)

    message = _refusal(lambda: CorpusReader(repo).get_law_at("satser-2026", "2026-05-03"))

    assert message == _absent("satser-2026", "2026-05-03")


@pytest.fixture
def moved(repo: Path) -> tuple[CorpusReader, dict[str, str]]:
    """``mineralloven`` in lovverk: until 2026-06-30 the older act held the address
    and the act that holds it today stood beside it with a suffix."""
    old = Act(OLD, "prøveloven", _wording("gammel"))
    beside = Act(NEW, "prøveloven-2", _wording("ny"))
    third = Act(THIRD, "annenloven", _wording("annen"))
    commits = {
        "2026-05-01": _state(repo, "2026-05-01", old, beside),
        "2026-05-05": _state(repo, "2026-05-05", old, beside, third),
        "2026-05-10": _state(
            repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny", "Tillegg.")), third
        ),
    }
    return CorpusReader(repo), commits


def test_an_act_is_served_from_the_address_it_had_that_day(
    moved: tuple[CorpusReader, dict[str, str]],
) -> None:
    reader, _commits = moved

    text = reader.get_law_at("prøveloven", "2026-05-07")

    assert text == Act(NEW, "prøveloven-2", _wording("ny")).markdown()
    assert "Tillegg." in reader.get_law_at("prøveloven", "2026-05-10")


def test_an_act_moved_twice_keeps_its_own_text_at_every_date(repo: Path) -> None:
    for day, slug in (("01", "førsteloven"), ("05", "andreloven"), ("10", "tredjeloven")):
        _state(repo, f"2026-05-{day}", Act(NEW, slug, _wording("ny", f"Endret {day}.")))
    reader = CorpusReader(repo)

    for day, last_change in (("03", "01"), ("07", "05"), ("12", "10")):
        assert f"Endret {last_change}." in reader.get_law_at("tredjeloven", f"2026-05-{day}")


def test_an_act_rewritten_while_it_moved_is_found_by_its_id(repo: Path) -> None:
    """Nothing in the text joins the two files, so git's walk ends at the move and
    the act looked as if it had only arrived then."""
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("første")))
    _state(repo, "2026-05-10", Act(NEW, "andreloven", _wording("helt annen")))

    text = CorpusReader(repo).get_law_at("andreloven", "2026-05-03")

    assert text == Act(NEW, "førsteloven", _wording("første")).markdown()


def test_an_act_is_found_in_a_state_from_before_slugs(repo: Path) -> None:
    """lovverk on 2026-04-26: files named by id, records without slug or title."""
    nameless = ("slug", "title")
    _state(
        repo,
        "2026-05-01",
        Act(OLD, OLD, _wording("gammel"), unnamed=nameless),
        Act(NEW, NEW, _wording("ny"), unnamed=nameless),
    )
    _state(repo, "2026-05-05", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))
    reader = CorpusReader(repo)

    assert reader.get_law_at("prøveloven", "2026-05-03") == Act(NEW, NEW, _wording("ny")).markdown()


def test_a_text_that_carries_no_id_is_served_as_before(repo: Path) -> None:
    _state(repo, "2026-05-01", Act(NEW, "prøveloven", _wording("ny"), states=None))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny", "Tillegg."), states=None))

    text = CorpusReader(repo).get_law_at("prøveloven", "2026-05-03")

    assert text == Act(NEW, "prøveloven", _wording("ny"), states=None).markdown()


def test_a_listed_act_without_its_file_is_damage_and_not_absence(repo: Path) -> None:
    """``vass-og-avløpsanleggslova`` in lovverk was listed at its address from
    2026-05-04 and had no file there until 2026-07-10."""
    _state(repo, "2026-05-01", Act(NEW, "prøveloven", _wording("ny"), filed=False))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    message = _refusal(
        lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"), StateIntegrityError
    )

    assert "lists 'prøveloven' as current but 'lover/prøveloven.md' is not" in message
    assert "not historical absence" in message


def test_a_listed_file_that_carries_another_act_is_never_served(repo: Path) -> None:
    """The manifest and the file contradict each other: neither can be believed."""
    _state(repo, "2026-05-01", Act(NEW, "prøveloven", _wording("ny"), states=OLD))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    message = _refusal(
        lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"), StateIntegrityError
    )

    assert NEW in message
    assert OLD in message
    assert "lover/prøveloven.md" in message


def test_an_act_listed_at_the_address_without_a_file_is_not_named(repo: Path) -> None:
    """Only a text that was there shows who held the address."""
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", "", filed=False))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    message = _refusal(lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"))

    assert message == _absent("prøveloven", "2026-05-03")


def test_a_day_before_the_manifest_is_absence(repo: Path) -> None:
    """lovverk's first commits, 2026-04-22 to 2026-04-25, hold no documents."""
    (repo / "README.md").write_text("Empty corpus.\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "skeleton")
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    message = _refusal(lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"))

    assert message == _absent("prøveloven", "2026-05-03")


def _lose(repo: Path, commit: str, path: str) -> None:
    """Damage the repository: the commit still lists ``path``, its object is gone."""
    blob = _git(repo, "rev-parse", f"{commit}:{path}")
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()


def test_a_text_git_has_lost_is_damage_and_not_absence(repo: Path) -> None:
    act = Act(NEW, "prøveloven", _wording("ny"))
    commit = _state(repo, "2026-05-01", act)
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny", "Tillegg.")))
    _lose(repo, commit, act.path)
    reader = CorpusReader(repo)

    assert "not historical absence" in _refusal(
        lambda: reader.get_law_at("prøveloven", "2026-05-03"), StateIntegrityError
    )
    assert "not historical absence" in _refusal(
        lambda: reader.diff_law_versions("prøveloven", "2026-05-03", "2026-05-12"),
        StateIntegrityError,
    )


def test_a_manifest_git_has_lost_is_damage_and_not_a_state_before_the_corpus(repo: Path) -> None:
    commit = _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))
    _lose(repo, commit, "manifest.json")
    reader = CorpusReader(repo)

    for ask in (
        lambda: reader.get_law_at("prøveloven", "2026-05-03"),
        lambda: reader.at_state("2026-05-03").get_section("prøveloven", "1"),
    ):
        message = _refusal(ask, StateIntegrityError)
        assert f"corpus state {commit} is damaged: its manifest.json" in message
        assert "not historical absence" in message


@pytest.mark.parametrize("content", [b"{not json", b'{"version": 1}', b"\xff"])
def test_a_manifest_that_is_none_is_damage_and_not_absence(repo: Path, content: bytes) -> None:
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("første")))
    (repo / "manifest.json").write_bytes(content)
    _git(repo, "commit", "-am", "damage", day="2026-05-03")
    (repo / "manifest.json").unlink()
    _state(repo, "2026-05-10", Act(NEW, "andreloven", _wording("helt annen")))

    message = _refusal(
        lambda: CorpusReader(repo).get_law_at("andreloven", "2026-05-05"), StateIntegrityError
    )

    assert message == (
        "the corpus as of 2026-05-05 could not be read — "
        "an operational failure, not historical absence"
    )


def _no_repository(repo: Path, _monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / ".git" / "HEAD").unlink()


def _no_git(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(repo))


@pytest.mark.parametrize("breaks", [_no_repository, _no_git])
def test_a_corpus_git_cannot_read_is_a_typed_failure(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    breaks: Callable[[Path, pytest.MonkeyPatch], None],
) -> None:
    _state(repo, "2026-05-01", Act(NEW, "prøveloven", _wording("ny")))
    breaks(repo, monkeypatch)

    message = _refusal(
        lambda: CorpusReader(repo).get_law_at("prøveloven", "2026-05-03"), StateIntegrityError
    )

    assert message == (
        "the corpus as of 2026-05-03 could not be read — "
        "an operational failure, not historical absence"
    )


def test_a_shallow_clone_answers_for_its_own_reach_first(
    moved: tuple[CorpusReader, dict[str, str]], tmp_path: Path
) -> None:
    """What the clone cannot see is never told as history (ADR-0003)."""
    reader, _commits = moved
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "--depth", "1", f"file://{reader.corpus_path}", str(clone))

    message = _refusal(
        lambda: CorpusReader(clone).get_law_at("prøveloven", "2026-05-03"), ShallowHistoryError
    )

    assert "did not exist" not in message
    assert OLD not in message


# ---------- diff_law_versions: the same act on both sides ----------


def test_a_diff_compares_the_act_with_itself_across_a_move(
    moved: tuple[CorpusReader, dict[str, str]],
) -> None:
    """The commit named for a side is the act's own last one, never the state's."""
    reader, commits = moved

    diff = reader.diff_law_versions("prøveloven", "2026-05-07", "2026-05-12")

    assert diff["resolved_commit_a"] == commits["2026-05-01"]
    assert diff["resolved_commit_b"] == commits["2026-05-10"]
    assert diff["summary"] == {"sections_added": 0, "sections_removed": 0, "sections_changed": 1}
    assert "gammel" not in json.dumps(diff, ensure_ascii=False)
    assert "+Tillegg." in diff["sections"][0]["unified_diff"]


def test_an_act_found_by_its_id_is_named_by_its_last_commit_of_that_day(repo: Path) -> None:
    """Two versions stood at the address it had then; the later one answers."""
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("første")))
    second = _state(repo, "2026-05-05", Act(NEW, "førsteloven", _wording("første", "Tillegg.")))
    _state(repo, "2026-05-10", Act(NEW, "andreloven", _wording("helt annen")))

    diff = CorpusReader(repo).diff_law_versions("andreloven", "2026-05-07", "2026-05-12")

    assert diff["resolved_commit_a"] == second
    assert "-Tillegg." in diff["sections"][0]["unified_diff"]


@pytest.mark.parametrize(
    ("date_a", "date_b"), [("2026-05-03", "2026-05-25"), ("2026-05-25", "2026-05-03")]
)
def test_a_diff_refuses_the_side_another_act_held(
    address_of_three: CorpusReader, date_a: str, date_b: str
) -> None:
    message = _refusal(
        lambda: address_of_three.diff_law_versions("prøveloven", date_a, date_b),
    )

    assert message == (
        f"{_absent('prøveloven', '2026-05-03')}. "
        f"Another act held its address that day: {OLD} (Lov {OLD})"
    )


def test_a_diff_side_on_an_empty_address_is_absence(address_of_three: CorpusReader) -> None:
    message = _refusal(
        lambda: address_of_three.diff_law_versions("prøveloven", "2026-05-12", "2026-05-25")
    )

    assert message == _absent("prøveloven", "2026-05-12")


# ---------- recorded_at: names as of the day, and a word when one has moved on ----------


NOTICE = {
    "requested_doc_id": NEW,
    "served_doc_id": OLD,
    "served_title": f"Lov {OLD}",
    "reason": "address_held_by_another_act",
}

ANSWERS: dict[str, Callable[[Any, str], dict[str, Any]]] = {
    "get_section": lambda state, name: state.get_section(name, "1"),
    "validate_citation": lambda state, name: state.validate_citation(f"{name} § 1"),
    "verify_quote": lambda state, name: state.verify_quote(name, "1", "gammel 1 og gammel 1."),
    "get_temporal_events": lambda state, name: state.get_temporal_events(name),
}


def _record_gate_epoch(repo: Path, commit: str) -> None:
    """Every state here predates the reconciliation gate, so events are served."""
    epoch = datetime(2026, 6, 1, tzinfo=UTC)
    write_gate_epoch(
        repo,
        TemporalGateEpoch(
            parser_version=TEMPORAL_PARSER_VERSION,
            epoch_at=epoch,
            boundary_commit=commit,
            recorded_at=epoch,
            source="sync-run",
            evidence="lovspor sync run 1",
        ),
    )


@pytest.mark.parametrize("tool", ANSWERS)
def test_a_name_that_meant_another_act_says_which_one_answered(
    moved: tuple[CorpusReader, dict[str, str]], tool: str
) -> None:
    """The namespace of the day decides (ADR-0011 point 5); the caller knows only
    the act the name means today."""
    reader, commits = moved
    _record_gate_epoch(reader.corpus_path, commits["2026-05-10"])

    answer = ANSWERS[tool](reader.at_state("2026-05-03"), "prøveloven")

    assert answer["identity_notice"] == NOTICE
    assert answer["slug"] == "prøveloven"
    assert "mapped_from_slug" not in answer


@pytest.mark.parametrize("tool", ANSWERS)
def test_a_name_that_means_the_same_act_adds_nothing(
    moved: tuple[CorpusReader, dict[str, str]], tool: str
) -> None:
    reader, commits = moved
    _record_gate_epoch(reader.corpus_path, commits["2026-05-10"])

    assert "identity_notice" not in ANSWERS[tool](reader.at_state("2026-05-07"), "annenloven")
    assert "identity_notice" not in ANSWERS[tool](reader.at_state("2026-05-12"), "prøveloven")


def test_the_live_tools_never_carry_the_notice(
    moved: tuple[CorpusReader, dict[str, str]],
) -> None:
    reader, commits = moved
    _record_gate_epoch(reader.corpus_path, commits["2026-05-10"])

    for tool, ask in ANSWERS.items():
        assert "identity_notice" not in ask(reader, "prøveloven"), tool


def test_the_notice_reaches_the_tool_answer(moved: tuple[CorpusReader, dict[str, str]]) -> None:
    reader, _commits = moved
    tool = build_server(reader.corpus_path)._tool_manager._tools["get_section"].fn

    answer = tool(slug="prøveloven", section_id="1", recorded_at="2026-05-03")

    assert answer["identity_notice"] == NOTICE
    assert "gammel 1 og gammel 1." in answer["body"]


def test_a_failed_check_of_another_act_carries_the_notice_too(
    moved: tuple[CorpusReader, dict[str, str]],
) -> None:
    """A denial about the wrong act misleads as much as a confirmation."""
    state = moved[0].at_state("2026-05-03")

    unknown_section = state.validate_citation("prøveloven § 99")
    foreign_quote = state.verify_quote("prøveloven", "1", "ny 1 og ny 1.")

    assert unknown_section["valid"] is False
    assert unknown_section["identity_notice"] == NOTICE
    assert foreign_quote["verified"] is False
    assert foreign_quote["identity_notice"] == NOTICE


@pytest.mark.parametrize("tool", ["get_section", "validate_citation", "verify_quote"])
@pytest.mark.parametrize(
    "beside",
    [(), (Act(NEW, "gammelloven", _wording("ny")),)],
    ids=["today's act not there yet", "today's act there under another name"],
)
def test_a_short_name_that_meant_another_act_says_so(
    repo: Path, tool: str, beside: tuple[Act, ...]
) -> None:
    """``inkassoloven`` in lovverk: the short name of the act of 1988, and since
    2026-05-23 the address of the act of 2026. The names of the day come first in
    every tool, so none reports one act and reads another."""
    _state(repo, "2026-05-01", Act(OLD, "prøveloven-prøl", _wording("gammel")), *beside)
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    answer = ANSWERS[tool](CorpusReader(repo).at_state("2026-05-03"), "prøveloven")

    assert answer["identity_notice"] == NOTICE
    assert answer["slug"] == "prøveloven-prøl"


@pytest.mark.parametrize("tool", ["get_section", "validate_citation", "verify_quote"])
def test_a_name_the_current_tools_read_as_a_short_name_counts_too(repo: Path, tool: str) -> None:
    """Today's tools serve the new act under the old act's name (#585)."""
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven-2", _wording("ny")))

    answer = ANSWERS[tool](CorpusReader(repo).at_state("2026-05-03"), "prøveloven")

    assert answer["identity_notice"] == NOTICE


@pytest.mark.parametrize("tool", ["get_section", "validate_citation", "verify_quote"])
@pytest.mark.parametrize(
    "today",
    [
        (Act(THIRD, "annenloven", "Tekst."),),
        (Act(NEW, "prøveloven", "Tekst."), Act(THIRD, "prøveloven", "Tekst.")),
        (Act(NEW, "prøveloven-2", "Tekst."), Act(THIRD, "prøveloven-3", "Tekst.")),
    ],
    ids=["nobody", "a slug two acts claim", "a short name of two acts"],
)
def test_a_name_that_means_no_one_act_today_adds_nothing(
    repo: Path, tool: str, today: tuple[Act, ...]
) -> None:
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", *today)

    answer = ANSWERS[tool](CorpusReader(repo).at_state("2026-05-03"), "prøveloven")

    assert answer["slug"] == "prøveloven"
    assert "identity_notice" not in answer


def test_a_name_of_today_is_mapped_by_the_acts_id(repo: Path) -> None:
    """A rename is the same act under another name: mapped and named, no notice."""
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("ny")))
    _state(repo, "2026-05-05", Act(NEW, "andreloven", _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, "tredjeloven", _wording("helt annen")))
    reader = CorpusReader(repo)

    for day, slug in (("2026-05-03", "førsteloven"), ("2026-05-07", "andreloven")):
        state = reader.at_state(day)
        section = state.get_section("tredjeloven", "1")
        cited = state.validate_citation("tredjeloven § 1")
        for answer in (section, cited):
            assert (answer["slug"], answer["mapped_from_slug"]) == (slug, "tredjeloven")
            assert "identity_notice" not in answer
        assert state.verify_quote("tredjeloven", "1", "ny 1 og ny 1.")["verified"] is True


@pytest.mark.parametrize("name", ["prøveloven-prøl", "prøveloven", "prøl."])
def test_a_state_from_before_slugs_answers_for_the_names_of_today(repo: Path, name: str) -> None:
    """lovverk on 2026-04-26: every act was there, and every one was told to be absent."""
    acts = [
        Act(doc_id, doc_id, _wording(word), unnamed=("slug", "title"))
        for doc_id, word in ((OLD, "gammel"), (NEW, "annen"))
    ]
    _state(repo, "2026-05-01", *acts)
    commit = _state(repo, "2026-05-10", Act(OLD, "prøveloven-prøl", _wording("gammel")))
    _record_gate_epoch(repo, commit)
    state = CorpusReader(repo).at_state("2026-05-03")

    answers = {tool: ask(state, name) for tool, ask in ANSWERS.items()}

    for tool, answer in answers.items():
        assert answer["slug"] == OLD
        assert answer.get("mapped_from_slug") == (None if tool == "verify_quote" else name)
        assert "identity_notice" not in answer
    assert "gammel 1 og gammel 1." in answers["get_section"]["body"]
    assert answers["validate_citation"]["valid"] is True
    assert answers["verify_quote"]["verified"] is True


def test_a_state_from_before_slugs_never_takes_the_section_of_another_act_for_its_own(
    repo: Path,
) -> None:
    """lovverk on 2026-04-26: ``luftfartsloven § 13`` counted as § 13 of the act it stood in."""
    linked = "Se [annenloven § 1](lov/2009-01-01-1/§1) og tredjeloven § 1."
    unnamed = ("slug", "title")
    _state(
        repo,
        "2026-05-01",
        Act(NEW, NEW, linked, unnamed=unnamed),
        Act(OLD, OLD, "Tekst.", unnamed=unnamed),
    )
    _state(repo, "2026-05-10", Act(NEW, "førsteloven", linked), Act(OLD, "annenloven", "Tekst."))

    section = CorpusReader(repo).at_state("2026-05-03").get_section("førsteloven", "1")

    link, loose = section["cross_references"]
    assert (link["target_slug"], link["target_section_id"], link["valid"]) == (OLD, "1", True)
    assert (loose["target_slug"], loose["valid"]) == (None, None)
    assert "the text names another act beside it, 'tredjeloven'" in loose["reason"]


@pytest.mark.parametrize("slugs", [("førsteloven", "annenloven-al"), (NEW, OLD)])
def test_a_name_of_today_counts_beside_a_second_act(repo: Path, slugs: tuple[str, str]) -> None:
    """``rettshjelpsloven § 1, jf. straffeloven § 185`` was confirmed for straffeloven § 1:
    the name the day does not know was dropped, because two short names stood there."""
    texts = (_wording("ny"), _wording("gammel"))
    then = zip((NEW, OLD), slugs, texts, strict=True)
    now = zip((NEW, OLD), ("andreloven-anl", "annenloven-al"), texts, strict=True)
    _state(repo, "2026-05-01", *(Act(*parts) for parts in then))
    _state(repo, "2026-05-10", *(Act(*parts) for parts in now))
    state = CorpusReader(repo).at_state("2026-05-03")

    both = state.validate_citation("andreloven § 1, jf. annenloven § 1")

    assert (both["valid"], both["slug"]) == (False, None)
    assert "'andreloven' names andreloven-anl; 'annenloven' names " in both["reason"]
    assert state.validate_citation("andreloven § 1")["slug"] == slugs[0]


@pytest.mark.parametrize("citation", ["dsl. § 1, jf. annenloven § 1", "dsl. § 1"])
@pytest.mark.parametrize("slugs", [("førsteloven", "annenloven-al"), (NEW, OLD)])
def test_a_name_of_several_acts_today_is_never_left_out(
    repo: Path, slugs: tuple[str, str], citation: str
) -> None:
    """``aml. § 1-1, jf. aksjeloven § 1-1`` was confirmed for aksjeloven on 2026-04-26: that
    state has no names, and today two acts are called ``aml.``."""
    acts = (Act(NEW, slugs[0], _wording("ny")), Act(OLD, slugs[1], _wording("gammel")))
    _state(repo, "2026-05-01", *acts)
    today = (Act(NEW, "delingslova-dsl", _wording("ny")), Act(OLD, "annenloven-al", "Tekst."))
    _state(repo, "2026-05-10", *today, Act(THIRD, "domstolloven-dsl", "Tekst."))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "'dsl.' names " in answer["reason"]
    assert "delingslova-dsl, domstolloven-dsl" in answer["reason"]


def test_an_act_two_names_of_today_mean_is_listed_once(repo: Path) -> None:
    acts = (Act(NEW, "førsteloven", _wording("ny")), Act(OLD, "andreloven", "Tekst."))
    _state(repo, "2026-05-01", *acts)
    today = (Act(NEW, "delingslova-dsl", _wording("ny")), Act(OLD, "domstolloven-dsl", "Tekst."))
    _state(repo, "2026-05-10", *today)

    state = CorpusReader(repo).at_state("2026-05-03")

    alone = state.validate_citation("dsl. § 1")
    sure = state.validate_citation("delingslova (dsl.) § 1")

    assert (alone["valid"], alone["slug"]) == (False, None)
    assert "'dsl.' names 2 acts: delingslova-dsl, domstolloven-dsl; " in alone["reason"]
    # The name of one act says which of the two "dsl." means, as it does without a date.
    assert (sure["valid"], sure["slug"]) == (True, "førsteloven")


@pytest.mark.parametrize("name", ["nyloven", "nyloven-nyl", "nyl."])
def test_an_act_that_was_not_there_yet_is_never_left_out(repo: Path, name: str) -> None:
    """Its § was looked up in the act named beside it."""
    known = Act(OLD, "annenloven-al", _wording("gammel"))
    _state(repo, "2026-05-01", known)
    _state(repo, "2026-05-10", known, Act(NEW, "nyloven-nyl", _wording("ny")))
    state = CorpusReader(repo).at_state("2026-05-03")

    beside = state.validate_citation(f"{name} § 1, jf. annenloven § 2")
    alone = state.validate_citation(f"{name} § 1")

    assert (beside["valid"], beside["slug"]) == (False, None)
    assert beside["reason"] == (
        f"ambiguous citation: {name!r} names nyloven-nyl; 'annenloven' names annenloven-al; "
        "cite the canonical slug"
    )
    assert (alone["valid"], alone["slug"]) == (False, None)
    assert "no act identifier" in alone["reason"]


@pytest.mark.parametrize(
    ("slug", "citation"),
    [
        ("nyloven", "§ 1 i nyloven."),
        ("nyloven-nyl", "nyloven (nyl.) § 1"),
        ("nyloven-nyl", "nyloven-nyl, nyl. § 1"),
    ],
)
def test_two_names_of_an_act_that_was_not_there_yet_are_no_two_acts(
    repo: Path, slug: str, citation: str
) -> None:
    """``§ 1 i dataforvaltningsloven.`` was said to name a slug that several documents claim."""
    known = Act(OLD, "annenloven-al", _wording("gammel"))
    _state(repo, "2026-05-01", known)
    _state(repo, "2026-05-10", known, Act(NEW, slug, _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "no act identifier" in answer["reason"]


@pytest.mark.parametrize("today", ["førsteloven-fsl", "førsteloven-lfl"])
@pytest.mark.parametrize(
    "citation", ["fsl. (førsteloven) § 1", "førsteloven (fsl.) § 1", "førstelova, førsteloven, § 1"]
)
def test_two_names_of_one_act_are_no_two_acts(repo: Path, today: str, citation: str) -> None:
    """``rhjl. (rettshjelpsloven) § 11``: a name of that day and one of today."""
    _state(repo, "2026-05-01", Act(NEW, "førstelova-fsl", _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, today, _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, "førstelova-fsl")


@pytest.mark.parametrize(
    "citation",
    [
        "rhjl. (rettshjelpsloven) § 1",
        "rettshjelpsloven (rhjl.) § 1",
        "§ 1 i rettshjelpsloven (rhjl.)",
        "rettshjelpsloven § 1 (rhjl.)",
        "rettshjelploven (rettshjelpsloven) § 1",
        "Rettshjelpsloven-rhjl, rettshjelploven-rhjl § 1",
    ],
)
def test_the_name_of_today_beside_the_one_of_that_day_is_the_same_act(
    repo: Path, citation: str
) -> None:
    """The act of 1980 as lovverk calls it now and called it in May 2026: the word beside
    the ``§`` was said to be a name the slug does not carry."""
    _state(repo, "2026-05-01", Act(NEW, "rettshjelploven-rhjl", _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, "rettshjelpsloven-rhjl", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, "rettshjelploven-rhjl")
    assert "not_checked" not in answer
    assert "identity_notice" not in answer


@pytest.mark.parametrize(
    "citation",
    [
        f"{NEW} (plan- og bygningsloven) § 1",
        f"Plan- og bygningsloven ({NEW}) § 1",
        f"§ 1 i plan- og bygningsloven ({NEW})",
        f"{NEW} (plan-og-bygningsloven-pbl) § 1",
        f"{NEW} (pbl.) § 1",
        f"pbl. ({NEW}) § 1",
    ],
)
def test_a_name_of_today_beside_the_id_of_the_act_is_the_same_act(
    repo: Path, citation: str
) -> None:
    """``nl-19990326-014 (skatteloven) § 5-12`` on 2026-04-26, when the slug of an act was its
    id. ``pbl.`` means two acts today, and the id says which."""
    _state(repo, "2026-05-01", Act(NEW, NEW, _wording("ny")), Act(OLD, OLD, "Tekst."))
    today = Act(NEW, "plan-og-bygningsloven-pbl", _wording("ny"))
    _state(repo, "2026-05-10", today, Act(OLD, "byggesaksloven-pbl", "Tekst."))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, NEW)
    assert "not_checked" not in answer


@pytest.mark.parametrize("slug", [OLD, NEW])
@pytest.mark.parametrize("citation", ["{} (prøveloven) § 1", "prøveloven ({}) § 1"])
def test_the_id_says_which_act_a_name_of_today_means(repo: Path, slug: str, citation: str) -> None:
    """``forvaltningsloven`` is the slug of the act of 2025 now, and the one of 1967 is
    ``forvaltningsloven-fvl``: both go by the name."""
    _state(repo, "2026-05-01", Act(OLD, OLD, _wording("gammel")), Act(NEW, NEW, _wording("ny")))
    now = (Act(OLD, "prøveloven-prl", _wording("gammel")), Act(NEW, "prøveloven", _wording("ny")))
    _state(repo, "2026-05-10", *now)

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation.format(slug))

    assert (answer["valid"], answer["slug"]) == (True, slug)
    assert "not_checked" not in answer


@pytest.mark.parametrize("then", [NEW, "plan-og-byggelova-pbl"])
@pytest.mark.parametrize(
    "citation", ["Plan- og bygningsloven § 1", "plan- og bygningsloven (pbl.) § 1"]
)
def test_a_name_of_several_words_of_today_is_mapped_by_the_acts_id(
    repo: Path, then: str, citation: str
) -> None:
    """It was looked for word by word, and none of its words names an act."""
    _state(repo, "2026-05-01", Act(NEW, then, _wording("ny")), Act(OLD, OLD, "Tekst."))
    today = Act(NEW, "plan-og-bygningsloven-pbl", _wording("ny"))
    _state(repo, "2026-05-10", today, Act(OLD, "byggesaksloven-pbl", "Tekst."))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, then)
    assert "not_checked" not in answer


def test_a_name_of_today_that_no_slug_can_hold_is_mapped_too(repo: Path) -> None:
    """``medisinfôrforskriften`` is ``medisinf-rforskriften`` in its slug."""
    _state(repo, "2026-05-01", Act(NEW, NEW, _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, "medisinf-rloven", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("Medisinfôrloven § 1")

    assert (answer["valid"], answer["slug"]) == (True, NEW)
    assert answer["mapped_from_slug"] == "medisinf-rloven"


def test_the_files_of_that_day_say_whose_abbreviation_it_was(repo: Path) -> None:
    """``aml.`` ends the slug of a delegation too, which only mentions it."""
    deleg = Act(NEW, "deleg-etter-aml", _wording("deleg"), short="Deleg. etter aml.")
    act = Act(OLD, "arbeidsmiljøloven-aml", _wording("vern"), short="Arbeidsmiljøloven \u2013 aml")
    _state(repo, "2026-05-01", deleg, act)
    _state(repo, "2026-05-10", deleg)

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("aml. § 1")

    assert (answer["valid"], answer["slug"]) == (True, "arbeidsmiljøloven-aml")


@pytest.mark.parametrize(("doc_id", "not_checked"), [(OLD, None), (NEW, f"Lov {NEW}")])
def test_the_title_beside_a_slug_is_the_one_of_that_day(
    repo: Path, doc_id: str, not_checked: str | None
) -> None:
    """The slug went to another act, whose title is no name of the one that had it."""
    _state(repo, "2026-05-01", Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    state = CorpusReader(repo).at_state("2026-05-03")
    answer = state.validate_citation(f"§ 1 i prøveloven, Lov {doc_id}")

    assert (answer["valid"], answer.get("not_checked")) == (True, not_checked)


def test_the_longest_dated_citation_reads_its_files_at_once(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each of 150 abbreviations started two processes for every act that ends in it."""
    short = [f"{first}{second}fl" for first in "abcdegjkmprstvz" for second in "adeghjklmn"]
    acts = [
        Act(
            f"nl-2020{n:04}-{n:03}", f"prøve{n}loven-{name}", "Tekst.", short=f"Prøve \u2013 {name}"
        )
        for n, name in enumerate(short, start=101)
    ]
    _state(repo, "2026-05-01", *acts)
    _state(repo, "2026-05-10", Act(NEW, "annenloven", _wording("ny")))
    citation = f"{'. '.join(short)}. § 1"
    state = CorpusReader(repo).at_state("2026-05-03")
    state.validate_citation("annenloven § 1")
    commands: list[object] = []
    paths: list[str] = []
    start, read = subprocess.Popen.__init__, CorpusSnapshot.read_texts

    def counted(self: object, command: object, *args: object, **kwargs: object) -> None:
        commands.append(command)
        start(self, command, *args, **kwargs)  # type: ignore[arg-type, call-overload]

    def noted(self: CorpusSnapshot, wanted: list[str]) -> list[str | None]:
        paths.extend(wanted)
        return read(self, wanted)

    monkeypatch.setattr(subprocess.Popen, "__init__", counted)
    monkeypatch.setattr(CorpusSnapshot, "read_texts", noted)

    assert len(short) == 150
    assert len(citation) < 1_000
    assert state.validate_citation(citation)["slug"] == f"prøve250loven-{short[-1]}"
    assert sorted(paths) == sorted(act.path for act in acts)
    assert len(commands) <= 3
    commands.clear()
    state.validate_citation(citation)
    assert commands == []


def test_a_file_that_a_state_lacks_leaves_the_abbreviation_open(repo: Path) -> None:
    deleg = Act(NEW, "deleg-etter-aml", "", filed=False)
    act = Act(OLD, "arbeidsmiljøloven-aml", _wording("vern"), short="Arbeidsmiljøloven \u2013 aml")
    _state(repo, "2026-05-01", deleg, act)

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("aml. § 1")

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "'aml.' names 2 acts: deleg-etter-aml, arbeidsmiljøloven-aml" in answer["reason"]


NOT_THERE_YET = (
    "'stortingets-forretningsorden' names 'stortingets-forretningsorden', an act the corpus did "
    "not hold at that date; get_law_history shows when it first appeared"
)


@pytest.mark.parametrize("slug", ["annenloven-al", OLD])
@pytest.mark.parametrize(
    ("citation", "reason"),
    [
        ("annenloven, jf. Stortingets forretningsorden § 1", NOT_THERE_YET),
        ("Stortingets forretningsorden § 1, jf. annenloven", NOT_THERE_YET),
        (
            "Stortingets forretningsorden § 1, annenloven",
            "'stortingets-forretningsorden' names stortingets-forretningsorden; 'annenloven' "
            "names annenloven-al; cite the canonical slug",
        ),
    ],
)
def test_an_act_of_several_words_that_was_not_there_yet_is_never_left_out(
    repo: Path, slug: str, citation: str, reason: str
) -> None:
    """``straffeloven, jf. Stortingets forretningsorden § 5`` was confirmed for § 5 of
    straffeloven on 2026-05-15, before lovverk held the act of the second name."""
    known = Act(OLD, slug, _wording("gammel"))
    _state(repo, "2026-05-01", known)
    now = (
        Act(OLD, "annenloven-al", _wording("gammel")),
        Act(NEW, "stortingets-forretningsorden", "T."),
    )
    _state(repo, "2026-05-10", *now)

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert answer["reason"] == f"ambiguous citation: {reason}"


def test_a_longer_name_of_today_is_not_read_as_the_shorter_one_of_that_day(repo: Path) -> None:
    """Its last word names another act, which has the ``§`` too."""
    known = Act(OLD, "prøveloven", _wording("gammel"))
    _state(repo, "2026-05-01", known)
    _state(repo, "2026-05-10", known, Act(NEW, "midlertidig-prøveloven", _wording("ny")))

    answer = (
        CorpusReader(repo).at_state("2026-05-03").validate_citation("Midlertidig prøveloven § 1")
    )

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "no act identifier" in answer["reason"]


@pytest.mark.parametrize("citation", ["annenloven-al § 1, nyloven", "§ 1 nyloven, annenloven-al"])
def test_the_reason_never_says_that_an_absent_act_is_claimed_by_several(
    repo: Path, citation: str
) -> None:
    """``skatteloven-sktl § 5-12, dataforvaltningsloven`` on 2026-05-15."""
    known = Act(OLD, "annenloven-al", _wording("gammel"))
    _state(repo, "2026-05-01", known)
    _state(repo, "2026-05-10", known, Act(NEW, "nyloven-nyl", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert answer["reason"] == (
        "ambiguous citation: 'nyloven' names 'nyloven-nyl', an act the corpus did not hold at "
        "that date; get_law_history shows when it first appeared"
    )


def test_words_beside_the_act_are_handed_back_as_they_were_written(repo: Path) -> None:
    """Also a second act that is named as today and as that day."""
    first = Act(OLD, "annenloven-al", _wording("gammel"))
    _state(repo, "2026-05-01", first, Act(NEW, "rettshjelploven-rhjl", "Tekst."))
    _state(repo, "2026-05-10", first, Act(NEW, "rettshjelpsloven-rhjl", "Tekst."))
    citation = "annenloven-al § 1, jf. Rettshjelpsloven (rhjl.)"

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, "annenloven-al")
    assert answer["not_checked"] == "Rettshjelpsloven (rhjl.)"


@pytest.mark.parametrize("slugs", [("strafflova-strl", "rettshjelploven-rhjl"), (OLD, NEW)])
@pytest.mark.parametrize(
    "citation",
    [
        "straffeloven § 1",
        "straffeloven (strl.) § 1 første ledd",
        "rettshjelpsloven-rhjl § 1, jf. straffeloven",
        "straffeloven § 1, jf. rettshjelpsloven-rhjl (rettshjelpsloven)",
        "straffeloven-strl § 1, jf. Rettshjelpsloven (rhjl.)",
        # The § was confirmed for the act of the second name.
        "Straffeloven, særlig § 1, rettshjelpsloven (rhjl.)",
        "straffeloven kapittel 1 § 1, rettshjelpsloven (rhjl.)",
        "straffeloven § 1, rettshjelpsloven",
        "straffeloven og rettshjelpsloven § 1",
        "straffeloven av 1980 § 1",
        "rettshjelpsloven-rhjl § 9",
    ],
)
def test_a_citation_by_the_names_of_today_is_read_as_it_is_today(
    repo: Path, slugs: tuple[str, str], citation: str
) -> None:
    """Two acts that have another slug now, and two from the time before slugs."""
    texts = (_wording("gammel"), _wording("ny"))
    then = zip((OLD, NEW), slugs, texts, strict=True)
    names = ("straffeloven-strl", "rettshjelpsloven-rhjl")
    _state(repo, "2026-05-01", *(Act(*parts) for parts in then))
    now = zip((OLD, NEW), names, texts, strict=True)
    _state(repo, "2026-05-10", *(Act(*parts) for parts in now))
    reader = CorpusReader(repo)

    today = reader.validate_citation(citation)
    that_day = reader.at_state("2026-05-03").validate_citation(citation)

    told = ("valid", "section_id", "heading", "not_checked")
    assert {key: that_day.get(key) for key in told} == {key: today.get(key) for key in told}
    assert that_day["slug"] == dict(zip(names, slugs, strict=True)).get(today["slug"])


@pytest.mark.parametrize(
    ("citation", "doc_id", "not_checked"),
    [
        ("prøveloven § 1", NEW, None),
        (f"prøveloven § 1, jf. {OLD}", NEW, OLD),
        (f"prøveloven av 2. februar 2025 nr. 2 § 1, jf. {OLD}", NEW, OLD),
        (f"{OLD} § 1, jf. prøveloven", OLD, "prøveloven"),
        (f"{OLD} (prøveloven) § 1", OLD, None),
        ("prøveloven (prl.) § 1", OLD, None),
    ],
)
def test_the_id_settles_a_name_of_today_only_right_beside_it(
    repo: Path, citation: str, doc_id: str, not_checked: str | None
) -> None:
    """``forvaltningsloven § 1, jf. nl-19670210-000`` was confirmed for the act of 1967."""
    _state(repo, "2026-05-01", Act(OLD, OLD, _wording("gammel")), Act(NEW, NEW, _wording("ny")))
    now = (Act(OLD, "prøveloven-prl", _wording("gammel")), Act(NEW, "prøveloven", _wording("ny")))
    _state(repo, "2026-05-10", *now)

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, doc_id)
    assert answer.get("not_checked") == not_checked


def test_a_name_that_day_knows_is_never_read_by_the_names_of_today(repo: Path) -> None:
    """``prøveloven`` was the first act's alone; the second got a slug with the name later."""
    then = (Act(OLD, "prøveloven-prl", _wording("gammel")), Act(NEW, "andreloven", _wording("ny")))
    _state(repo, "2026-05-01", *then)
    _state(repo, "2026-05-10", then[0], Act(NEW, "prøveloven-2", _wording("ny")))

    answer = (
        CorpusReader(repo)
        .at_state("2026-05-03")
        .validate_citation("prøveloven § 1, jf. prøveloven-2")
    )

    assert (answer["valid"], answer["slug"]) == (True, "prøveloven-prl")
    assert answer["not_checked"] == "prøveloven-2"


def test_a_shared_name_of_that_day_and_one_of_today_settle_nothing(repo: Path) -> None:
    """Either may mean the act that both can mean, and neither has to."""
    then = (Act(OLD, "førsteloven-abc", "T."), Act(NEW, "andreloven-abc", _wording("ny")))
    _state(repo, "2026-05-01", *then, Act(THIRD, "tredjeloven", "T."))
    now = (Act(OLD, "førsteloven", "T."), Act(NEW, "andreloven-xyz", _wording("ny")))
    _state(repo, "2026-05-10", *now, Act(THIRD, "tredjeloven-xyz", "T."))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("abc. (xyz.) § 1")

    assert (answer["valid"], answer["slug"]) == (False, None)


def test_a_slug_two_acts_claimed_that_day_is_no_name_of_today(repo: Path) -> None:
    twice = (Act(OLD, "prøveloven", "Tekst."), Act(THIRD, "prøveloven", "Tekst."))
    _state(repo, "2026-05-01", *twice, Act(NEW, "førsteloven", _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, "prøveloven", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("prøveloven § 1")

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "a slug several current documents claim" in answer["reason"]


def test_a_new_name_of_an_act_with_a_slug_two_acts_claimed_is_told_so(repo: Path) -> None:
    """The reason said that several documents claim the new name; one does."""
    twice = (Act(OLD, "prøveloven", "Tekst."), Act(THIRD, "prøveloven", "Tekst."))
    _state(repo, "2026-05-01", *twice, Act(NEW, "annenloven-al", _wording("ny")))
    now = (Act(OLD, "førsteloven", "Tekst."), Act(NEW, "annenloven-al", _wording("ny")))
    _state(repo, "2026-05-10", *now)
    state = CorpusReader(repo).at_state("2026-05-03")

    for citation in ("førsteloven § 1", "annenloven-al § 1 førsteloven"):
        answer = state.validate_citation(citation)
        assert (answer["valid"], answer["slug"]) == (False, None)
        assert "'førsteloven' names 'prøveloven', a slug several current" in answer["reason"]


def test_a_slug_two_acts_claim_today_names_both_as_they_were_called(repo: Path) -> None:
    """``bergverksordning-for-svalbard`` on 2026-04-26: "no act identifier", and both were there."""
    _state(repo, "2026-05-01", Act(OLD, OLD, _wording("gammel")), Act(NEW, NEW, _wording("ny")))
    twice = (Act(OLD, "prøveloven", _wording("gammel")), Act(NEW, "prøveloven", _wording("ny")))
    _state(repo, "2026-05-10", *twice)
    state = CorpusReader(repo).at_state("2026-05-03")

    alone = state.validate_citation("prøveloven § 1")
    beside = state.validate_citation(f"prøveloven ({NEW}) § 1")

    assert (alone["valid"], alone["slug"]) == (False, None)
    assert f"'prøveloven' names 2 acts: {OLD}, {NEW}; " in alone["reason"]
    assert (beside["valid"], beside["slug"]) == (True, NEW)


def test_two_acts_of_one_day_and_of_today_are_read_in_the_same_order_every_time(
    repo: Path,
) -> None:
    acts = (Act(NEW, "førsteloven", _wording("ny")), Act(OLD, "tredjelov", _wording("gammel")))
    _state(repo, "2026-05-01", *acts)
    _state(repo, "2026-05-10", Act(NEW, "andrelova", _wording("ny")), acts[1])

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("andrelova § 1, tredjelov")

    assert (answer["valid"], answer["slug"]) == (False, None)
    assert "it names more than one act (andrelova, tredjelov)" in answer["reason"]


def test_the_section_is_looked_up_in_the_act_that_was_found(repo: Path) -> None:
    """Today's slug of the act was the short name of another one that day."""
    section = _wording("annen", "### § 7. Gebyr\n\nGebyret er 100 kroner.")
    named_so = Act(THIRD, "andreloven-anl-2", section)
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("ny")), named_so)
    _state(repo, "2026-05-10", Act(NEW, "andreloven-anl", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation("anl. § 7")

    assert (answer["valid"], answer["slug"]) == (False, "førsteloven")
    assert (answer["section_id"], answer["mapped_from_slug"]) == ("7", "anl.")


def test_a_state_from_before_slugs_is_searched_too(repo: Path) -> None:
    """An empty list would say that no act held the words that day."""
    _state(repo, "2026-05-01", Act(OLD, OLD, _wording("gammel"), unnamed=("slug", "title")))
    _state(repo, "2026-05-10", Act(OLD, "prøveloven", _wording("gammel")))

    found = CorpusReader(repo).at_state("2026-05-03").search_body("gammel 7")

    assert [(hit["slug"], hit["doc_id"]) for hit in found["results"]] == [(OLD, OLD)]


def test_a_short_name_of_today_is_mapped_by_the_acts_id(repo: Path) -> None:
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("ny")))
    _state(repo, "2026-05-10", Act(NEW, "andreloven-anl", _wording("ny")))
    state = CorpusReader(repo).at_state("2026-05-03")

    for name in ("andreloven", "anl."):
        for answer in (state.get_section(name, "1"), state.validate_citation(f"{name} § 1")):
            assert (answer["slug"], answer["mapped_from_slug"]) == ("førsteloven", name)
            assert "identity_notice" not in answer


def test_a_short_name_of_two_acts_today_is_mapped_to_neither(repo: Path) -> None:
    _state(repo, "2026-05-01", Act(NEW, "førsteloven", _wording("ny")))
    today = (Act(NEW, "andreloven-al", "Tekst."), Act(OLD, "andreloven-2", "Tekst."))
    _state(repo, "2026-05-10", *today)
    state = CorpusReader(repo).at_state("2026-05-03")

    message = _refusal(lambda: state.get_section("andreloven", "1"))

    assert message.startswith("short name 'andreloven' names 2 laws: ")
    assert state.validate_citation("andreloven § 1")["slug"] is None


@pytest.mark.parametrize(
    ("citation", "slug", "noticed"),
    [
        ("førsteloven § 1, jf. prøveloven", "førsteloven", False),
        ("prøveloven § 1, jf. annen-lov", "prøveloven", True),
    ],
)
def test_the_notice_is_about_the_name_that_was_read(
    repo: Path, citation: str, slug: str, noticed: bool
) -> None:
    """``forskrift-om-reseptregisteret`` in lovverk was only renamed, and nobody has that
    name today; the act named beside it was taken for the one that was meant."""
    beside = Act(THIRD, "annen-lov", _wording("annen"))
    first = Act("nl-20260404-004", "førsteloven", _wording("første"))
    renamed = Act("nl-20260404-004", "andreloven", _wording("første"))
    _state(repo, "2026-05-01", first, beside, Act(OLD, "prøveloven", _wording("gammel")))
    _state(repo, "2026-05-10", renamed, beside, Act(NEW, "prøveloven", _wording("ny")))

    answer = CorpusReader(repo).at_state("2026-05-03").validate_citation(citation)

    assert (answer["valid"], answer["slug"]) == (True, slug)
    assert answer.get("identity_notice") == (NOTICE if noticed else None)


def test_a_name_of_today_is_never_mapped_to_a_similar_act(repo: Path) -> None:
    """The act was not in the corpus yet; git's walk from its file ends in the
    older act's, whose text answered under the new act's name."""
    older = Act(OLD, "satser-2025", _wording("sats", "Satsen er 100 kroner."))
    newer = Act(NEW, "satser-2026", _wording("sats", "Satsen er 110 kroner."))
    _state(repo, "2026-05-01", older)
    _state(repo, "2026-05-10", older, newer)
    state = CorpusReader(repo).at_state("2026-05-03")

    message = _refusal(lambda: state.get_section("satser-2026", "1"))
    cited = state.validate_citation("satser-2026 § 1")
    quoted = state.verify_quote("satser-2026", "1", "Satsen er 100 kroner.")

    assert message.startswith("no law with slug 'satser-2026' in the corpus state at 2026-05-03")
    assert cited["valid"] is False
    assert cited["slug"] is None
    assert quoted["verified"] is False
    assert "xml_hash" not in quoted
