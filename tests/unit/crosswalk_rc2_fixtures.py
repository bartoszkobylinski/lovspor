"""Throwaway-key 2.0.0-rc fixture bundles for Politik's consumer tests (E19.01, D7).

    uv run python -m tests.unit.crosswalk_rc2_fixtures OUT_DIR

Runs lovspor's own capture, build, compose, gate, proof and manifest code over the
two synthetic scenarios of `crosswalk_support` and `crosswalk_besl_o_support`
(HTTP answered in memory, no network), signs a SYNTHETIC approval with a key made
for this run in a temporary directory, and writes one bundle per case. No bundle
is a release: the key is thrown away with the run, only its public half is kept
(`allowed_signers`), and the owner's key is never read. Rerunning gives new keys,
new signatures and new capture times, so commit one run with its `generator.json`.
"""

import json
import subprocess
import sys
import tempfile
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.compose import Part, compose, render_composition
from lovspor.crosswalk.composition import load_captures
from lovspor.crosswalk.manifest import _counts, _kinds, build_manifest, render_manifest
from lovspor.crosswalk.release import Approval, promote
from lovspor.sources.lovdata import LovdataClient
from tests.unit import crosswalk_besl_o_support as besl
from tests.unit import crosswalk_support as lov

PRINCIPAL = "throwaway-fixture-signer@example.invalid"
PRODUCER = "b" * 40
NOT_A_RELEASE = "NOT-A-RELEASE: synthetic data, throwaway key, no owner approval"


def _handler(archives: dict[str, bytes], stortinget: dict[str, bytes]) -> Callable[..., Any]:
    listing = [
        {
            "filename": n,
            "description": "d",
            "sizeBytes": len(b),
            "lastModified": "2026-10-01T00:00:00Z",
        }
        for n, b in archives.items()
    ]
    bodies = {f"{lov.API}/get/{n}": b for n, b in archives.items()} | stortinget

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"{lov.API}/list":
            return httpx.Response(200, json=listing)
        if url in bodies:
            return httpx.Response(200, content=bodies[url], headers={"Content-Type": "text/xml"})
        return httpx.Response(404)

    return answer


def _sources(work: Path, archives: dict[str, bytes], stortinget: dict[str, bytes]) -> cap.Sources:
    transport = httpx.MockTransport(_handler(archives, stortinget))
    lovdata = LovdataClient(base_url=lov.API)
    lovdata._client = httpx.Client(transport=transport)
    clock = lov.FakeClock()
    pacer = cap.Pacer(work / f"{len(list(work.iterdir()))}.log", clock=clock, sleep=clock.sleep)
    return cap.Sources(lovdata=lovdata, stortinget=httpx.Client(transport=transport), pacer=pacer)


def captures(work: Path) -> tuple[Path, Path]:
    """Capture A (Lovvedtak scenario) and capture B (Besl. O. scenario, opted in)."""
    a, b = work / "capture-a", work / "capture-b"
    cap.capture(
        a,
        lov.SCENARIO_LAWS,
        lov.COMMIT,
        _sources(work, lov.scenario_archives(), lov.scenario_stortinget()),
    )
    sources = _sources(work, besl.archives(), {**besl.listings(), **besl.cases()})
    cap.capture_with_besl_o(b, besl.LAWS, lov.COMMIT, sources)
    return a, b


def _keygen(*args: str, stdin: bytes | None = None) -> None:
    subprocess.run(["ssh-keygen", *args], input=stdin, capture_output=True, check=True)


def new_key(directory: Path, name: str) -> tuple[Path, Path]:
    key = directory / name
    _keygen("-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key))
    public = key.with_name(f"{name}.pub").read_text(encoding="utf-8").strip()
    signers = directory / f"{name}.allowed_signers"
    signers.write_text(f'{PRINCIPAL} namespaces="{approvals.NAMESPACE}" {public}\n', "utf-8")
    return key, signers


def approval_bytes(data: bytes, r2: str = "rejected") -> bytes:
    body = {
        "input_sha256": sha256(data).hexdigest(),
        "approved_by": NOT_A_RELEASE,
        "approved_on": "2026-12-21",
        "R1": "approved",
        "R2": r2,
    }
    return json.dumps(body, indent=2).encode() + b"\n"


def sign(key: Path, path: Path, namespace: str = approvals.NAMESPACE) -> None:
    approvals.signature_path(path).unlink(missing_ok=True)
    _keygen("-Y", "sign", "-q", "-f", str(key), "-n", namespace, str(path))


def _signed(work: Path, data: bytes, key: Path, signers: Path) -> approvals.SignedApproval:
    path = work / "approval.json"
    path.write_bytes(approval_bytes(data))
    sign(key, path)
    raw = path.read_bytes()
    parsed = Approval.model_validate_json(raw)
    return approvals.signed_approval(raw, parsed, approvals.signature_path(path), signers)


def release(work: Path, data: bytes, keys: tuple[Path, Path], source: Any) -> dict[str, bytes]:
    """The gate, its proof and the manifest under a throwaway approval of ``data``."""
    key, signers = keys
    signed = _signed(work, data, key, signers)
    candidate, _ = promote(data, signed.approval, source)
    proof = approvals.prove_candidates(candidate, data, signed, source)
    manifest = build_manifest(candidate, "release-candidate.jsonl", source, proof)
    return {
        approvals.APPROVED_INPUT_FILE: data,
        approvals.APPROVAL_FILE: (work / "approval.json").read_bytes(),
        "approval.json.sig": (work / "approval.json.sig").read_bytes(),
        "release-candidate.jsonl": candidate,
        "release-candidate-manifest.json": render_manifest(manifest),
        "allowed_signers": signers.read_bytes(),
    }


def _resigned(work: Path, files: dict[str, bytes], key: Path, namespace: str) -> dict[str, bytes]:
    path = work / "resign.json"
    path.write_bytes(files[approvals.APPROVAL_FILE])
    sign(key, path, namespace)
    return {**files, "approval.json.sig": approvals.signature_path(path).read_bytes()}


def _forged(candidate: bytes, field: str) -> bytes:
    lines = candidate.splitlines(keepends=True)
    index = next(
        i for i, line in enumerate(lines) if b'"release_state":"release_candidate"' in line
    )
    record = json.loads(lines[index])
    item = record["evidence"][-1]
    item[field] = sha256(item[field].encode()).hexdigest()
    lines[index] = (
        json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    return b"".join(lines)


def _withheld(candidate: bytes) -> bytes:
    lines = candidate.splitlines(keepends=True)
    index = next(
        i
        for i, line in enumerate(lines)
        if b'"kind":"besl_o"' in line and b'"release_candidate"' in line
    )
    return b"".join(lines[:index] + lines[index + 1 :])


def _redescribed(good: dict[str, bytes], candidate: bytes) -> dict[str, bytes]:
    """A tampered candidate whose manifest describes it, so the file pin is not what refuses it.

    The manifest's file pin and counts are recomputed for the tampered bytes; everything
    else (approval block, provenance) stays the good bundle's, so a reader must reach
    the derivation it re-runs to refuse it.
    """
    manifest = json.loads(good["release-candidate-manifest.json"])
    manifest["files"][0].update(sha256=sha256(candidate).hexdigest(), size_bytes=len(candidate))
    records = parse_records(candidate)
    manifest["counts"] = {**_counts(records), "decision_kinds": _kinds(records)}
    rendered = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    return {
        **good,
        "release-candidate.jsonl": candidate,
        "release-candidate-manifest.json": rendered,
    }


def variants(
    work: Path, good: dict[str, bytes], stranger: Path, key: Path
) -> dict[str, dict[str, bytes]]:
    """One refusal each, all built from the good bundle."""
    other = {**good, approvals.APPROVAL_FILE: approval_bytes(good["release-candidate.jsonl"])}
    altered = good[approvals.APPROVAL_FILE].replace(b"2026-12-21", b"2026-12-22")
    manifest = json.loads(good["release-candidate-manifest.json"])
    manifest["files"][0]["sha256"] = "0" * 64
    pinned = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    unsigned = {k: v for k, v in good.items() if k != "approval.json.sig"}
    return {
        "wrong-key": _resigned(work, good, stranger, approvals.NAMESPACE),
        "wrong-namespace": _resigned(work, good, key, "lovspor-other-namespace"),
        "altered-approval": {**good, approvals.APPROVAL_FILE: altered},
        "altered-input-sha": _resigned(work, other, key, approvals.NAMESPACE),
        "unsigned": unsigned,
        "forged-body-digest": _redescribed(
            good, _forged(good["release-candidate.jsonl"], "body_sha256")
        ),
        "forged-parsed-identity": _redescribed(
            good, _forged(good["release-candidate.jsonl"], "parsed_identity_sha256")
        ),
        "manifest-pin-mismatch": {**good, "release-candidate-manifest.json": pinned},
        "withheld-promotion": _redescribed(good, _withheld(good["release-candidate.jsonl"])),
    }


DESCRIPTIONS = {
    "good": "2.0.0-rc composed release of Lovvedtak and Besl. O.; R1 approved, R2 rejected",
    "rc1-1.0.0-rc": "a 1.0.0-rc release of capture A; an rc2 loader must refuse it",
    "research-2.0.0-research": "a 2.0.0-research file and its signed approval; never production",
    "wrong-key": "signed by a second throwaway key that allowed_signers does not name",
    "wrong-namespace": "signed by the right key in another namespace",
    "altered-approval": "approval.json changed after it was signed",
    "altered-input-sha": "a signed approval of other bytes than approved-input.jsonl",
    "unsigned": "no approval.json.sig",
    "forged-body-digest": "one candidate body_sha256 replaced; the manifest describes the bytes",
    "forged-parsed-identity": "one candidate parsed identity replaced; manifest describes it",
    "manifest-pin-mismatch": "the manifest's file sha256 is not the candidate's",
    "withheld-promotion": "one Besl. O. promotion removed; the manifest describes the bytes",
}


def _bundles(work: Path) -> dict[str, dict[str, bytes]]:
    a, b = captures(work)
    rc2 = BuildOptions(PRODUCER, contract="2.0.0-rc")
    parts = [Part(build(a, rc2), a, ("lovvedtak",)), Part(build(b, rc2), b, ("besl_o",))]
    key, signers = new_key(work, "signer")
    stranger, _ = new_key(work, "stranger")
    one = build(a, BuildOptions(PRODUCER))
    rc1 = release(work, one, (key, signers), a)
    composed = compose(parts, rc1["release-candidate.jsonl"])
    composition = render_composition(composed.composition)
    source = load_captures(composition, [a, b], rc1["release-candidate.jsonl"])
    good = {
        **release(work, composed.data, (key, signers), source),
        "composition.json": composition,
        "baseline-release-candidate.jsonl": rc1["release-candidate.jsonl"],
    }
    research = build(b, BuildOptions(PRODUCER, besl_o=True))
    _signed(work, research, key, signers)
    research_files = {
        approvals.APPROVED_INPUT_FILE: research,
        approvals.APPROVAL_FILE: (work / "approval.json").read_bytes(),
        "approval.json.sig": (work / "approval.json.sig").read_bytes(),
        "allowed_signers": signers.read_bytes(),
    }
    found = {"good": good, "rc1-1.0.0-rc": rc1, "research-2.0.0-research": research_files}
    return {**found, **variants(work, good, stranger, key)}


def generate(out: Path, producer_commit: str) -> dict[str, Any]:
    """Write every bundle under ``out`` (new) and return the generator note."""
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as scratch:
        bundles = _bundles(Path(scratch))
    sums = {}
    for name, files in bundles.items():
        (out / name).mkdir()
        for filename, blob in sorted(files.items()):
            (out / name / filename).write_bytes(blob)
            sums[f"{name}/{filename}"] = sha256(blob).hexdigest()
    note = {
        "note": NOT_A_RELEASE,
        "generator": "tests/unit/crosswalk_rc2_fixtures.py",
        "command": "uv run python -m tests.unit.crosswalk_rc2_fixtures OUT_DIR",
        "lovspor_commit": producer_commit,
        "signer_principal": PRINCIPAL,
        "bundles": {name: DESCRIPTIONS[name] for name in bundles},
        "sha256": sums,
    }
    (out / "generator.json").write_text(json.dumps(note, indent=2, sort_keys=True) + "\n", "utf-8")
    return note


def _head() -> str:
    done = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    note = generate(Path(argv[0]), _head())
    print(f"wrote {len(note['bundles'])} bundles to {argv[0]} at lovspor {note['lovspor_commit']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
