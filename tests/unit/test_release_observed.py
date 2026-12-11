"""The last fully observed release survives ordinary retention (#1262).

Retention keeps R, D and the marker's ``active`` and ``previous``. Two
degraded releases in a row used to drop the last release whose hosted facts
were all observed, leaving only degraded ones to roll back to (observed on the
droplet 2026-12-10: ``048bf829`` pruned behind ``5cb26f1b``). The last release
made live with every hosted fact observed is now recorded in
``<releases>/LAST_OBSERVED`` and prune never removes it.

Four real envelopes over one corpus, so URL continuity holds between any two:
O1 and O2 fully observed, D1 and D2 built without the probe credential — step
(b) ``unobserved, probe_credential_missing``, three hosted facts unobserved,
exactly the droplet's degraded release.
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.release.control import commit_release, rollback
from lovspor.release.envelope import is_complete, read_marker
from lovspor.release.errors import IncompleteEnvelopeError, UnreconciledError
from lovspor.release.observed import (
    OBSERVED_NAME,
    fully_observed,
    note_observed,
    read_last_observed,
)
from lovspor.release.reconcile import prune, reconcile
from lovspor.site.capabilities import CapabilityDocument, Checkout
from tests.unit.control_host import Host, make_host
from tests.unit.release_fixtures import World, build, make_world, observation_for, observer
from tests.unit.site_fixtures import document_for, unobserved_authenticated


class Releases(NamedTuple):
    root: Path
    o1: str
    d1: str
    d2: str
    o2: str


def _degraded(observed_at: str) -> Callable[[Checkout], CapabilityDocument]:
    """The observation a build without the probe credential records."""

    def observe(checkout: Checkout) -> CapabilityDocument:
        observation = observation_for(checkout, observed_at)
        missing = unobserved_authenticated("probe_credential_missing")
        observation["transport"]["authenticated"] = missing["transport"]["authenticated"]
        return CapabilityDocument.model_validate(
            document_for(observation, checkout.model_dump(mode="json"))
        )

    return observe


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return make_world(tmp_path_factory.mktemp("world"))


@pytest.fixture(scope="module")
def releases(world: World, tmp_path_factory: pytest.TempPathFactory) -> Releases:
    root = tmp_path_factory.mktemp("source") / "releases"
    o1 = build(world, root, observe=observer("2026-01-01T00:00:00Z")).release_content_id
    d1 = build(world, root, observe=_degraded("2026-01-02T00:00:00Z")).release_content_id
    d2 = build(world, root, observe=_degraded("2026-01-03T00:00:00Z")).release_content_id
    o2 = build(world, root, observe=observer("2026-01-04T00:00:00Z")).release_content_id
    assert len({o1, d1, d2, o2}) == 4
    return Releases(root, o1, d1, d2, o2)


@pytest.fixture
def host(releases: Releases, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    return make_host((releases.root, releases.o1, releases.o2), tmp_path, monkeypatch)


def _publish(host: Host, releases: Releases, content_id: str) -> tuple[str, ...]:
    """What `publish-release.sh` does: the build lands the envelope, commit, then prune.

    The four envelopes exist up front, so an earlier prune removed this one if it
    had not been live yet; it is landed again, as the build would.
    """
    _land(host, releases.root, content_id)
    commit_release(host.plane, content_id)
    return prune(host.plane).retained


def _land(host: Host, source: Path, content_id: str) -> None:
    target = host.releases / content_id
    if not target.exists():
        shutil.copytree(source / content_id, target)


def _facts(release: Path) -> Path:
    return release / "site" / "site-facts.json"


class TestFullyObserved:
    def test_every_hosted_fact_observed_is_fully_observed(
        self, host: Host, releases: Releases
    ) -> None:
        assert fully_observed(host.releases / releases.o1)
        assert fully_observed(host.releases / releases.o2)

    def test_a_build_without_the_probe_credential_is_not(
        self, host: Host, releases: Releases
    ) -> None:
        facts = json.loads(_facts(host.releases / releases.d1).read_text(encoding="utf-8"))
        unobserved = [fact for fact in facts["facts"] if fact["unobserved"] is not None]

        assert {fact["unobserved"]["reason"] for fact in unobserved} == {"probe_credential_missing"}
        assert not fully_observed(host.releases / releases.d1)

    @pytest.mark.parametrize(
        "content",
        [
            None,
            b"{not json",
            b"[]",
            b'{"facts": "none"}',
            b'{"facts": []}',
            b'{"facts": [{"kind": "code", "unobserved": null}]}',
            b'{"facts": ["hosted"]}',
        ],
        ids=[
            "absent",
            "malformed",
            "not-an-object",
            "facts-not-a-list",
            "no-facts",
            "no-hosted-fact",
            "fact-not-an-object",
        ],
    )
    def test_anything_but_observed_hosted_facts_is_not_fully_observed(
        self, tmp_path: Path, content: bytes | None
    ) -> None:
        """Fail closed: a release that cannot show its observation does not qualify."""
        (tmp_path / "site").mkdir()
        if content is not None:
            _facts(tmp_path).write_bytes(content)

        assert not fully_observed(tmp_path)


class TestConsecutiveReleases:
    def test_observed_releases_in_a_row_keep_only_active_and_previous(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.o1)
        note_observed(host.releases, releases.o1)

        retained = _publish(host, releases, releases.o2)

        assert retained == tuple(sorted((releases.o1, releases.o2)))
        assert read_last_observed(host.releases) == releases.o2
        for gone in (releases.d1, releases.d2):
            assert not (host.releases / gone).exists()

    def test_two_degraded_releases_in_a_row_keep_the_last_observed_one(
        self, host: Host, releases: Releases
    ) -> None:
        """The droplet's 2026-12-10 sequence, one degraded release further.

        Before #1262 the second prune retained only D2 and D1, and O1 — the
        only release whose hosted facts were all observed — was deleted.
        """
        host.make_live(releases.o1)
        _publish(host, releases, releases.d1)

        retained = _publish(host, releases, releases.d2)

        assert retained == tuple(sorted((releases.o1, releases.d1, releases.d2)))
        assert read_marker(host.releases).previous == releases.d1  # type: ignore[union-attr]
        assert read_last_observed(host.releases) == releases.o1
        assert is_complete(host.releases / releases.o1)

    def test_the_next_observed_release_takes_over_and_the_degraded_ones_go(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.o1)
        _publish(host, releases, releases.d1)
        _publish(host, releases, releases.d2)

        retained = _publish(host, releases, releases.o2)

        assert retained == tuple(sorted((releases.d2, releases.o2)))
        assert read_last_observed(host.releases) == releases.o2
        assert not (host.releases / releases.o1).exists()
        assert not (host.releases / releases.d1).exists()

    def test_a_host_that_never_served_an_observed_release_keeps_ordinary_retention(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.d1)

        retained = _publish(host, releases, releases.d2)

        assert retained == tuple(sorted((releases.d1, releases.d2)))
        assert read_last_observed(host.releases) is None
        assert not (host.releases / OBSERVED_NAME).exists()

    def test_the_commit_records_an_observed_release_before_any_prune(
        self, host: Host, releases: Releases
    ) -> None:
        """Commits without a prune between them still cannot lose the observed one."""
        host.make_live(releases.d1)
        commit_release(host.plane, releases.o1)
        commit_release(host.plane, releases.d2)
        commit_release(host.plane, releases.d1)

        retained = prune(host.plane).retained

        assert read_last_observed(host.releases) == releases.o1
        assert retained == tuple(sorted((releases.o1, releases.d1, releases.d2)))


class TestRollback:
    def test_rolling_back_between_degraded_releases_keeps_the_observed_one(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.o1)
        _publish(host, releases, releases.d1)
        _publish(host, releases, releases.d2)

        rollback(host.plane)
        retained = prune(host.plane).retained

        marker = read_marker(host.releases)
        assert marker is not None
        assert (marker.active, marker.previous) == (releases.d1, releases.d2)
        assert retained == tuple(sorted((releases.o1, releases.d1, releases.d2)))
        assert read_last_observed(host.releases) == releases.o1

    def test_rolling_back_to_an_observed_release_records_it(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.o1)
        _publish(host, releases, releases.o2)

        rollback(host.plane)
        prune(host.plane)

        assert read_marker(host.releases).active == releases.o1  # type: ignore[union-attr]
        assert read_last_observed(host.releases) == releases.o1

    def test_the_preserved_release_goes_live_again_through_the_transaction(
        self, host: Host, releases: Releases
    ) -> None:
        """Kept is not enough: it must still be a release the transaction accepts."""
        host.make_live(releases.o1)
        _publish(host, releases, releases.d1)
        _publish(host, releases, releases.d2)

        report = commit_release(host.plane, releases.o1)
        retained = prune(host.plane).retained

        assert (report.active, report.previous) == (releases.o1, releases.d2)
        assert host.running().release_id == releases.o1
        assert retained == tuple(sorted((releases.o1, releases.d2)))


class TestTheRecord:
    def test_prune_records_an_observed_active_release_it_finds_unrecorded(
        self, host: Host, releases: Releases
    ) -> None:
        """A host upgraded to #1262 with an observed release live: the first prune
        records it, so the next degraded releases cannot take it."""
        host.make_live(releases.o1)

        prune(host.plane)

        assert read_last_observed(host.releases) == releases.o1

    def test_a_degraded_release_never_replaces_the_record(
        self, host: Host, releases: Releases
    ) -> None:
        note_observed(host.releases, releases.o1)

        note_observed(host.releases, releases.d1)

        assert read_last_observed(host.releases) == releases.o1

    @pytest.mark.parametrize(
        "content", [b"{not json", b'{"release": "../etc"}', b'{"release": "' + b"a" * 64 + b'\n"}']
    )
    def test_an_unreadable_record_refuses_prune_and_removes_nothing(
        self, host: Host, releases: Releases, content: bytes
    ) -> None:
        """Fail closed: prune cannot know what to keep, so it keeps everything."""
        host.make_live(releases.d2, previous=releases.d1)
        (host.releases / OBSERVED_NAME).write_bytes(content)
        before = host.snapshot()

        with pytest.raises(IncompleteEnvelopeError, match=OBSERVED_NAME):
            prune(host.plane)
        assert host.snapshot() == before

    def test_prune_still_refuses_an_unreconciled_host_first(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.o1)
        host.plane.fragment.write_text(host.fragment_of(releases.o2), encoding="utf-8")
        before = host.snapshot()

        with pytest.raises(UnreconciledError, match="not pruning"):
            prune(host.plane)
        assert host.snapshot() == before

    def test_a_reconcile_that_writes_the_marker_records_an_observed_release(
        self, host: Host, releases: Releases
    ) -> None:
        """Killed after the reload: R = D = O2, M still D1; reconcile writes M = O2."""
        host.make_live(releases.d1)
        host.plane.fragment.write_text(host.fragment_of(releases.o2), encoding="utf-8")
        host.caddy.restart()

        report = reconcile(host.plane)

        assert report.action == "marker_written"
        assert read_last_observed(host.releases) == releases.o2


class TestTheReviewedWindows:
    def test_an_upgraded_host_with_a_degraded_release_live_keeps_the_observed_previous(
        self, host: Host, releases: Releases
    ) -> None:
        """Deployed while D1 is live and O1 its previous, no record yet: the next
        commit moves O1 out of the marker, so it is offered from the marker it replaced."""
        host.make_live(releases.d1, previous=releases.o1)

        retained = _publish(host, releases, releases.d2)

        assert read_last_observed(host.releases) == releases.o1
        assert retained == tuple(sorted((releases.o1, releases.d1, releases.d2)))

    def test_an_unreadable_record_is_not_overwritten_by_an_observed_active_release(
        self, host: Host, releases: Releases
    ) -> None:
        """Prune reads the record before it offers anything: it must not repair the
        record with the active id and then delete what the damaged record named."""
        host.make_live(releases.o1)
        (host.releases / OBSERVED_NAME).write_bytes(b"{not json")
        before = host.snapshot()

        with pytest.raises(IncompleteEnvelopeError, match=OBSERVED_NAME):
            prune(host.plane)
        assert host.snapshot() == before

    def test_a_commit_leaves_an_unreadable_record_for_prune_to_refuse(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.d1)
        (host.releases / OBSERVED_NAME).write_bytes(b"{not json")

        commit_release(host.plane, releases.o2)

        assert (host.releases / OBSERVED_NAME).read_bytes() == b"{not json"
        with pytest.raises(IncompleteEnvelopeError, match=OBSERVED_NAME):
            prune(host.plane)

    def test_a_failed_record_write_after_the_switch_is_not_a_failed_commit(
        self,
        host: Host,
        releases: Releases,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The release is live and marked; prune, next, writes the record."""
        host.make_live(releases.d1)

        def full_disk(path: Path, data: bytes, **_: object) -> None:
            raise OSError(28, "No space left on device", str(path))

        with monkeypatch.context() as patched:
            patched.setattr("lovspor.release.observed.atomic_write_bytes", full_disk)
            report = commit_release(host.plane, releases.o2)
        assert report.active == releases.o2
        assert host.running().release_id == releases.o2
        assert read_last_observed(host.releases) is None
        assert "LAST_OBSERVED not written after the switch" in capsys.readouterr().err

        prune(host.plane)

        assert read_last_observed(host.releases) == releases.o2

    def test_prune_removes_nothing_if_record_write_fails(
        self, host: Host, releases: Releases, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host.make_live(releases.o1)
        before = host.snapshot()

        def full_disk(path: Path, data: bytes, **_: object) -> None:
            raise OSError(28, "No space left on device", str(path))

        monkeypatch.setattr("lovspor.release.observed.atomic_write_bytes", full_disk)
        with pytest.raises(OSError, match="No space left on device"):
            prune(host.plane)

        assert host.snapshot() == before

    def test_a_record_left_stale_by_a_killed_run_catches_up_from_the_marker(
        self, host: Host, releases: Releases
    ) -> None:
        """O2 went live, the run died before its record: the record still names O1.
        O2 is offered as the next commit's previous, before it can leave the marker."""
        host.make_live(releases.o2, previous=releases.o1)
        note_observed(host.releases, releases.o1)

        _publish(host, releases, releases.d1)
        retained = _publish(host, releases, releases.d2)

        assert read_last_observed(host.releases) == releases.o2
        assert retained == tuple(sorted((releases.o2, releases.d1, releases.d2)))

    def test_a_rollback_onto_an_observed_release_records_it_at_once(
        self, host: Host, releases: Releases
    ) -> None:
        host.make_live(releases.d1, previous=releases.o1)

        rollback(host.plane)

        assert read_last_observed(host.releases) == releases.o1


class TestTheCommand:
    def test_a_fully_observed_release_exits_zero(self, host: Host, releases: Releases) -> None:
        result = CliRunner().invoke(
            app, ["release", "observed", releases.o1, "--releases", str(host.releases)]
        )

        assert result.exit_code == 0, result.output
        assert result.stdout == f"fully observed {releases.o1[:12]}\n"

    def test_a_degraded_release_exits_one_naming_each_gap(
        self, host: Host, releases: Releases
    ) -> None:
        result = CliRunner().invoke(
            app, ["release", "observed", releases.d1, "--releases", str(host.releases)]
        )

        assert result.exit_code == 1
        lines = result.stderr.splitlines()
        assert lines and all(line.startswith(f"degraded {releases.d1[:12]}: ") for line in lines)
        assert all("unobserved (probe_credential_missing)" in line for line in lines)

    def test_a_missing_release_is_degraded_not_observed(self, tmp_path: Path) -> None:
        result = CliRunner().invoke(
            app, ["release", "observed", "a" * 64, "--releases", str(tmp_path)]
        )

        assert result.exit_code == 1
        assert "absent or unreadable" in result.stderr

    def test_a_non_id_is_refused(self, tmp_path: Path) -> None:
        result = CliRunner().invoke(
            app, ["release", "observed", "../etc", "--releases", str(tmp_path)]
        )

        assert result.exit_code == 2


def test_a_dangling_record_symlink_stops_prune(host: Host, releases: Releases) -> None:
    """Not "never recorded": a write would replace the link and lose what it named."""
    host.make_live(releases.o1)
    (host.releases / OBSERVED_NAME).symlink_to(host.releases / "gone")

    with pytest.raises(IncompleteEnvelopeError, match="dangling"):
        prune(host.plane)
    assert (host.releases / OBSERVED_NAME).is_symlink()
