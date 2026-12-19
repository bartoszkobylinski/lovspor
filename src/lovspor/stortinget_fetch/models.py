"""What one data.stortinget.no fetch run did, URL by URL (#1373).

A record names a URL, its status, the stored body's digest and size, and the
time it was requested: never anything the body says.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class FetchOutcome(StrEnum):
    """Every way one listed URL can end. Only ``fetched`` stores a body."""

    FETCHED = "fetched"
    ROBOTS_DISALLOWED = "robots_disallowed"
    REDIRECT_NOT_FOLLOWED = "redirect_not_followed"
    STOPPED_BY_SERVER = "stopped_by_server"
    NOT_ATTEMPTED = "not_attempted"
    HTTP_STATUS = "http_status"
    TOO_LARGE = "too_large"
    CONTENT_ENCODED = "content_encoded"
    NOT_WELL_FORMED_XML = "not_well_formed_xml"
    TRANSPORT_ERROR = "transport_error"


class FetchRecord(BaseModel):
    """One listed URL: what was asked, when, and what was stored."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    outcome: FetchOutcome
    retrieved_at: AwareDatetime
    status: int | None = None
    sha256: Digest | None = None
    size: int | None = None


class RobotsRecord(BaseModel):
    """The robots.txt the run obeyed; a digest only when one was published."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    status: int
    published: bool
    retrieved_at: AwareDatetime
    sha256: Digest | None = None
    size: int | None = None


class FetchRun(BaseModel):
    """The whole run: the robots.txt it obeyed and every listed URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    record_type: Literal["stortinget_fetch_run"] = "stortinget_fetch_run"
    user_agent: str
    started_at: AwareDatetime
    robots: RobotsRecord
    delay_seconds: float
    records: tuple[FetchRecord, ...]


def all_fetched(run: FetchRun) -> bool:
    """Whether every listed URL produced a stored body."""
    return all(record.outcome is FetchOutcome.FETCHED for record in run.records)


def run_file_name(started_at: datetime) -> str:
    """The run record's file name: sortable, and unique per second of start."""
    return f"stortinget-fetch-run-{started_at.strftime('%Y%m%dT%H%M%S%z')}.json"
