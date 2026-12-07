"""The shard fast path requires a test verdict from every shard."""

from pathlib import Path

from tests.unit.test_codex_shards import Rig


def test_missing_failing_shard_status_runs_the_whole_suite(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    for index in range(1, 5):
        rig.shard(index, status=1 if index == 3 else 0)
    (rig.shards / "codex-shard-head-3" / "status.txt").unlink()

    rig.run()

    assert rig.fallback.exists()
