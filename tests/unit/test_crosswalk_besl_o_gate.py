"""The Besl. O. publication gate and the pinned ruling (ADR-0032 C2, the C3 negative tests).

Approvals are SYNTHETIC; signatures use throwaway keys. A test that removes or
replaces the pinned ruling does it with monkeypatch on the module attribute,
the only place it is set: no environment variable or CLI option can.
"""

import os
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk import besl_o_ruling
from lovspor.crosswalk.besl_o_ruling import BeslORuling, parser_source_sha256, pinned, ruling_sha256
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records, serialize_records
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.release import Approval, parse_approval, promote
from tests.unit.crosswalk_rc2_support import PINNED_SHA256, Scene, approval, make_scene
from tests.unit.crosswalk_signing import Signing, approval_dir, new_signer, trust
from tests.unit.crosswalk_support import PRODUCER

ADR_SHA256 = "da5cd904a804e0ff85375fba4f8264de7424fde309ae7848bcd90ec4902f9686"
RULING = pinned()
assert RULING is not None


@pytest.fixture
def scene(tmp_path: Path, httpx_mock: HTTPXMock) -> Scene:
    return make_scene(tmp_path, httpx_mock)


def _kinds(promoted: bytes) -> dict[str, int]:
    found: dict[str, int] = {}
    for r in parse_records(promoted):
        if r["release_state"] == "release_candidate":
            found[r["decision"]["kind"]] = found.get(r["decision"]["kind"], 0) + 1
    return found


def _gate(scene: Scene, given: Approval) -> tuple[dict[str, int], dict[str, int]]:
    promoted, counts = promote(scene.data, given, scene.source())
    return _kinds(promoted), counts


def test_the_ruled_and_consented_gate_promotes_both_kinds(scene: Scene) -> None:
    kinds, _ = _gate(scene, approval(scene.data))
    assert kinds == {"besl_o": 2, "lovvedtak": 3}


def _replace(monkeypatch: pytest.MonkeyPatch, **changes: Any) -> BeslORuling | None:
    ruling = None if changes.get("none") else RULING.model_copy(update=changes)
    monkeypatch.setattr(besl_o_ruling, "BESL_O_PUBLICATION_RULING", ruling)
    return ruling


def test_without_a_ruling_a_signature_alone_authorises_no_besl_o(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    _replace(monkeypatch, none=True)
    kinds, counts = _gate(scene, approval(scene.data))
    assert kinds == {"lovvedtak": 3}
    assert counts["Besl. O. publication is not ruled (ADR-0030 O3/O5)"] == 2


@pytest.mark.parametrize(
    "signed", [None, "0" * 64, "pinned-of-another-text"], ids=["missing", "garbage", "other"]
)
def test_an_approval_that_does_not_sign_the_pinned_ruling_withholds_besl_o(
    scene: Scene, signed: str | None
) -> None:
    other = RULING.model_copy(update={"adr_text_sha256": "1" * 64})
    digest = ruling_sha256(other) if signed == "pinned-of-another-text" else signed
    kinds, counts = _gate(scene, approval(scene.data, ruling=digest))
    assert kinds == {"lovvedtak": 3}
    assert counts["the approval does not name the pinned Besl. O. ruling"] == 2


def test_a_ruling_naming_another_parser_source_withholds_besl_o(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruling = _replace(monkeypatch, second_confirmation_parser_sha256="2" * 64)
    assert ruling is not None
    kinds, counts = _gate(scene, approval(scene.data, ruling=ruling_sha256(ruling)))
    assert kinds == {"lovvedtak": 3}
    assert counts["the running second-confirmation parser is not the ruled one"] == 2


@pytest.mark.parametrize(
    ("change", "withheld"),
    [
        ({"endpoints": tuple(RULING.endpoints[:2])}, 2),
        ({"endpoints": tuple(e for e in RULING.endpoints if not e.endswith("dagsorden"))}, 2),
        ({"sessions": tuple(s for s in RULING.sessions if s != "2001-2002")}, 1),
        ({"second_confirmation_parser": "lagting-agenda-0"}, 2),
    ],
    ids=["O-B1 only", "no dagsorden", "a session outside", "another parser name"],
)
def test_a_record_outside_the_ruled_scope_has_no_second_confirmation(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], withheld: int
) -> None:
    ruling = _replace(monkeypatch, **change)
    assert ruling is not None
    kinds, counts = _gate(scene, approval(scene.data, ruling=ruling_sha256(ruling)))
    assert counts["has no second confirmation"] == withheld
    assert kinds.get("lovvedtak") == 3


FIELDS = {
    "adr_text_sha256": "3" * 64,
    "adr_commit": "4" * 40,
    "accepted_on": "2026-12-22",
    "rulings": ("O-A1",),
    "second_confirmation_parser": "lagting-agenda-2",
    "second_confirmation_parser_sha256": "5" * 64,
    "endpoints": ("https://data.stortinget.no/eksport/sak",),
    "sessions": ("2000-2001",),
    "adr_path": "docs/adr/other.md",
}


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_every_ruling_field_is_in_its_digest(name: str) -> None:
    changed = RULING.model_copy(update={name: FIELDS[name]})
    assert ruling_sha256(changed) != ruling_sha256(RULING)


def test_the_pinned_ruling_is_the_accepted_adr_and_the_running_parser() -> None:
    assert RULING.adr == "ADR-0032"
    assert RULING.adr_text_sha256 == ADR_SHA256
    assert RULING.adr_commit == "01f62149d70d972a2058bed1fbe4989d410dd055"
    assert RULING.accepted_on == "2026-12-21"
    assert RULING.second_confirmation_parser == "lagting-agenda-1"
    assert RULING.second_confirmation_parser_sha256 == parser_source_sha256()
    assert RULING.endpoints == tuple(
        f"https://data.stortinget.no/eksport/{n}" for n in ("saker", "sak", "moter", "dagsorden")
    )
    assert RULING.sessions == tuple(f"{y}-{y + 1}" for y in range(2000, 2009))
    assert ruling_sha256(RULING) == PINNED_SHA256


def test_the_ruling_is_frozen_and_reads_no_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(Exception):  # noqa: B017 - pydantic's frozen error
        RULING.adr_text_sha256 = "0" * 64  # type: ignore[misc]
    for name in ("LOVSPOR_BESL_O_RULING", "BESL_O_PUBLICATION_RULING", "LOVSPOR_RULING_SHA256"):
        monkeypatch.setenv(name, "0" * 64)
    assert pinned() == RULING
    source = Path(besl_o_ruling.__file__).read_text("utf-8")
    assert "os.environ" not in source and "getenv" not in source and "import os" not in source
    assert os.environ["LOVSPOR_BESL_O_RULING"] == "0" * 64


@pytest.mark.parametrize("command", [["release-candidate"], ["manifest"], ["compose"]])
def test_no_cli_option_names_a_ruling(command: list[str]) -> None:
    result = CliRunner().invoke(app, ["ops", "crosswalk", *command, "--help"])
    assert "ruling" not in result.output.lower()


def test_a_1_0_0_rc_approval_keeps_exactly_five_fields(scene: Scene) -> None:
    one = build(scene.captures.a, BuildOptions(PRODUCER))
    six = approval(one)
    with pytest.raises(CrosswalkError, match="exactly five fields"):
        promote(one, six, scene.captures.a)
    raw = (
        b'{"input_sha256":"' + sha256(one).hexdigest().encode() + b'","approved_by":"x",'
        b'"approved_on":"2026-12-21","R1":"approved","R2":"rejected","besl_o_ruling":"x"}'
    )
    with pytest.raises(ValueError, match="Extra inputs"):
        parse_approval(raw)


@pytest.fixture
def signer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Signing:
    made = new_signer(tmp_path / "keys")
    trust(monkeypatch, made)
    return made


def test_a_withheld_eligible_besl_o_promotion_is_refused(
    scene: Scene, tmp_path: Path, signer: Signing
) -> None:
    directory = approval_dir(tmp_path / "proof", scene.data, signer, PINNED_SHA256)
    raw = (directory / approvals.APPROVAL_FILE).read_bytes()
    signed = approvals.signed_approval(
        raw, parse_approval(raw), directory / "approval.json.sig", signer.signers
    )
    promoted, _ = promote(scene.data, signed.approval, scene.source())
    records = parse_records(promoted)
    besl = next(
        r
        for r in records
        if r["release_state"] == "release_candidate" and r["decision"]["kind"] == "besl_o"
    )
    withheld = serialize_records([r for r in records if r is not besl])
    with pytest.raises(CrosswalkError, match="not the gate's output"):
        approvals.prove_candidates(withheld, scene.data, signed, scene.source())


def test_a_candidate_promoting_besl_o_without_the_ruling_is_not_proven(
    scene: Scene, tmp_path: Path, signer: Signing, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = approval_dir(tmp_path / "proof", scene.data, signer, PINNED_SHA256)
    raw = (directory / approvals.APPROVAL_FILE).read_bytes()
    signed = approvals.signed_approval(
        raw, parse_approval(raw), directory / "approval.json.sig", signer.signers
    )
    ruled, _ = promote(scene.data, signed.approval, scene.source())
    _replace(monkeypatch, none=True)
    with pytest.raises(CrosswalkError, match="not the gate's output"):
        approvals.prove_candidates(ruled, scene.data, signed, scene.source())


def test_a_carried_besl_o_candidate_is_refused_without_ruling_or_consent(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The #1409 review probe: a signed input carrying a Besl. O. release_candidate."""
    _replace(monkeypatch, none=True)
    records = parse_records(scene.data)
    besl = next(r for r in records if (r["decision"] or {}).get("kind") == "besl_o")
    carried = {**besl, "release_state": "release_candidate", "record_revision": 2}
    data = serialize_records([*records, carried])
    with pytest.raises(CrosswalkError, match="research_only records only"):
        promote(data, approval(data, ruling=None), scene.source())


def test_a_2_0_0_rc_approval_naming_a_field_twice_is_refused(scene: Scene) -> None:
    raw = (
        b'{"input_sha256":"' + sha256(scene.data).hexdigest().encode() + b'","approved_by":"x",'
        b'"approved_on":"2026-12-21","R1":"approved","R2":"rejected","R2":"approved",'
        b'"besl_o_ruling_sha256":"' + PINNED_SHA256.encode() + b'"}'
    )
    with pytest.raises(CrosswalkError, match="named twice"):
        parse_approval(raw)


def test_the_parser_digest_covers_every_second_confirmation_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert set(besl_o_ruling.PARSER_MODULES) == {
        "lovspor/lagting_agenda.py",
        "lovspor/crosswalk/confirmation.py",
        "lovspor/crosswalk/lagting_import.py",
        "lovspor/crosswalk/besl_o_gate.py",
    }
    root = Path(besl_o_ruling.__file__).resolve().parent.parent.parent
    for name in besl_o_ruling.PARSER_MODULES:
        copy = tmp_path / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((root / name).read_bytes())
    monkeypatch.setattr(besl_o_ruling, "_PACKAGE_ROOT", tmp_path)
    assert parser_source_sha256() == RULING.second_confirmation_parser_sha256
    for name in besl_o_ruling.PARSER_MODULES:
        original = (tmp_path / name).read_bytes()
        (tmp_path / name).write_bytes(original + b"\n# changed\n")
        assert parser_source_sha256() != RULING.second_confirmation_parser_sha256, name
        (tmp_path / name).write_bytes(original)
