"""Two synthetic captures for the 2.0.0-rc composition tests (E19.01); no real bytes.

Capture A is the Lovvedtak scenario (`crosswalk_support`), capture B the Besl. O.
scenario (`crosswalk_besl_o_support`), both through the real capture code with HTTP
mocked. The baseline is A's 1.0.0-rc build promoted under a SYNTHETIC approval:
no owner ruling is recorded anywhere here.
"""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.besl_o_ruling import pinned, ruling_sha256
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.compose import Part, compose, render_composition
from lovspor.crosswalk.composition import Captures, load_captures
from lovspor.crosswalk.contract import RC2_SCHEMA_VERSION
from lovspor.crosswalk.lagting_import import import_lagting
from lovspor.crosswalk.release import Approval, BeslOApproval, promote
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_lagting_support import Bodies, lagting_dir, scenario
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture

_RULING = pinned()
assert _RULING is not None
PINNED_SHA256 = ruling_sha256(_RULING)


@dataclass(frozen=True)
class Captures2:
    a: Path
    b: Path


def besl_o_capture(tmp_path: Path, name: str = "besl-o") -> Path:
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / f"{name}.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / name
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    return cache


def with_lagting(tmp_path: Path, base: Path, bodies: Bodies | None = None) -> Path:
    """``base`` plus synthetic Lagting agendas, through the offline import (ADR-0032)."""
    name = f"lagting-{len(list(tmp_path.glob('lagting-*')))}"
    lagting = lagting_dir(tmp_path / name, scenario() if bodies is None else bodies)
    cache = tmp_path / f"{base.name}-with-{name}"
    import_lagting(base, lagting, cache)
    return cache


def two_captures(tmp_path: Path, httpx_mock: Any) -> Captures2:
    a = make_capture(tmp_path, httpx_mock)
    mock_besl_o_scenario(httpx_mock)
    return Captures2(a, with_lagting(tmp_path, besl_o_capture(tmp_path)))


def rc2(cache: Path) -> bytes:
    return build(cache, BuildOptions(PRODUCER, contract=RC2_SCHEMA_VERSION))


def approval(data: bytes, r2: str = "approved", ruling: str | None = "pinned") -> Approval:
    """A synthetic approval; for 2.0.0-rc it signs the pinned ruling unless told otherwise."""
    body = {
        "input_sha256": sha256(data).hexdigest(),
        "approved_by": "synthetic test approval",
        "approved_on": "2026-12-21",
        "R1": "approved",
        "R2": r2,
    }
    if ruling is None:
        return Approval.model_validate(body)
    digest = PINNED_SHA256 if ruling == "pinned" else ruling
    return BeslOApproval.model_validate({**body, "besl_o_ruling_sha256": digest})


def baseline(cache: Path) -> bytes:
    """A's 1.0.0-rc build promoted under a synthetic approval: the 'deployed' release."""
    data = build(cache, BuildOptions(PRODUCER))
    promoted, _ = promote(data, approval(data, "rejected", None), cache)
    return promoted


def parts(captures: Captures2) -> list[Part]:
    return [
        Part(rc2(captures.a), captures.a, ("lovvedtak",)),
        Part(rc2(captures.b), captures.b, ("besl_o",)),
    ]


@dataclass(frozen=True)
class Scene:
    """Both captures, the composed input, its composition and the synthetic baseline."""

    captures: Captures2
    data: bytes
    composition: bytes
    baseline: bytes

    def source(self, raw: bytes | None = None, baseline: bytes | None = None) -> Captures:
        caches = [self.captures.a, self.captures.b]
        return load_captures(raw or self.composition, caches, baseline or self.baseline)


def make_scene(tmp_path: Path, httpx_mock: Any) -> Scene:
    captures = two_captures(tmp_path, httpx_mock)
    rc = baseline(captures.a)
    composed = compose(parts(captures), rc)
    return Scene(captures, composed.data, render_composition(composed.composition), rc)
