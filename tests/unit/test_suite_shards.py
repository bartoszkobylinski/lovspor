"""The test-suite sharding plan and its completeness proof (CI performance)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/ci/suite_shards.py"
sys.path.insert(0, str(HELPER.parent))

import suite_shards  # noqa: E402


def _junit(path: Path, cases: list[tuple[str, str, float]]) -> Path:
    body = "".join(
        f'<testcase classname="{cls}" name="{name}" time="{secs}" />' for cls, name, secs in cases
    )
    path.write_text(
        f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{body}'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    return path


class TestJunitAddress:
    @pytest.mark.parametrize(
        ("nodeid", "address"),
        [
            ("tests/unit/test_a.py::test_b", ("tests.unit.test_a", "test_b")),
            ("tests/unit/test_a.py::TestC::test_d", ("tests.unit.test_a.TestC", "test_d")),
            ("tests/unit/test_a.py::test_e[x::y.py/z]", ("tests.unit.test_a", "test_e[x::y.py/z]")),
            (
                "tests/property/test_f.py::TestG::test_h[1-2]",
                ("tests.property.test_f.TestG", "test_h[1-2]"),
            ),
        ],
    )
    def test_a_node_id_maps_to_the_address_pytest_writes_into_junit(
        self, nodeid: str, address: tuple[str, str]
    ) -> None:
        assert suite_shards.junit_address(nodeid) == address


class TestCollected:
    def test_only_node_id_lines_count_and_their_files_keep_first_seen_order(self) -> None:
        output = "\n".join(
            [
                "tests/unit/test_b.py::test_1",
                "tests/unit/test_a.py::TestX::test_2",
                "tests/unit/test_b.py::test_3",
                "",
                "3 tests collected in 1.20s",
            ]
        )

        ids = suite_shards.collected_ids(output)

        assert ids == [
            "tests/unit/test_b.py::test_1",
            "tests/unit/test_a.py::TestX::test_2",
            "tests/unit/test_b.py::test_3",
        ]
        assert suite_shards.files_of(ids) == ["tests/unit/test_b.py", "tests/unit/test_a.py"]

    def test_a_collection_error_refuses_the_plan(self) -> None:
        output = "tests/unit/test_a.py::test_1\n1 test collected, 1 error in 0.5s"

        with pytest.raises(suite_shards.ShardError, match="error"):
            suite_shards.collected_ids(output)

    @pytest.mark.parametrize(
        "summary", ["2 tests collected in 0.1s", "tests/unit/test_a.py::test_2", "collected"]
    )
    def test_ids_that_disagree_with_the_summary_refuse_the_plan(self, summary: str) -> None:
        """A truncated listing must not shrink the suite the shards are checked against."""
        output = f"tests/unit/test_a.py::test_1\n{summary}"

        with pytest.raises(suite_shards.ShardError, match="summary"):
            suite_shards.collected_ids(output)

    def test_nothing_collected_refuses_the_plan(self) -> None:
        with pytest.raises(suite_shards.ShardError, match="no test"):
            suite_shards.collected_ids("no tests ran in 0.01s")


class TestPlan:
    def test_the_heaviest_file_goes_to_the_lightest_shard(self) -> None:
        weights = {"a.py": 10.0, "b.py": 7.0, "c.py": 5.0, "d.py": 4.0, "e.py": 1.0}

        shards = suite_shards.plan(weights, 2)

        assert shards == [["a.py", "d.py"], ["b.py", "c.py", "e.py"]]

    def test_every_file_lands_in_exactly_one_shard(self) -> None:
        weights = {f"t{i}.py": float(i % 7) for i in range(50)}

        shards = suite_shards.plan(weights, 4)

        flat = [name for shard in shards for name in shard]
        assert sorted(flat) == sorted(weights)
        assert len(shards) == 4

    def test_the_plan_is_the_same_for_the_same_input_in_any_order(self) -> None:
        weights = {"a.py": 1.0, "b.py": 1.0, "c.py": 1.0, "d.py": 2.0}
        reordered = dict(reversed(list(weights.items())))

        assert suite_shards.plan(weights, 3) == suite_shards.plan(reordered, 3)

    def test_more_shards_than_files_leaves_empty_shards_not_an_error(self) -> None:
        assert suite_shards.plan({"a.py": 1.0}, 3) == [["a.py"], [], []]

    def test_zero_shards_is_refused(self) -> None:
        with pytest.raises(suite_shards.ShardError):
            suite_shards.plan({"a.py": 1.0}, 0)

    def test_an_unknown_file_weighs_the_median_of_the_known_ones(self) -> None:
        known = {"a.py": 1.0, "b.py": 3.0, "c.py": 100.0, "gone.py": 9.0}

        weights = suite_shards.weigh(["a.py", "b.py", "c.py", "new.py"], known)

        assert weights == {"a.py": 1.0, "b.py": 3.0, "c.py": 100.0, "new.py": 6.0}

    def test_with_no_known_weights_every_file_weighs_the_same(self) -> None:
        assert suite_shards.weigh(["a.py", "b.py"], {}) == {"a.py": 1.0, "b.py": 1.0}


class TestWeightsFromJunit:
    def test_time_is_summed_per_test_file(self, tmp_path: Path) -> None:
        report = _junit(
            tmp_path / "j.xml",
            [
                ("tests.unit.test_a", "test_1", 1.5),
                ("tests.unit.test_a.TestX", "test_2", 2.0),
                ("tests.unit.test_b", "test_3", 0.25),
            ],
        )
        files = ["tests/unit/test_a.py", "tests/unit/test_b.py"]

        assert suite_shards.junit_weights([report], files) == {
            "tests/unit/test_a.py": 3.5,
            "tests/unit/test_b.py": 0.25,
        }

    def test_a_case_from_no_known_file_is_ignored(self, tmp_path: Path) -> None:
        report = _junit(tmp_path / "j.xml", [("tests.unit.test_gone", "test_1", 4.0)])

        assert suite_shards.junit_weights([report], ["tests/unit/test_a.py"]) == {}


class TestVerify:
    def test_the_shards_together_ran_exactly_the_collected_tests(self, tmp_path: Path) -> None:
        ids = ["tests/unit/test_a.py::test_1", "tests/unit/test_b.py::TestX::test_2"]
        one = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "test_1", 0.1)])
        two = _junit(tmp_path / "2.xml", [("tests.unit.test_b.TestX", "test_2", 0.1)])

        assert suite_shards.verify(ids, [one, two]) == []

    def test_a_test_no_shard_ran_is_reported(self, tmp_path: Path) -> None:
        ids = ["tests/unit/test_a.py::test_1", "tests/unit/test_b.py::test_2"]
        one = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "test_1", 0.1)])

        problems = suite_shards.verify(ids, [one])

        assert problems == ["not run: tests.unit.test_b::test_2"]

    def test_a_test_run_twice_or_never_collected_is_reported(self, tmp_path: Path) -> None:
        ids = ["tests/unit/test_a.py::test_1"]
        one = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "test_1", 0.1)])
        two = _junit(
            tmp_path / "2.xml",
            [("tests.unit.test_a", "test_1", 0.1), ("tests.unit.test_z", "test_9", 0.1)],
        )

        problems = suite_shards.verify(ids, [one, two])

        assert problems == [
            "ran 2 times: tests.unit.test_a::test_1",
            "not collected: tests.unit.test_z::test_9",
        ]

    def test_an_unreadable_report_is_refused(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.xml"
        bad.write_text("<testsuites", encoding="utf-8")

        with pytest.raises(suite_shards.ShardError, match="bad.xml"):
            suite_shards.verify(["tests/unit/test_a.py::test_1"], [bad])


class TestCli:
    def _cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(HELPER), *args], capture_output=True, text=True, check=False
        )

    def test_plan_writes_one_file_list_per_shard(self, tmp_path: Path) -> None:
        collected = tmp_path / "collected.txt"
        collected.write_text(
            "tests/unit/test_a.py::t1\ntests/unit/test_b.py::t2\ntests/unit/test_c.py::t3\n"
            "3 tests collected in 0.1s\n",
            encoding="utf-8",
        )
        weights = tmp_path / "w.json"
        weights.write_text(
            json.dumps(
                {
                    "tests/unit/test_a.py": 5.0,
                    "tests/unit/test_b.py": 1.0,
                    "tests/unit/test_c.py": 2.0,
                }
            ),
            encoding="utf-8",
        )

        done = self._cli(
            "plan", "--collected", str(collected), "--weights", str(weights),
            "--shards", "2", "--out", str(tmp_path / "plan"),
        )  # fmt: skip

        assert done.returncode == 0, done.stderr
        one = (tmp_path / "plan" / "shard-1.txt").read_text(encoding="utf-8").split()
        two = (tmp_path / "plan" / "shard-2.txt").read_text(encoding="utf-8").split()
        assert one == ["tests/unit/test_a.py"]
        assert sorted(two) == ["tests/unit/test_b.py", "tests/unit/test_c.py"]

    def test_plan_without_a_weights_file_still_plans(self, tmp_path: Path) -> None:
        collected = tmp_path / "collected.txt"
        collected.write_text(
            "tests/unit/test_a.py::t1\n1 test collected in 0.1s\n", encoding="utf-8"
        )

        done = self._cli(
            "plan", "--collected", str(collected), "--weights", str(tmp_path / "absent.json"),
            "--shards", "2", "--out", str(tmp_path / "plan"),
        )  # fmt: skip

        assert done.returncode == 0, done.stderr
        assert (tmp_path / "plan" / "shard-2.txt").read_text(encoding="utf-8") == ""

    def test_verify_fails_closed_on_a_missing_test(self, tmp_path: Path) -> None:
        collected = tmp_path / "collected.txt"
        collected.write_text(
            "tests/unit/test_a.py::t1\ntests/unit/test_a.py::t2\n2 tests collected\n",
            encoding="utf-8",
        )
        report = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "t1", 0.1)])

        done = self._cli("verify", "--collected", str(collected), str(report))

        assert done.returncode == 1
        assert "not run: tests.unit.test_a::t2" in done.stdout

    def test_verify_passes_and_says_how_many(self, tmp_path: Path) -> None:
        collected = tmp_path / "collected.txt"
        collected.write_text("tests/unit/test_a.py::t1\n1 test collected\n", encoding="utf-8")
        report = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "t1", 0.1)])

        done = self._cli("verify", "--collected", str(collected), str(report))

        assert done.returncode == 0, done.stdout
        assert "1 collected tests ran exactly once" in done.stdout

    def test_weights_writes_per_file_seconds(self, tmp_path: Path) -> None:
        collected = tmp_path / "collected.txt"
        collected.write_text("tests/unit/test_a.py::t1\n1 test collected\n", encoding="utf-8")
        report = _junit(tmp_path / "1.xml", [("tests.unit.test_a", "t1", 2.5)])
        out = tmp_path / "w.json"

        done = self._cli("weights", "--collected", str(collected), "--out", str(out), str(report))

        assert done.returncode == 0, done.stderr
        assert json.loads(out.read_text(encoding="utf-8")) == {"tests/unit/test_a.py": 2.5}
