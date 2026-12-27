"""Research capture of Besl. O. sources (E18): opt-in, same sources, nothing new.

The default capture of a Besl. O. act fetches no Stortinget source at all, exactly
as before. `capture_with_besl_o` adds only data.stortinget.no saker listings of the
decision session and the one before, and the cases an exact Innst. O. reference in
them proposes; it records the opt-in in the capture's scope.
"""

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.crosswalk import capture as cap
from lovspor.crosswalk import commands
from lovspor.crosswalk.cache import load_manifest
from lovspor.crosswalk.commands import besl_o_capture_impl
from tests.unit.cli_output import said
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, FakeClock


def _sources(tmp_path: Path) -> cap.Sources:
    clock = FakeClock()
    return cap.Sources(pacer=cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep))


def test_the_default_capture_of_besl_o_acts_fetches_no_stortinget_source(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    manifest = cap.capture(tmp_path / "c", LAWS, COMMIT, _sources(tmp_path))
    assert manifest["stortinget"] == []
    assert "decision_kinds" not in manifest["scope"]


def test_the_research_capture_adds_the_hint_listings_and_hinted_cases(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock)
    manifest = cap.capture_with_besl_o(tmp_path / "c", LAWS, COMMIT, _sources(tmp_path))
    listings = sorted(e["key"] for e in manifest["stortinget"] if e["kind"] == "saker")
    cases = sorted(e["key"] for e in manifest["stortinget"] if e["kind"] == "sak")
    assert listings == [
        "2000-2001",
        "2001-2002",
        "2002-2003",
        "2004-2005",
        "2005-2006",
        "2006-2007",
        "2007-2008",
        "2008-2009",
    ]
    assert cases == [23063, 32756, 32779, 33039, 37340, 41360]
    assert all(e["error"] is None and e["stage"] == "discovery" for e in manifest["stortinget"])
    assert manifest["scope"]["decision_kinds"] == ["lovvedtak", "besl_o"]
    assert load_manifest(tmp_path / "c") == manifest


def test_a_case_named_by_no_innst_o_of_the_act_is_not_fetched(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    """Innst. O. nr. 31 is in the listing but no act cites it: sak 23064 stays unfetched."""
    mock_besl_o_scenario(httpx_mock)
    manifest = cap.capture_with_besl_o(tmp_path / "c", LAWS, COMMIT, _sources(tmp_path))
    assert 23064 not in {e["key"] for e in manifest["stortinget"] if e["kind"] == "sak"}


def test_the_cli_opt_in_runs_the_research_capture(tmp_path: Path, httpx_mock: HTTPXMock) -> None:
    mock_besl_o_scenario(httpx_mock)
    laws = tmp_path / "laws.txt"
    laws.write_text("\n".join(LAWS) + "\n")
    out = besl_o_capture_impl(tmp_path / "c", laws, COMMIT, _sources(tmp_path))
    assert out == "captured 2 archives and 14 Stortinget responses (0 failed)"
    assert load_manifest(tmp_path / "c")["scope"]["decision_kinds"] == ["lovvedtak", "besl_o"]


def test_the_capture_command_offers_the_opt_in() -> None:
    result = CliRunner().invoke(
        app, ["ops", "crosswalk", "capture", "--help"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0 and said("--besl-o", result.output)


@pytest.mark.parametrize(("flag", "expected"), [([], "default"), (["--besl-o"], "research")])
def test_capture_command_selects_the_requested_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: list[str], expected: str
) -> None:
    calls = []

    def default(cache: Path, laws: Path, commit: str) -> str:
        calls.append(("default", cache, laws, commit))
        return "default capture"

    def research(cache: Path, laws: Path, commit: str) -> str:
        calls.append(("research", cache, laws, commit))
        return "research capture"

    monkeypatch.setattr(commands, "capture_impl", default)
    monkeypatch.setattr(commands, "besl_o_capture_impl", research)
    cache, laws = tmp_path / "cache", tmp_path / "laws.txt"
    result = CliRunner().invoke(
        app,
        [
            "ops",
            "crosswalk",
            "capture",
            "--cache",
            str(cache),
            "--laws",
            str(laws),
            "--lovverk-commit",
            COMMIT,
            *flag,
        ],
    )

    assert result.exit_code == 0
    assert result.output.strip() == f"{expected} capture"
    assert calls == [(expected, cache, laws, COMMIT)]
    assert not cache.exists()


def test_research_capture_refuses_an_unreadable_law_list_before_creating_cache(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    cache, laws = tmp_path / "cache", tmp_path / "missing.txt"
    result = CliRunner().invoke(
        app,
        [
            "ops",
            "crosswalk",
            "capture",
            "--cache",
            str(cache),
            "--laws",
            str(laws),
            "--lovverk-commit",
            COMMIT,
            "--besl-o",
        ],
    )
    assert result.exit_code == 1
    assert "refused: law list unreadable" in result.output
    assert not cache.exists()
    assert not httpx_mock.get_requests()
