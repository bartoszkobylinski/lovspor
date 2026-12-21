"""Fetch an owner-named list of data.stortinget.no XML documents, politely (#1373).

The same policy model as :mod:`lovspor.regjeringen_fetch.fetch`, for the
official Stortinget open-data API (terms: NLOD, Stortinget named as source;
at most 100 calls a minute, 429 beyond):

- **Only listed URLs, only the grammar.** One Innst. L publication, one
  Lovvedtak publication (``vedtak-…``, which an Innst. L's link reads), the
  Innst. listing of one session, one case or one case's votes, each over
  HTTPS on ``data.stortinget.no`` with its query exactly as written. Anything
  else refuses the whole list before a request is made. Nothing is discovered.
- **robots.txt read live, once per run**, and obeyed. A 403 or 429 stops the
  run, as does a redirect or any answer that is neither a readable 200 nor
  another 4xx (which means no rules are published).
- **Spaced requests.** At least ``floor_seconds`` (2 s) between requests, longer
  if robots.txt asks for a longer ``Crawl-delay``. Well under the API's limit.
- **Stop on refusal.** A 403 or 429 ends the run without retry; later URLs are
  recorded as not attempted.
- **No redirect is followed**, a body over ``max_bytes`` or with a content
  coding is never stored, and a body that is not well-formed XML without a
  DOCTYPE (read with :func:`safe_parser`) is refused. Nothing is extracted.

Bodies land owner-only as ``{sha256}.xml``, byte for byte as served, outside
every Git checkout, beside a run record of URL, status, digest, size and time.
"""

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from lxml import etree

from lovspor.errors import RegjeringenFetchError, StortingetFetchError
from lovspor.observatory.fetch import CaptureSettings, RateLimiter
from lovspor.observatory.robots import RobotsPolicy
from lovspor.parsing.xml_normalizer import safe_parser
from lovspor.regjeringen_fetch import fetch as regjeringen
from lovspor.regjeringen_fetch.fetch import USER_AGENT, FetchClock
from lovspor.stortinget_fetch.models import (
    FetchOutcome,
    FetchRecord,
    FetchRun,
    RobotsRecord,
    run_file_name,
)

HOST = "data.stortinget.no"
ROBOTS_URL = f"https://{HOST}/robots.txt"
MAX_URLS = 200
DEFAULT_MAX_BYTES = 16 * 1024 * 1024
ROBOTS_MAX_BYTES = 512 * 1024
FLOOR_SECONDS = 2.0
_EXPORT = r"https://data\.stortinget\.no/eksport/"
_PUBLICATION = re.compile(
    _EXPORT
    + r"publikasjon\?publikasjonid=(inns|vedtak)-([0-9]{4})([0-9]{2})-([0-9]{3}|[1-9][0-9]{3})(l?)"
)
#: The family suffix each publication kind carries: an Innst. L's ``l``, none on a Lovvedtak.
_SUFFIXES = {"inns": "l", "vedtak": ""}
_LISTING = re.compile(
    _EXPORT + r"publikasjoner\?publikasjontype=innstilling&sesjonid=([0-9]{4})-([0-9]{4})"
)
_CASE = re.compile(_EXPORT + r"(?:sak|voteringer)\?sakid=[1-9][0-9]{0,9}")
_STOP_STATUSES = frozenset({403, 429})


@dataclass(frozen=True)
class FetchSettings:
    """The fetcher's own limits. The floor is a minimum, never a target."""

    max_bytes: int = DEFAULT_MAX_BYTES
    floor_seconds: float = FLOOR_SECONDS
    timeout_seconds: float = 30.0
    clock: FetchClock = field(default_factory=FetchClock)


@dataclass(frozen=True)
class _Reply:
    """One response, read once: the body only for an uncoded 200 within the cap."""

    status: int
    body: bytes | None
    coded: bool


@dataclass
class _Session:
    """One run's moving parts, so helpers stay under four parameters."""

    client: httpx.Client
    out: Path
    settings: FetchSettings
    limiter: RateLimiter
    delay: float = 0.0


def check_url(url: str) -> str:
    """``url`` if it is one of the five allowed data.stortinget.no exports.

    Raises:
        StortingetFetchError: ``url_not_allowed`` for anything else.
    """
    publication = _PUBLICATION.fullmatch(url)
    listing = _LISTING.fullmatch(url)
    if publication is not None:
        kind, first, last, number, suffix = publication.groups()
        session = int(last) == (int(first) + 1) % 100 and int(number) > 0
        allowed = session and suffix == _SUFFIXES[kind]
    elif listing is not None:
        first, last = (int(group) for group in listing.groups())
        allowed = last == first + 1
    else:
        allowed = _CASE.fullmatch(url) is not None
    if not allowed:
        raise StortingetFetchError("url_not_allowed", url)
    return url


def read_url_list(path: Path, limit: int) -> tuple[str, ...]:
    """The listed URLs in order, without blanks, ``#`` comments or repeats.

    Raises:
        StortingetFetchError: a URL is outside the grammar, or the list is empty or too long.
    """
    urls: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and line not in urls:
            urls.append(check_url(line))
    if not urls:
        raise StortingetFetchError("no_urls", str(path))
    if len(urls) > min(limit, MAX_URLS):
        raise StortingetFetchError("too_many_urls", f"{len(urls)} > {min(limit, MAX_URLS)}")
    return tuple(urls)


def prepare_out(out: Path) -> Path:
    """An owner-only directory outside every Git checkout, by the regjeringen rules.

    Raises:
        StortingetFetchError: the path is relative, inside a checkout, or readable by others.
    """
    try:
        return regjeringen.prepare_out(out)
    except RegjeringenFetchError as error:
        raise StortingetFetchError(error.reason, error.detail) from error


def run_fetch(
    client: httpx.Client, urls: tuple[str, ...], out: Path, settings: FetchSettings
) -> FetchRun:
    """Fetch ``urls`` into ``out`` under the rules above and write the run record.

    Raises:
        StortingetFetchError: a URL is outside the grammar, or robots.txt was
            refused or unreadable; nothing listed was fetched.
    """
    for url in urls:
        check_url(url)
    capture = CaptureSettings(monotonic=settings.clock.monotonic, sleep=settings.clock.sleep)
    session = _Session(client, out, settings, RateLimiter(capture))
    started_at = settings.clock.now()
    robots, policy = _read_robots(session)
    session.delay = max(settings.floor_seconds, policy.crawl_delay(USER_AGENT) or 0.0)
    run = FetchRun(
        user_agent=USER_AGENT,
        started_at=started_at,
        robots=robots,
        delay_seconds=session.delay,
        records=_fetch_all(session, urls, policy),
    )
    _write_private(out / run_file_name(started_at), run.model_dump_json(indent=2).encode())
    return run


def _read_robots(session: _Session) -> tuple[RobotsRecord, RobotsPolicy]:
    """robots.txt, once, following no redirect.

    Raises:
        StortingetFetchError: ``robots_refused`` on 403/429, ``robots_unreadable``
            on anything that is neither a readable 200 nor another 4xx.
    """
    session.limiter.wait(HOST, session.settings.floor_seconds)
    retrieved_at = session.settings.clock.now()
    try:
        reply = _exchange(session, ROBOTS_URL, ROBOTS_MAX_BYTES)
    except httpx.HTTPError as error:
        raise StortingetFetchError("robots_unreadable", type(error).__name__) from error
    record = RobotsRecord(
        url=ROBOTS_URL, status=reply.status, published=False, retrieved_at=retrieved_at
    )
    return _robots_answer(session, record, reply)


def _robots_answer(
    session: _Session, record: RobotsRecord, reply: _Reply
) -> tuple[RobotsRecord, RobotsPolicy]:
    status = reply.status
    if status in _STOP_STATUSES:
        raise StortingetFetchError("robots_refused", str(status))
    if httpx.codes.is_client_error(status):
        return record, RobotsPolicy.parse([])
    if status != httpx.codes.OK or reply.coded or reply.body is None:
        raise StortingetFetchError("robots_unreadable", str(status))
    try:
        lines = reply.body.decode().splitlines()
    except UnicodeDecodeError as error:
        raise StortingetFetchError("robots_unreadable", "undecodable") from error
    digest = hashlib.sha256(reply.body).hexdigest()
    _store_once(session.out / f"robots-{digest}.txt", reply.body)
    stored = {"published": True, "sha256": digest, "size": len(reply.body)}
    return record.model_copy(update=stored), RobotsPolicy.parse(lines)


def _fetch_all(
    session: _Session, urls: tuple[str, ...], policy: RobotsPolicy
) -> tuple[FetchRecord, ...]:
    records: list[FetchRecord] = []
    stopped = False
    for url in urls:
        if stopped:
            records.append(_record(session, url, FetchOutcome.NOT_ATTEMPTED))
        elif not policy.allows(USER_AGENT, url):
            records.append(_record(session, url, FetchOutcome.ROBOTS_DISALLOWED))
        else:
            records.append(_fetch_one(session, url))
            stopped = records[-1].outcome is FetchOutcome.STOPPED_BY_SERVER
    return tuple(records)


def _fetch_one(session: _Session, url: str) -> FetchRecord:
    session.limiter.wait(HOST, session.delay)
    base = _record(session, url, FetchOutcome.TRANSPORT_ERROR)
    try:
        reply = _exchange(session, url, session.settings.max_bytes)
    except httpx.HTTPError:
        return base
    with_status = base.model_copy(update={"status": reply.status})
    outcome = _outcome(reply)
    if outcome is not FetchOutcome.FETCHED or reply.body is None:
        return with_status.model_copy(update={"outcome": outcome})
    digest = hashlib.sha256(reply.body).hexdigest()
    _store_once(session.out / f"{digest}.xml", reply.body)
    stored = {"outcome": outcome, "sha256": digest, "size": len(reply.body)}
    return with_status.model_copy(update=stored)


def _outcome(reply: _Reply) -> FetchOutcome:
    """What one answer means; ``fetched`` only for a storable well-formed XML body."""
    if httpx.codes.is_redirect(reply.status):
        return FetchOutcome.REDIRECT_NOT_FOLLOWED
    if reply.status in _STOP_STATUSES:
        return FetchOutcome.STOPPED_BY_SERVER
    if reply.status != httpx.codes.OK:
        return FetchOutcome.HTTP_STATUS
    return _body_outcome(reply)


def _body_outcome(reply: _Reply) -> FetchOutcome:
    if reply.coded:
        return FetchOutcome.CONTENT_ENCODED
    if reply.body is None:
        return FetchOutcome.TOO_LARGE
    if not well_formed_xml(reply.body):
        return FetchOutcome.NOT_WELL_FORMED_XML
    return FetchOutcome.FETCHED


def well_formed_xml(body: bytes) -> bool:
    """Whether ``body`` parses with the hardened parser and declares no DOCTYPE.

    The byte check sees only ASCII-compatible encodings; a UTF-16 document
    carries its DOCTYPE past it, so the parsed tree is asked too.
    """
    if b"<!DOCTYPE" in body.upper():
        return False
    try:
        root = etree.fromstring(body, parser=safe_parser())
    except etree.XMLSyntaxError:
        return False
    return root.getroottree().docinfo.internalDTD is None


def _exchange(session: _Session, url: str, max_bytes: int) -> _Reply:
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    timeout = session.settings.timeout_seconds
    with session.client.stream(
        "GET", url, headers=headers, timeout=timeout, follow_redirects=False
    ) as response:
        status = response.status_code
        coded = response.headers.get("Content-Encoding", "identity") != "identity"
        readable = status == httpx.codes.OK and not coded
        body = _bounded_body(response, max_bytes) if readable else None
        return _Reply(status, body, coded)


def _bounded_body(response: httpx.Response, max_bytes: int) -> bytes | None:
    """The uncoded body as it arrived, or ``None`` once it passes ``max_bytes``."""
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_raw():
        size += len(chunk)
        if size > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _store_once(path: Path, body: bytes) -> None:
    """Write once: the name is the digest, so an existing file already holds these bytes."""
    if not path.exists():
        _write_private(path, body)


def _write_private(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)


def _record(session: _Session, url: str, outcome: FetchOutcome) -> FetchRecord:
    return FetchRecord(url=url, outcome=outcome, retrieved_at=session.settings.clock.now())
