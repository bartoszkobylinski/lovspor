"""A published corpus, with real git and real seals.

``publish`` does what the sync does (docs/publication-seal.md): commit, attest
the new head, then seal it with an SSH-signed tag. Every key is thrown away
with the test's temporary directory.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from lovspor.publication_seal import seal_message
from lovspor.temporal_attestation import attestation_note_blob
from tests.unit.publication_seal_support import (
    Signer,
    attest,
    commit,
    git,
    hermetic_git,
    new_signer,
    note_bytes,
    tag,
)

LAW = Path("lover") / "lov-1.md"


@dataclass
class Publisher:
    """The origin: what the sync pushes, one numbered publication at a time."""

    origin: Path
    signer: Signer
    count: int = 0

    def publish(self, text: str, *, sealed: bool = True) -> str:
        """A revision whose one law and manifest both say ``text``."""
        (self.origin / LAW).parent.mkdir(exist_ok=True)
        (self.origin / LAW).write_text(text, encoding="utf-8")
        (self.origin / "manifest.json").write_text(json.dumps({"text": text}), encoding="utf-8")
        return self.push(text, sealed=sealed)

    def push(self, message: str, *, sealed: bool = True) -> str:
        """Publish whatever the origin's work tree holds."""
        git(self.origin, "add", "-A")
        head = commit(self.origin, message)
        attest(self.origin, head)
        if sealed:
            self.seal(head)
        return head

    def seal(self, head: str, signer: Signer | None = None) -> None:
        self.count += 1
        blob = str(attestation_note_blob(self.origin, head))
        message = seal_message(head, blob, note_bytes(self.origin, head))
        key = (signer or self.signer).key
        tag(self.origin, f"sync/seal-{self.count}-1", message, head, key)


def new_publisher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Publisher:
    """An origin with nothing published yet, and the key that will seal it."""
    hermetic_git(monkeypatch, tmp_path)
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    return Publisher(origin, new_signer(tmp_path / "keys"))
