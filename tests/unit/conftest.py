"""Fixtures shared across the unit modules."""

import locale
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from lovspor.forarbeider import (
    policy_trust,
    publication_execute,
    withdrawal_execute,
    witness_log_registry,
)
from lovspor.forarbeider.publication_pre_mutation import Gate

NARROW_CONSOLE_COLUMNS = "20"


@pytest.fixture(autouse=True)
def engine_build_restored() -> Iterator[None]:
    """Every test starts and ends on the shipped engine build (AR7b, #1052, #1037).

    A test that simulates a reviewed engine build sets the registry directory,
    its pinned digest and the trust root's pinned digest; whatever it set is
    put back afterwards, so no build leaks into the next test.
    """
    held = (
        witness_log_registry._DIRECTORY,
        witness_log_registry.ENGINE_LOG_REGISTRY_SHA256,
        policy_trust.ENGINE_TRUST_ROOT_SHA256,
    )
    yield
    witness_log_registry._DIRECTORY = held[0]  # type: ignore[misc]
    witness_log_registry.ENGINE_LOG_REGISTRY_SHA256 = held[1]
    policy_trust.ENGINE_TRUST_ROOT_SHA256 = held[2]


@pytest.fixture(autouse=True)
def narrow_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test sees a 20-column console, whatever terminal runs the suite.

    Rich sizes help and usage-error panels from ``COLUMNS`` and folds a token
    that does not fit mid-word, so an assertion on rendered output can pass at
    the width a developer or runner happens to have and fail at another (#295).
    Pinning the width narrow makes every such assertion fail here, on every
    run, instead of whenever a runner's width or a message's length changes —
    the comparison has to go through ``tests.unit.cli_output`` or below the
    renderer to pass at all.
    """
    monkeypatch.setenv("COLUMNS", NARROW_CONSOLE_COLUMNS)


@pytest.fixture
def c_locale() -> Iterator[None]:
    """The C locale, whose codec is ASCII, for the duration of one test.

    A unit started without ``LANG`` runs under it, and every file the
    release procedure reads is UTF-8 whatever the process locale says —
    the test that asks for this fixture is what says so.
    """
    if sys.flags.utf8_mode:
        pytest.skip("UTF-8 mode pins the locale codec to UTF-8")
    previous = locale.setlocale(locale.LC_CTYPE)
    locale.setlocale(locale.LC_CTYPE, "C")
    assert locale.getencoding().lower() in {"us-ascii", "ansi_x3.4-1968", "ascii"}
    yield
    locale.setlocale(locale.LC_CTYPE, previous)


@pytest.fixture
def strict_umask() -> Iterator[None]:
    """``umask 077`` for one test: every file written inherits ``0600`` unless told otherwise.

    ``docs/mcp.md`` tells the operator to ``umask 077`` in the shell that
    writes the probe credential — the shell the release commands are then
    run from. What Caddy must read has to be world-readable regardless.
    """
    previous = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(previous)


@pytest.fixture
def live_child() -> Iterator[subprocess.Popen[bytes]]:
    """A process that exists for the whole test and is not the test runner.

    A liveness probe is exercised against this rather than ``os.getpid()``: a
    probe that wrongly sends a real signal would then hit a bystander the test
    can inspect, not the runner itself, whose death reads as "suspicious"
    rather than as a failed assertion (#218).
    """
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        yield child
    finally:
        child.kill()
        child.wait()


@pytest.fixture
def pre_mutation_recheck_passes() -> Iterator[None]:
    """AR7c-6 test double: the engine's recheck just before A6/B9 answers ``passed``.

    For tests of *other* properties of a send (ledger, recovery, writer slot,
    source binding, attestation, ...) that need a mutation to happen at all.
    Since AR7c-6 nothing is sent without a verified engine read, which the
    sandbox rigs cannot give (path B never can). This replaces only the
    pre-mutation gate, in the test that asks for it; authorization is
    untouched, and production code offers no way to supply a result.

    Its pass has no time bound, so these tests never meet the guard that
    refuses a read expired before the send (the guard itself still runs).
    That guard is ``test_forarbeider_pre_mutation_freshness``, which never asks
    for this double.

    What the real recheck refuses is ``test_forarbeider_ar7_pre_mutation_gate``;
    where it runs and that nothing is sent after a refusal is
    ``test_forarbeider_pre_mutation_execute``.
    """
    unbounded = Gate((), datetime.min.replace(tzinfo=UTC), datetime.max.replace(tzinfo=UTC))
    with pytest.MonkeyPatch.context() as patch:  # its own: a test's ``monkeypatch.undo`` keeps it
        patch.setattr(publication_execute, "recheck_attempt", lambda *_: unbounded)
        patch.setattr(withdrawal_execute, "recheck_attempt", lambda *_: unbounded)
        yield
