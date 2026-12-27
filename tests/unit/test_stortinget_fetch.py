"""Explicit-list fetch of data.stortinget.no Innst. L XML (#1373)."""

import hashlib
import json
import stat
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.errors import StortingetFetchError
from lovspor.regjeringen_fetch.fetch import USER_AGENT, FetchClock
from lovspor.stortinget_fetch.commands import fetch_impl
from lovspor.stortinget_fetch.fetch import (
    MAX_URLS,
    FetchSettings,
    check_url,
    prepare_out,
    read_url_list,
    run_fetch,
)
from lovspor.stortinget_fetch.models import FetchOutcome, FetchRun, all_fetched
from tests.unit.cli_output import option_help

ROBOTS = "https://data.stortinget.no/robots.txt"
BASE = "https://data.stortinget.no/eksport/"
INNST = f"{BASE}publikasjon?publikasjonid=inns-202425-123l"
INNST2 = f"{BASE}publikasjon?publikasjonid=inns-202425-1234l"
VEDTAK = f"{BASE}publikasjon?publikasjonid=vedtak-202425-034"
LISTING = f"{BASE}publikasjoner?publikasjontype=innstilling&sesjonid=2024-2025"
CASE = f"{BASE}sak?sakid=104567"
VOTES = f"{BASE}voteringer?sakid=104567"
XML = b'<?xml version="1.0" encoding="utf-8"?><publikasjon xmlns="http://data.stortinget.no"/>'


class _Clock:
    """Time as an input: ``sleep`` advances ``monotonic`` and is recorded."""

    def __init__(self) -> None:
        self.ticks = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.ticks

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.ticks += seconds

    def now(self) -> datetime:
        return datetime(2026, 12, 18, 12, 0, tzinfo=UTC) + timedelta(seconds=self.ticks)

    def as_fetch_clock(self) -> FetchClock:
        return FetchClock(now=self.now, monotonic=self.monotonic, sleep=self.sleep)


def _out(tmp_path: Path) -> Path:
    return prepare_out(tmp_path / "staging")


def _robots(httpx_mock: HTTPXMock, text: str = "User-agent: *\nAllow: /\n") -> None:
    httpx_mock.add_response(url=ROBOTS, text=text)


def _run(urls: list[str], out: Path, clock: _Clock, max_bytes: int = 1024) -> FetchRun:
    settings = FetchSettings(max_bytes=max_bytes, clock=clock.as_fetch_clock())
    with httpx.Client() as client:
        return run_fetch(client, tuple(urls), out, settings)


def _requested(httpx_mock: HTTPXMock) -> list[str]:
    return [str(request.url) for request in httpx_mock.get_requests()]


@pytest.mark.parametrize(
    "url",
    [
        INNST,
        INNST2,
        f"{BASE}publikasjon?publikasjonid=inns-199900-001l",
        VEDTAK,
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-1234",
        f"{BASE}publikasjon?publikasjonid=vedtak-199900-001",
        LISTING,
        CASE,
        VOTES,
        f"{BASE}sak?sakid=1",
    ],
)
def test_the_grammar_accepts_the_five_endpoints(url: str) -> None:
    assert check_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        INNST.replace("https", "http"),
        INNST.replace("data.stortinget.no", "www.stortinget.no"),
        INNST + "#x",
        INNST + "&x=1",
        f"{BASE}publikasjon?publikasjonid=inns-202426-123l",
        f"{BASE}publikasjon?publikasjonid=inns-202425-12l",
        f"{BASE}publikasjon?publikasjonid=inns-202425-0123l",
        f"{BASE}publikasjon?publikasjonid=inns-202425-12345l",
        f"{BASE}publikasjon?publikasjonid=inns-202425-000l",
        f"{BASE}publikasjon?publikasjonid=inns-202425-123s",
        f"{BASE}publikasjon?publikasjonid=inns-202425-123",
        f"{BASE}publikasjon?publikasjonid=prop-202425-123l",
        f"{BASE}publikasjon?publikasjonid=vedtak-202426-034",
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-34",
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-0034",
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-12345",
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-000",
        f"{BASE}publikasjon?publikasjonid=vedtak-202425-034l",
        f"{BASE}publikasjon?publikasjonid=vedtak-\uff12\uff10\uff12\uff1425-034",
        f"{BASE}publikasjon?publikasjonid=anmerk-202425-001",
        VEDTAK + "&x=1",
        f"{BASE}publikasjon?publikasjonid=inns-\uff12\uff10\uff12\uff1425-123l",
        f"{BASE}publikasjoner?sesjonid=2024-2025&publikasjontype=innstilling",
        f"{BASE}publikasjoner?publikasjontype=innstilling&sesjonid=2024-2026",
        f"{BASE}publikasjoner?publikasjontype=proposisjon&sesjonid=2024-2025",
        f"{BASE}sak?sakid=0",
        f"{BASE}sak?sakid=01",
        f"{BASE}sak?sakid=-1",
        f"{BASE}saker?sakid=1",
        f"{BASE}voteringer?sakid=1&x=1",
        f"{BASE}sak?sakid=1\n",
        "https://data.stortinget.no/robots.txt",
        "https://data.stortinget.no:443/eksport/sak?sakid=1",
        "",
    ],
)
def test_the_grammar_refuses_everything_else(url: str) -> None:
    with pytest.raises(StortingetFetchError, match="url_not_allowed"):
        check_url(url)


def test_a_list_with_one_bad_url_is_refused_whole(tmp_path: Path) -> None:
    listed = tmp_path / "urls.txt"
    listed.write_text(f"# comment\n{INNST}\n\n{INNST}\n{INNST}&x=1\n", encoding="utf-8")
    with pytest.raises(StortingetFetchError, match="url_not_allowed"):
        read_url_list(listed, 10)


def test_the_list_drops_blanks_comments_and_repeats(tmp_path: Path) -> None:
    listed = tmp_path / "urls.txt"
    listed.write_text(f"# comment\n{INNST}\n\n{INNST}\n{CASE}\n", encoding="utf-8")
    assert read_url_list(listed, 10) == (INNST, CASE)


def test_the_url_count_is_capped(tmp_path: Path) -> None:
    listed = tmp_path / "urls.txt"
    listed.write_text(f"{INNST}\n{CASE}\n{VOTES}\n", encoding="utf-8")
    with pytest.raises(StortingetFetchError, match="too_many_urls"):
        read_url_list(listed, 2)
    many = "\n".join(f"{BASE}sak?sakid={n}" for n in range(1, MAX_URLS + 2))
    listed.write_text(many, encoding="utf-8")
    with pytest.raises(StortingetFetchError, match="too_many_urls"):
        read_url_list(listed, MAX_URLS + 50)


def test_an_empty_list_is_refused(tmp_path: Path) -> None:
    listed = tmp_path / "urls.txt"
    listed.write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(StortingetFetchError, match="no_urls"):
        read_url_list(listed, 10)


def test_run_fetch_refuses_a_bad_url_before_any_request(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    with pytest.raises(StortingetFetchError, match="url_not_allowed"):
        _run([INNST, f"{BASE}sak?sakid=0"], _out(tmp_path), _Clock())
    assert _requested(httpx_mock) == []


def test_the_output_directory_follows_the_owner_only_rules(tmp_path: Path) -> None:
    with pytest.raises(StortingetFetchError, match="out_not_absolute"):
        prepare_out(Path("relative"))
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(StortingetFetchError, match="out_inside_git"):
        prepare_out(tmp_path / "repo" / "out")
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    with pytest.raises(StortingetFetchError, match="out_not_private"):
        prepare_out(shared)


def test_a_fetched_body_is_stored_owner_only_under_its_digest(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock())
    record = run.records[0]
    digest = hashlib.sha256(XML).hexdigest()
    assert (record.outcome, record.status, record.sha256, record.size) == (
        FetchOutcome.FETCHED,
        200,
        digest,
        len(XML),
    )
    saved = out / f"{digest}.xml"
    assert saved.read_bytes() == XML
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert all_fetched(run)


def test_the_run_record_holds_only_url_status_digest_size_and_time(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock())
    (written,) = out.glob("stortinget-fetch-run-*.json")
    stored = json.loads(written.read_text(encoding="utf-8"))
    assert FetchRun.model_validate(stored) == run
    assert set(stored["records"][0]) == {
        "url",
        "outcome",
        "status",
        "sha256",
        "size",
        "retrieved_at",
    }
    assert stored["user_agent"] == USER_AGENT
    assert b"publikasjon xmlns" not in written.read_bytes()


def test_every_request_names_the_shared_client(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=CASE, content=XML)
    _run([CASE], _out(tmp_path), _Clock())
    requests = httpx_mock.get_requests()
    assert {request.headers["User-Agent"] for request in requests} == {USER_AGENT}
    assert {request.headers["Accept-Encoding"] for request in requests} == {"identity"}


def test_requests_are_spaced_by_the_two_second_floor(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    httpx_mock.add_response(url=CASE, content=XML + b" ")
    clock = _Clock()
    run = _run([INNST, CASE], _out(tmp_path), clock)
    assert clock.slept == [2.0, 2.0]
    assert run.delay_seconds == 2.0


def test_a_longer_crawl_delay_in_robots_wins_over_the_floor(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    _robots(httpx_mock, "User-agent: *\nCrawl-delay: 7\n")
    httpx_mock.add_response(url=INNST, content=XML)
    clock = _Clock()
    run = _run([INNST], _out(tmp_path), clock)
    assert clock.slept == [7.0]
    assert run.delay_seconds == 7.0


def test_robots_is_read_once_and_a_disallowed_url_is_never_requested(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    _robots(httpx_mock, "User-agent: *\nDisallow: /eksport/voteringer\n")
    httpx_mock.add_response(url=CASE, content=XML)
    out = _out(tmp_path)
    run = _run([VOTES, CASE], out, _Clock())
    assert [record.outcome for record in run.records] == [
        FetchOutcome.ROBOTS_DISALLOWED,
        FetchOutcome.FETCHED,
    ]
    assert _requested(httpx_mock) == [ROBOTS, CASE]
    text = b"User-agent: *\nDisallow: /eksport/voteringer\n"
    assert run.robots.sha256 == hashlib.sha256(text).hexdigest()
    assert (out / f"robots-{run.robots.sha256}.txt").read_bytes() == text


def test_a_missing_robots_publishes_no_rules(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=CASE, content=XML)
    run = _run([CASE], _out(tmp_path), _Clock())
    assert (run.robots.status, run.robots.sha256, run.robots.published) == (404, None, False)
    assert run.records[0].outcome is FetchOutcome.FETCHED


@pytest.mark.parametrize("status", [403, 429])
def test_a_refused_robots_stops_the_run(httpx_mock: HTTPXMock, tmp_path: Path, status: int) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=status)
    with pytest.raises(StortingetFetchError, match="robots_refused"):
        _run([CASE], _out(tmp_path), _Clock())
    assert _requested(httpx_mock) == [ROBOTS]


@pytest.mark.parametrize("status", [301, 503])
def test_robots_that_redirects_or_fails_refuses_the_run(
    httpx_mock: HTTPXMock, tmp_path: Path, status: int
) -> None:
    httpx_mock.add_response(
        url=ROBOTS, status_code=status, headers={"Location": "https://data.stortinget.no/r.txt"}
    )
    with pytest.raises(StortingetFetchError, match="robots_unreadable"):
        _run([CASE], _out(tmp_path), _Clock())
    assert _requested(httpx_mock) == [ROBOTS]


def test_robots_that_cannot_be_reached_refuses_the_run(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    httpx_mock.add_exception(httpx.ConnectError("down"), url=ROBOTS)
    with pytest.raises(StortingetFetchError, match="robots_unreadable"):
        _run([CASE], _out(tmp_path), _Clock())


@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_stops_the_run_without_retry(
    httpx_mock: HTTPXMock, tmp_path: Path, status: int
) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, status_code=status)
    run = _run([INNST, CASE, VOTES], _out(tmp_path), _Clock())
    assert [record.outcome for record in run.records] == [
        FetchOutcome.STOPPED_BY_SERVER,
        FetchOutcome.NOT_ATTEMPTED,
        FetchOutcome.NOT_ATTEMPTED,
    ]
    assert run.records[0].status == status
    assert _requested(httpx_mock) == [ROBOTS, INNST]
    assert not all_fetched(run)


def test_a_redirect_is_recorded_and_not_followed(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, status_code=302, headers={"Location": CASE})
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock())
    assert (run.records[0].outcome, run.records[0].status) == (
        FetchOutcome.REDIRECT_NOT_FOLLOWED,
        302,
    )
    assert _requested(httpx_mock) == [ROBOTS, INNST]
    assert list(out.glob("*.xml")) == []


def test_another_status_is_recorded_and_the_run_goes_on(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, status_code=404)
    httpx_mock.add_response(url=CASE, content=XML)
    run = _run([INNST, CASE], _out(tmp_path), _Clock())
    assert [record.outcome for record in run.records] == [
        FetchOutcome.HTTP_STATUS,
        FetchOutcome.FETCHED,
    ]


def test_a_body_over_the_cap_is_never_stored(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock(), max_bytes=len(XML) - 1)
    assert run.records[0].outcome is FetchOutcome.TOO_LARGE
    assert run.records[0].sha256 is None
    assert list(out.glob("*.xml")) == []


def test_a_content_coded_body_is_never_stored(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML, headers={"Content-Encoding": "br"})
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock())
    assert run.records[0].outcome is FetchOutcome.CONTENT_ENCODED
    assert list(out.glob("*.xml")) == []


@pytest.mark.parametrize(
    "body",
    [
        b"<publikasjon>",
        b"not xml at all",
        b"<!DOCTYPE p [<!ENTITY x 'y'>]><p>&x;</p>",
        b'<!DOCTYPE p SYSTEM "http://example.invalid/p.dtd"><p/>',
        b"<p>&undefined;</p>",
        '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE p><p/>'.encode("utf-16"),
        b"",
    ],
)
def test_a_body_that_is_not_safe_well_formed_xml_is_refused(
    httpx_mock: HTTPXMock, tmp_path: Path, body: bytes
) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=body)
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock())
    assert run.records[0].outcome is FetchOutcome.NOT_WELL_FORMED_XML
    assert run.records[0].sha256 is None
    assert list(out.glob("*.xml")) == []


def test_a_transport_error_is_recorded(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_exception(httpx.ReadTimeout("slow"), url=INNST)
    run = _run([INNST], _out(tmp_path), _Clock())
    assert run.records[0].outcome is FetchOutcome.TRANSPORT_ERROR


def test_the_same_body_twice_is_stored_once(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=CASE, content=XML)
    httpx_mock.add_response(url=VOTES, content=XML)
    out = _out(tmp_path)
    run = _run([CASE, VOTES], out, _Clock())
    assert run.records[0].sha256 == run.records[1].sha256
    assert len(list(out.glob("*.xml"))) == 1


def _list(tmp_path: Path, *urls: str) -> Path:
    path = tmp_path / "urls.txt"
    path.write_text("\n".join(urls) + "\n", encoding="utf-8")
    return path


def _instant() -> FetchSettings:
    clock = _Clock()
    return FetchSettings(clock=FetchClock(now=clock.now, monotonic=lambda: 0.0, sleep=clock.sleep))


def test_the_command_is_registered_on_ops() -> None:
    result = CliRunner().invoke(app, ["ops", "stortinget-fetch", "--help"])
    assert result.exit_code == 0
    for option in ("--urls", "--out", "--max"):
        assert option_help(app, ["ops", "stortinget-fetch"], option)


def test_the_command_refuses_a_bad_list_with_exit_1(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    argv = ["ops", "stortinget-fetch", "--urls", str(_list(tmp_path, f"{CASE}&x=1"))]
    result = CliRunner().invoke(app, [*argv, "--out", str(tmp_path / "s")])
    assert result.exit_code == 1
    assert "refused: url_not_allowed" in result.output
    assert _requested(httpx_mock) == []


def test_the_command_refuses_a_relative_out_with_exit_1(tmp_path: Path) -> None:
    argv = ["ops", "stortinget-fetch", "--urls", str(_list(tmp_path, CASE)), "--out", "rel"]
    result = CliRunner().invoke(app, argv)
    assert result.exit_code == 1
    assert "refused: out_not_absolute" in result.output


def test_the_report_names_url_status_digest_and_file(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    httpx_mock.add_response(url=CASE, status_code=429)
    out = tmp_path / "s"
    report, complete = fetch_impl(_list(tmp_path, INNST, CASE, VOTES), out, 10, _instant())
    digest = hashlib.sha256(XML).hexdigest()
    assert not complete
    assert f"fetched {INNST} status 200" in report
    assert str(out / f"{digest}.xml") in report
    assert f"stopped_by_server {CASE} status 429" in report
    assert f"not_attempted {VOTES} status -" in report
    assert "fetched 1 of 3" in report
    assert "spacing 2s" in report
    assert "publikasjon xmlns" not in report


def test_a_body_exactly_at_the_cap_is_stored(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, content=XML)
    out = _out(tmp_path)
    run = _run([INNST], out, _Clock(), max_bytes=len(XML))
    digest = hashlib.sha256(XML).hexdigest()
    assert (run.records[0].outcome, run.records[0].size, run.records[0].sha256) == (
        FetchOutcome.FETCHED,
        len(XML),
        digest,
    )
    assert (out / f"{digest}.xml").read_bytes() == XML


def test_a_partial_download_is_not_stored_and_next_url_is_attempted(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    class InterruptedStream(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield b"<partial>"
            raise httpx.ReadError("connection lost")

    _robots(httpx_mock)
    httpx_mock.add_response(url=INNST, stream=InterruptedStream())
    httpx_mock.add_response(url=CASE, content=XML)
    out = _out(tmp_path)
    run = _run([INNST, CASE], out, _Clock())
    assert [record.outcome for record in run.records] == [
        FetchOutcome.TRANSPORT_ERROR,
        FetchOutcome.FETCHED,
    ]
    assert run.records[0].sha256 is None
    assert _requested(httpx_mock) == [ROBOTS, INNST, CASE]
    assert [path.read_bytes() for path in out.glob("*.xml")] == [XML]
