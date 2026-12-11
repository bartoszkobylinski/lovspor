"""The last fully observed release, kept apart from ordinary retention (#1262).

Retention keeps R, D and the marker's ``active`` and ``previous``. A release
built without the probe credential still succeeds, with its hosted facts
``unobserved``; two such releases in a row used to leave nothing but degraded
releases to roll back to (the droplet, 2026-12-10).

``<releases>/LAST_OBSERVED`` names the release most recently made live whose
hosted facts are all observed, read from its own ``site/site-facts.json``.
It is written by atomic rename after the marker, by the commit, by the
reconcile that writes the marker and by prune, and only ever for a fully
observed release: a degraded one never replaces it. Prune never removes the
release it names. A record that cannot be read stops prune, which then cannot
know what to keep.
"""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from lovspor.atomic_io import atomic_write_bytes
from lovspor.publish.companion import companion_json_bytes
from lovspor.release.envelope import SITE_DIR, Marker, is_release_id, release_dir
from lovspor.release.errors import IncompleteEnvelopeError
from lovspor.site.build import FACTS_NAME

OBSERVED_NAME = "LAST_OBSERVED"


class ObservedRecord(BaseModel):
    """``LAST_OBSERVED``: one release id, never a path."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    release: str

    @field_validator("release")
    @classmethod
    def _release_id_only(cls, value: str) -> str:
        if not is_release_id(value):
            raise ValueError(f"not a release id: {value!r}")
        return value


def fully_observed(release_root: Path) -> bool:
    """At least one hosted fact, and none of them ``unobserved``.

    Anything the release cannot show — no facts file, an unreadable one, no
    hosted fact — is not fully observed.
    """
    try:
        document = json.loads((release_root / SITE_DIR / FACTS_NAME).read_bytes())
    except (OSError, ValueError):
        return False
    facts = document.get("facts") if isinstance(document, dict) else None
    if not isinstance(facts, list) or not all(isinstance(fact, dict) for fact in facts):
        return False
    hosted = [fact for fact in facts if fact.get("kind") == "hosted"]
    return bool(hosted) and all(fact.get("unobserved") is None for fact in hosted)


def read_last_observed(releases: Path) -> str | None:
    """The recorded release, ``None`` when none was ever recorded."""
    path = releases / OBSERVED_NAME
    if not path.exists():
        return None
    try:
        return ObservedRecord.model_validate_json(path.read_bytes()).release
    except (OSError, ValidationError) as error:
        raise IncompleteEnvelopeError(f"{path} is not a {OBSERVED_NAME} record: {error}") from error


def note_observed(releases: Path, content_id: str) -> None:
    """Record ``content_id`` if it is fully observed; leave the record alone otherwise."""
    if fully_observed(release_dir(releases, content_id)):
        record = ObservedRecord(release=content_id)
        atomic_write_bytes(releases / OBSERVED_NAME, companion_json_bytes(record.model_dump()))


def note_live(releases: Path, marker: Marker) -> None:
    """After a marker write: record the active release if it is fully observed.

    With no record yet — a host that ran before #1262 — the previous release is
    offered first, so an observed release replaced by a degraded one is still
    recorded. The record's presence is checked, not its contents: the switch is
    done, and a damaged record is prune's refusal to report, not the commit's.
    """
    if marker.previous is not None and not (releases / OBSERVED_NAME).exists():
        note_observed(releases, marker.previous)
    note_observed(releases, marker.active)
