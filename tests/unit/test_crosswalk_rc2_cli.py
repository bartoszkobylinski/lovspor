"""The 2.0.0-rc commands: build-rc2, compose and the composed group (E19.01).

Approvals are SYNTHETIC test data signed with throwaway keys; none is the owner's.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from lovspor.cli import app
from tests.unit.crosswalk_lagting_support import lagting_dir, scenario
from tests.unit.crosswalk_rc2_support import PINNED_SHA256, Scene, make_scene, parts, rc2
from tests.unit.crosswalk_signing import Signing, approval_dir, new_signer, trust
from tests.unit.crosswalk_support import PRODUCER


@pytest.fixture
def scene(tmp_path: Path, httpx_mock: HTTPXMock) -> Scene:
    return make_scene(tmp_path, httpx_mock)


@pytest.fixture
def signer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Signing:
    made = new_signer(tmp_path / "keys")
    trust(monkeypatch, made)
    return made


def _cli(*args: str) -> Any:
    return CliRunner().invoke(app, ["ops", "crosswalk", *args])


def test_the_cli_composes_checks_promotes_and_describes(
    scene: Scene, tmp_path: Path, signer: Signing, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    given = parts(scene.captures)
    a.write_bytes(given[0].data)
    b.write_bytes(given[1].data)
    (tmp_path / "rc.jsonl").write_bytes(scene.baseline)
    caches = ["--part-cache", str(scene.captures.a), "--part-cache", str(scene.captures.b)]
    result = _cli(
        "compose",
        "--part",
        f"lovvedtak={a}",
        "--part",
        f"besl_o={b}",
        *caches,
        "--output-dir",
        str(out),
        "--baseline",
        str(tmp_path / "rc.jsonl"),
    )
    assert result.exit_code == 0, result.output
    assert (out / "unified-input.jsonl").read_bytes() == scene.data
    assert (out / "composition.json").read_bytes() == scene.composition
    scope = ["composed", "--composition", str(out / "composition.json"), *caches]
    scope += ["--baseline", str(tmp_path / "rc.jsonl")]
    result = _cli(*scope, "check", "--input", str(out / "unified-input.jsonl"), "--strict")
    assert result.exit_code == 0, result.output
    assert "0 not reproduced" in result.output
    proof = approval_dir(tmp_path / "proof", scene.data, signer, PINNED_SHA256)
    rc = tmp_path / "rc2.jsonl"
    result = _cli(
        *scope,
        "release-candidate",
        "--input",
        str(out / "unified-input.jsonl"),
        "--approval",
        str(proof / "approval.json"),
        "--output",
        str(rc),
    )
    assert result.exit_code == 0, result.output
    assert "promoted: 5" in result.output
    manifest = tmp_path / "manifest.json"
    result = _cli(
        *scope,
        "manifest",
        "--input",
        str(rc),
        "--output",
        str(manifest),
        "--approval-proof",
        str(proof),
    )
    assert result.exit_code == 0, result.output
    assert json.loads(manifest.read_bytes())["manifest_version"] == 2


def test_the_cli_compose_refuses_a_malformed_part(scene: Scene, tmp_path: Path) -> None:
    result = _cli(
        "compose",
        "--part",
        "besl_l=x.jsonl",
        "--part-cache",
        str(scene.captures.a),
        "--output-dir",
        str(tmp_path),
    )
    assert result.exit_code == 1
    assert "--part is KINDS=FILE" in result.output


def test_the_build_rc2_command_writes_the_release_contract(scene: Scene, tmp_path: Path) -> None:
    out = tmp_path / "out" / "rc2.jsonl"
    out.parent.mkdir()
    args = ["--cache", str(scene.captures.b), "--output", str(out), "--producer-commit", PRODUCER]
    result = CliRunner().invoke(app, ["ops", "crosswalk", "build-rc2", *args])
    assert result.exit_code == 0, result.output
    assert out.read_bytes() == rc2(scene.captures.b)


def test_the_plain_gate_refuses_a_2_0_0_rc_file(
    scene: Scene, tmp_path: Path, signer: Signing
) -> None:
    data = tmp_path / "b.jsonl"
    data.write_bytes(rc2(scene.captures.b))
    proof = approval_dir(tmp_path / "proof", data.read_bytes(), signer, PINNED_SHA256)
    result = _cli(
        "release-candidate",
        "--input",
        str(data),
        "--approval",
        str(proof / "approval.json"),
        "--cache",
        str(scene.captures.b),
        "--output",
        str(tmp_path / "rc.jsonl"),
    )
    assert result.exit_code == 1
    assert "keeps every link of the deployed 1.0.0-rc release" in " ".join(result.output.split())
    assert not (tmp_path / "rc.jsonl").exists()


def test_the_import_command_writes_a_new_capture(scene: Scene, tmp_path: Path) -> None:
    lagting = lagting_dir(tmp_path / "private", scenario())
    target = tmp_path / "imported"
    args = ["--base", str(scene.captures.a), "--lagting", str(lagting), "--cache", str(target)]
    result = _cli("import-lagting", *args)
    assert result.exit_code == 0, result.output
    assert f"imported {len(scenario())} Lagting bodies" in result.output
    again = _cli("import-lagting", *args)
    assert again.exit_code == 1
    assert "refused" in again.output
