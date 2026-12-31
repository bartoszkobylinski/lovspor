"""A published corpus and a consumer's clone of it, with real git and real seals.

``publish`` does what the sync does (docs/publication-seal.md): commit, attest
the new head, then seal it with an SSH-signed tag. Every key is thrown away
with the test's temporary directory.
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from lovspor.corpus_fetch import FetchResult, fetch_corpus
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
        manifest = {"generated_at": "2026-12-01T00:00:00Z", "documents": {}, "text": text}
        (self.origin / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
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


@dataclass
class Consumer:
    """A clone refreshed the way the hosted server refreshes its own."""

    path: Path
    publisher: Publisher
    commands: list[list[str]] = field(default_factory=list)

    @property
    def head(self) -> str:
        return git(self.path, "rev-parse", "HEAD")

    @property
    def text(self) -> str:
        return (self.path / LAW).read_text(encoding="utf-8")

    def refresh(self) -> FetchResult:
        return fetch_corpus(
            self.path,
            repo_url=f"file://{self.publisher.origin}",
            full_history=True,
            allowed_signers=self.publisher.signer.signers,
        )

    def files(self) -> dict[str, tuple[int, int]]:
        """Every file of the clone, git's own included: size and time of writing."""
        return {
            str(path.relative_to(self.path)): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in self.path.rglob("*")
        }


def new_publisher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Publisher:
    """An origin with nothing published yet, and the key that will seal it."""
    hermetic_git(monkeypatch, tmp_path)
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    return Publisher(origin, new_signer(tmp_path / "keys"))


def new_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Consumer:
    """One sealed publication and a clone that serves it."""
    publisher = new_publisher(tmp_path, monkeypatch)
    publisher.publish("first")
    consumer = Consumer(tmp_path / "clone", publisher)
    consumer.refresh()
    return consumer


def watch_git(
    monkeypatch: pytest.MonkeyPatch,
    consumer: Consumer,
    after: Callable[[list[str]], None] = lambda _args: None,
) -> None:
    """Record every git command run in the clone; ``after`` sees each one finish."""
    run = subprocess.run

    def recorded(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[object]:
        done = run(args, **kwargs)  # type: ignore[call-overload]
        if kwargs.get("cwd") == consumer.path:
            consumer.commands.append(args[1:])
            after(args[1:])
        return done

    monkeypatch.setattr(subprocess, "run", recorded)
