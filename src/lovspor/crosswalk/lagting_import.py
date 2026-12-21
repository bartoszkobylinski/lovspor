"""Bring a private Lagting capture into a crosswalk capture, offline (ADR-0032, E19.03).

The E19.02 capture of `eksport/moter` and `eksport/dagsorden` was taken outside
this tool: one body per file and a `capture-manifest.jsonl` naming each body's
URL, sha256, size and retrieval time. Nothing is fetched again. The import
writes a NEW capture: a byte copy of an existing capture plus every listed
Lagting body, each re-hashed against its line and stored under its digest, with
its original URL and retrieval time, in the stage `confirmation`. The base
capture is never changed; the new manifest names the base manifest's digest and
the Lagting manifest's digest, so the import itself is reproducible.
"""

import json
import re
import shutil
from hashlib import sha256
from pathlib import Path
from typing import Any

from lovspor.crosswalk.cache import MANIFEST, Entry, Manifest, load_manifest, write_manifest
from lovspor.crosswalk.capture import store_once
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.paths import new_cache

LAGTING_MANIFEST = "capture-manifest.jsonl"
CONFIRMATION_STAGE = "confirmation"
_URLS = {
    "moter": re.compile(r"https://data\.stortinget\.no/eksport/moter\?sesjonid=(\d{4}-\d{4})"),
    "dagsorden": re.compile(r"https://data\.stortinget\.no/eksport/dagsorden\?moteid=(\d{1,9})"),
}
_FIELDS = {"file", "url", "sha256", "size_bytes", "retrieved_at"}
MAX_LAGTING_MANIFEST_BYTES = 4_000_000


def _kind_key(url: object) -> tuple[str, Any]:
    for kind, pattern in _URLS.items():
        match = pattern.fullmatch(str(url))
        if match:
            return kind, match[1] if kind == "moter" else int(match[1])
    raise CrosswalkError(f"not a Lagting meeting or agenda URL: {url}")


def _lines(lagting: Path) -> tuple[list[dict[str, Any]], str]:
    raw = (lagting / LAGTING_MANIFEST).read_bytes()
    if len(raw) > MAX_LAGTING_MANIFEST_BYTES:
        raise CrosswalkError("Lagting manifest too large")
    try:
        lines = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CrosswalkError("Lagting manifest is not JSON lines") from exc
    if any(not isinstance(x, dict) or set(x) != _FIELDS for x in lines):
        raise CrosswalkError(f"every Lagting manifest line has exactly {sorted(_FIELDS)}")
    return lines, sha256(raw).hexdigest()


def _body(lagting: Path, line: dict[str, Any]) -> bytes:
    name = str(line["file"])
    if "/" in name or name.startswith(".") or not name.endswith(".xml"):
        raise CrosswalkError(f"Lagting manifest names an unsafe file: {name}")
    body = (lagting / name).read_bytes()
    if len(body) != line["size_bytes"] or sha256(body).hexdigest() != line["sha256"]:
        raise CrosswalkError(f"Lagting body does not match its manifest line: {name}")
    return body


def _entry(cache: Path, lagting: Path, line: dict[str, Any]) -> Entry:
    kind, key = _kind_key(line["url"])
    body = _body(lagting, line)
    stored = store_once(
        cache / "stortinget" / "lagting", f"{kind}-{key}-{line['sha256']}.xml", body
    )
    return {
        "stage": CONFIRMATION_STAGE,
        "kind": kind,
        "key": key,
        "source_url": line["url"],
        "sha256": line["sha256"],
        "size_bytes": line["size_bytes"],
        "retrieved_at": line["retrieved_at"],
        "content_type": "text/xml",
        "http_status": 200,
        "error": None,
        "path": stored.relative_to(cache).as_posix(),
    }


def _unique(entries: list[Entry]) -> None:
    keys = [(e["kind"], e["key"]) for e in entries]
    if len(keys) != len(set(keys)):
        raise CrosswalkError("the Lagting manifest names one meeting or agenda twice")


def import_lagting(base: Path, lagting: Path, cache: Path) -> Manifest:
    """A new capture: ``base`` copied byte for byte, plus the verified Lagting bodies."""
    try:
        return _import(base, lagting, cache)
    except OSError as exc:
        raise CrosswalkError(f"Lagting import failed: {exc}") from exc


def _import(base: Path, lagting: Path, cache: Path) -> Manifest:
    target = new_cache(cache)
    manifest, base_digest = load_manifest(base), sha256((base / MANIFEST).read_bytes())
    if any(e["stage"] == CONFIRMATION_STAGE for e in manifest["stortinget"]):
        raise CrosswalkError("the base capture already holds Lagting confirmations")
    lines, lagting_digest = _lines(lagting)
    shutil.copytree(base, target, dirs_exist_ok=True)
    entries = [_entry(target, lagting, line) for line in lines]
    _unique(entries)
    manifest["stortinget"] += entries
    manifest["lagting_import"] = {
        "base_capture_manifest_sha256": base_digest.hexdigest(),
        "lagting_manifest_sha256": lagting_digest,
        "bodies": len(entries),
    }
    write_manifest(target, manifest)
    return manifest
