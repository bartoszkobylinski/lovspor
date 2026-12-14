"""The last fully observed release, kept apart from ordinary retention (#1262).

Retention keeps R, D and the marker's ``active`` and ``previous``. A release
built without a working probe credential still succeeds, with its hosted facts
``unobserved``; two such releases in a row used to leave nothing but degraded
releases to roll back to (the droplet, 2026-12-10).

``<releases>/LAST_OBSERVED`` names the release most recently made live whose
hosted facts are all observed, read from its own ``site/site-facts.json``.
After every marker write — the commit, the reconcile that writes the marker —
and in prune, the marker's ``previous`` and then its ``active`` are offered,
so the newer of the two wins and a release that went live in a run killed
before its record was written is still recorded once it is ``previous``. Only
a fully observed release is ever written: a degraded one never replaces the
record, and an unreadable record is never overwritten. Prune reads the record
before anything else and stops, removing nothing, when it cannot.
"""

import json
import sys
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


def _hosted_facts(release_root: Path) -> list[dict[str, object]] | None:
    """The release's hosted facts, ``None`` when its facts file cannot show them."""
    try:
        document = json.loads((release_root / SITE_DIR / FACTS_NAME).read_bytes())
    except (OSError, ValueError):
        return None
    facts = document.get("facts") if isinstance(document, dict) else None
    if not isinstance(facts, list) or not all(isinstance(fact, dict) for fact in facts):
        return None
    return [fact for fact in facts if fact.get("kind") == "hosted"]


def _gap(fact: dict[str, object]) -> str:
    unobserved = fact.get("unobserved")
    reason = unobserved.get("reason") if isinstance(unobserved, dict) else None
    return f"{fact.get('field')}: unobserved ({reason})"


def observation_gaps(release_root: Path) -> tuple[str, ...]:
    """Why the release is not fully observed; empty when it is.

    Fail closed: no facts file, an unreadable one or no hosted fact is a gap.
    """
    hosted = _hosted_facts(release_root)
    if hosted is None:
        return (f"{SITE_DIR}/{FACTS_NAME} is absent or unreadable",)
    if not hosted:
        return (f"{SITE_DIR}/{FACTS_NAME} records no hosted fact",)
    return tuple(sorted({_gap(fact) for fact in hosted if fact.get("unobserved") is not None}))


def fully_observed(release_root: Path) -> bool:
    return not observation_gaps(release_root)


def read_last_observed(releases: Path) -> str | None:
    """The recorded release, ``None`` when none was ever recorded."""
    path = releases / OBSERVED_NAME
    try:
        return ObservedRecord.model_validate_json(path.read_bytes()).release
    except FileNotFoundError:
        if path.is_symlink():  # dangling: not "never recorded"
            raise IncompleteEnvelopeError(f"{path} is a dangling symlink") from None
        return None
    except (OSError, ValidationError) as error:
        raise IncompleteEnvelopeError(f"{path} is not a {OBSERVED_NAME} record: {error}") from error


def note_observed(releases: Path, content_id: str) -> None:
    """Record ``content_id`` if it is fully observed; leave the record alone otherwise."""
    if fully_observed(release_dir(releases, content_id)):
        record = ObservedRecord(release=content_id)
        atomic_write_bytes(releases / OBSERVED_NAME, companion_json_bytes(record.model_dump()))


def note_live(releases: Path, marker: Marker, prior: Marker | None = None) -> None:
    """Offer the releases ``marker`` names, oldest first; an unreadable record stays.

    ``prior`` is the marker this one replaced. With no record yet — a host that
    ran before #1262 — its ``previous`` is offered first: the one release live
    before that neither marker's ``active`` names.
    """
    try:
        recorded = read_last_observed(releases)
    except IncompleteEnvelopeError:
        return
    offered = [marker.previous, marker.active]
    if recorded is None and prior is not None:
        offered.insert(0, prior.previous)
    for content_id in offered:
        if content_id is not None:
            note_observed(releases, content_id)


def note_switched(releases: Path, marker: Marker, prior: Marker | None) -> None:
    """:func:`note_live` after a switch that has already happened.

    The release is live and the marker names it, so a failed record write is not
    a failed switch: prune, which runs next under the transaction lock, offers
    the same releases again and fails loudly if it cannot write either.
    """
    try:
        note_live(releases, marker, prior)
    except OSError as error:
        print(f"{OBSERVED_NAME} not written after the switch: {error}", file=sys.stderr)
