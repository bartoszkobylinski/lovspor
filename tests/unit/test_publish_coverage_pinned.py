"""Coverage facts must describe the pinned corpus, including its author-time boundary."""

import json
import os
import subprocess
from pathlib import Path

from lovspor.publish.coverage import coverage_block, history_boundary
from lovspor.snapshot import CorpusSnapshot


def test_coverage_uses_pinned_manifests_and_first_commit_author_time(tmp_path: Path) -> None:
    repo = tmp_path / "corpus"
    repo.mkdir()
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": "2026-04-26T21:05:14+02:00",
        "GIT_COMMITTER_DATE": "2026-05-01T12:00:00Z",
    }

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    manifest = repo / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "generated_at": None,
                "documents": {"a": {"source_dataset": "gjeldende-lover", "status": "current"}},
            }
        ),
        encoding="utf-8",
    )
    git("add", "manifest.json")
    git("commit", "-q", "-m", "first manifest")
    sha = git("rev-parse", "HEAD")
    before = coverage_block(repo, sha, CorpusSnapshot(repo, sha))

    manifest.write_text('{"generated_at": null, "documents": {}}', encoding="utf-8")
    (repo / "lokale-forskrifter").mkdir()
    (repo / "lokale-forskrifter/manifest.json").write_text(
        '{"generated_at": null, "documents": {}}', encoding="utf-8"
    )

    after = coverage_block(repo, sha, CorpusSnapshot(repo, sha))
    assert after == before
    assert after["central"]["lover"]["current"] == 1
    assert after["lokale_forskrifter"] is None
    assert history_boundary(repo, sha) == {
        "first_manifest_commit": sha,
        "first_recorded_at": "2026-04-26T19:05:14+00:00",
        "reason": None,
    }
