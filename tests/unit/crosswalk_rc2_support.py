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
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.compose import Part, compose, render_composition
from lovspor.crosswalk.composition import Captures, load_captures
from lovspor.crosswalk.contract import RC2_SCHEMA_VERSION
from lovspor.crosswalk.release import Approval, promote
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture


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


def two_captures(tmp_path: Path, httpx_mock: Any) -> Captures2:
    a = make_capture(tmp_path, httpx_mock)
    mock_besl_o_scenario(httpx_mock)
    return Captures2(a, besl_o_capture(tmp_path))


def rc2(cache: Path) -> bytes:
    return build(cache, BuildOptions(PRODUCER, contract=RC2_SCHEMA_VERSION))


def approval(data: bytes, r2: str = "approved") -> Approval:
    return Approval.model_validate(
        {
            "input_sha256": sha256(data).hexdigest(),
            "approved_by": "synthetic test approval",
            "approved_on": "2026-12-21",
            "R1": "approved",
            "R2": r2,
        }
    )


def baseline(cache: Path) -> bytes:
    """A's 1.0.0-rc build promoted under a synthetic approval: the 'deployed' release."""
    data = build(cache, BuildOptions(PRODUCER))
    promoted, _ = promote(data, approval(data, "rejected"), cache)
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
