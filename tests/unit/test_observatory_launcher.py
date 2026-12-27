"""The nightly observatory's launcher and engine installer (issue #1222).

In November 2026 the pinned worktree the launchd job ran from disappeared and
the job could not start: exit 78 from launchd, no run record, no log line, no
/fail ping. Four weeks passed without a capture. These tests run the two
scripts that close that hole, on real git repositories and a real HTTP
endpoint, and ask the operator's questions: does a missing engine fail loudly
and reach the dead-man switch, and can the engine be recreated, re-pinned and
protected with the supported command alone?
"""

import os
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

REPO = Path(__file__).resolve().parents[2]
LAUNCHER = REPO / "deploy" / "launchd" / "observatory-nightly-launcher.sh"
INSTALLER = REPO / "deploy" / "launchd" / "install-observatory-engine.sh"
EX_CONFIG = 78
FAKE_LOVSPOR = '#!/bin/bash\necho "lovspor $*"\necho "root=${LOVSPOR_OBSERVATORY_ROOT:-}"\nexit 3\n'


def _launch(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(LAUNCHER), *args],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", **env},
        check=False,
        timeout=60,
    )


class _Recorder(BaseHTTPRequestHandler):
    hits: ClassVar[list[tuple[str, str]]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length", "0"))
        self.hits.append((self.path, self.rfile.read(length).decode()))
        self.send_response(200)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def endpoint() -> Iterator[tuple[str, list[tuple[str, str]]]]:
    hits: ClassVar[list[tuple[str, str]]] = []
    handler = type("Handler", (_Recorder,), {"hits": hits})
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/ping/check-1222", hits
    server.shutdown()
    server.server_close()


def _closed_port_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/ping/gone"


def _engine(tmp_path: Path, *, venv: bool = True) -> Path:
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    if venv:
        binary = engine / ".venv" / "bin" / "lovspor"
        binary.parent.mkdir(parents=True)
        binary.write_text(FAKE_LOVSPOR, encoding="utf-8")
        binary.chmod(0o755)
    return engine


class TestLauncherHandsOver:
    def test_it_runs_the_engine_with_the_jobs_arguments_and_environment(
        self, tmp_path: Path
    ) -> None:
        engine = _engine(tmp_path)
        env = {"LOVSPOR_OBSERVATORY_ENGINE": str(engine), "LOVSPOR_OBSERVATORY_ROOT": "/arch"}

        done = _launch(env, "observatory", "nightly", "--catch-up")

        assert done.stdout.splitlines() == ["lovspor observatory nightly --catch-up", "root=/arch"]
        assert done.returncode == 3
        assert done.stderr == ""

    def test_argument_boundaries_are_preserved(self, tmp_path: Path) -> None:
        engine = _engine(tmp_path)
        binary = engine / ".venv" / "bin" / "lovspor"
        binary.write_text('#!/bin/bash\nprintf "<%s>\\n" "$@"\n', encoding="utf-8")

        done = _launch({"LOVSPOR_OBSERVATORY_ENGINE": str(engine)}, "two words", "", "*")

        assert done.returncode == 0
        assert done.stdout.splitlines() == ["<two words>", "<>", "<*>"]


class TestLauncherRefusesLoudly:
    def test_an_unset_engine_is_a_config_failure(self) -> None:
        done = _launch({})

        assert done.returncode == EX_CONFIG
        assert "ENGINE MISSING: LOVSPOR_OBSERVATORY_ENGINE is not set" in done.stderr

    def test_a_deleted_engine_names_its_path_and_the_repair(self, tmp_path: Path) -> None:
        gone = tmp_path / "observatory-engine"

        done = _launch({"LOVSPOR_OBSERVATORY_ENGINE": str(gone)})

        assert done.returncode == EX_CONFIG
        assert f"the engine checkout {gone} does not exist" in done.stderr
        assert "install-observatory-engine.sh" in done.stderr
        assert "no dead-man switch is armed" in done.stderr

    def test_a_directory_that_is_not_a_checkout_is_refused(self, tmp_path: Path) -> None:
        plain = tmp_path / "plain"
        plain.mkdir()

        done = _launch({"LOVSPOR_OBSERVATORY_ENGINE": str(plain)})

        assert done.returncode == EX_CONFIG
        assert f"{plain} is not a git checkout" in done.stderr

    def test_an_engine_without_its_virtualenv_asks_for_uv_sync(self, tmp_path: Path) -> None:
        engine = _engine(tmp_path, venv=False)

        done = _launch({"LOVSPOR_OBSERVATORY_ENGINE": str(engine)})

        assert done.returncode == EX_CONFIG
        assert "/.venv/bin/lovspor is missing or not executable" in done.stderr
        assert "uv sync --frozen" in done.stderr


class TestLauncherReachesTheDeadManSwitch:
    def test_a_missing_engine_pings_fail_with_the_reason(
        self, tmp_path: Path, endpoint: tuple[str, list[tuple[str, str]]]
    ) -> None:
        url, hits = endpoint
        gone = tmp_path / "gone"

        done = _launch(
            {"LOVSPOR_OBSERVATORY_ENGINE": str(gone), "LOVSPOR_OBSERVATORY_HEARTBEAT_URL": url}
        )

        assert done.returncode == EX_CONFIG
        assert [path for path, _ in hits] == ["/ping/check-1222/fail"]
        assert str(gone) in hits[0][1]
        assert "heartbeat: failure reported" in done.stderr

    def test_a_trailing_slash_does_not_become_a_double_slash(
        self, endpoint: tuple[str, list[tuple[str, str]]]
    ) -> None:
        url, hits = endpoint

        _launch({"LOVSPOR_OBSERVATORY_HEARTBEAT_URL": f"{url}/"})

        assert [path for path, _ in hits] == ["/ping/check-1222/fail"]

    def test_the_endpoint_is_never_printed(
        self, endpoint: tuple[str, list[tuple[str, str]]]
    ) -> None:
        url, _ = endpoint

        done = _launch({"LOVSPOR_OBSERVATORY_HEARTBEAT_URL": url})

        assert "check-1222" not in done.stdout + done.stderr

    def test_an_unreachable_switch_says_not_delivered_and_still_fails(self) -> None:
        done = _launch({"LOVSPOR_OBSERVATORY_HEARTBEAT_URL": _closed_port_url()})

        assert done.returncode == EX_CONFIG
        assert "heartbeat: NOT DELIVERED" in done.stderr


# --- the installer ---------------------------------------------------------


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.strip()


def _commit(cwd: Path, name: str) -> str:
    (cwd / name).write_text(name, encoding="utf-8")
    _git(cwd, "add", name)
    _git(cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", name)
    return _git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A clone of a bare remote whose ``main`` carries the real launcher."""
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(remote), str(clone))
    _git(clone, "checkout", "-q", "-b", "main")
    target = clone / "deploy" / "launchd" / LAUNCHER.name
    target.parent.mkdir(parents=True)
    shutil.copy2(LAUNCHER, target)
    _git(clone, "add", "deploy")
    _commit(clone, "base")
    _git(clone, "push", "-q", "-u", "origin", "main")
    return clone


@pytest.fixture
def fake_uv(tmp_path: Path) -> Path:
    """``uv`` on PATH that builds the one file the installer then runs."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    uv = bindir / "uv"
    uv.write_text(
        '#!/bin/bash\n[ "$*" = "sync --frozen" ] || exit 9\nmkdir -p .venv/bin\n'
        "printf '#!/bin/bash\\nexit 0\\n' > .venv/bin/lovspor\nchmod 755 .venv/bin/lovspor\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return bindir


def _install(
    repo: Path, fake_uv: Path, *args: str
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    engine = repo.parent / "ops" / "observatory-engine"
    launcher = repo.parent / "ops" / "bin" / "observatory-nightly"
    done = subprocess.run(
        [
            "/bin/bash",
            str(INSTALLER),
            "--repo",
            str(repo),
            "--engine",
            str(engine),
            "--launcher",
            str(launcher),
            *args,
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{fake_uv}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"},
        check=False,
        timeout=120,
    )
    return done, engine, launcher


def _locked(repo: Path, engine: Path) -> bool:
    blocks = _git(repo, "worktree", "list", "--porcelain").split("\n\n")
    mine = [b for b in blocks if b.splitlines()[0] == f"worktree {engine}"]
    return len(mine) == 1 and any(line.startswith("locked") for line in mine[0].splitlines())


class TestInstallerProvisions:
    def test_a_fresh_install_pins_locks_syncs_and_installs_the_launcher(
        self, repo: Path, fake_uv: Path
    ) -> None:
        done, engine, launcher = _install(repo, fake_uv)

        assert done.returncode == 0, done.stderr
        assert _git(engine, "rev-parse", "HEAD") == _git(repo, "rev-parse", "origin/main")
        assert _locked(repo, engine)
        assert launcher.read_bytes() == LAUNCHER.read_bytes()
        assert os.access(launcher, os.X_OK)
        assert os.access(engine / ".venv" / "bin" / "lovspor", os.X_OK)

    def test_the_engine_is_detached_not_on_a_branch(self, repo: Path, fake_uv: Path) -> None:
        _, engine, _ = _install(repo, fake_uv)

        branch = subprocess.run(
            ["git", "-C", str(engine), "symbolic-ref", "-q", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert branch.returncode == 1

    def test_a_second_run_changes_nothing_and_succeeds(self, repo: Path, fake_uv: Path) -> None:
        _install(repo, fake_uv)
        done, engine, _ = _install(repo, fake_uv)

        assert done.returncode == 0, done.stderr
        assert _locked(repo, engine)

    def test_a_deleted_engine_is_recreated_by_the_same_command(
        self, repo: Path, fake_uv: Path
    ) -> None:
        """The #1222 night: the directory is gone, its locked entry is not."""
        _, engine, _ = _install(repo, fake_uv)
        shutil.rmtree(engine)

        done, engine, _ = _install(repo, fake_uv)

        assert done.returncode == 0, done.stderr
        assert "created" in done.stdout
        assert os.access(engine / ".venv" / "bin" / "lovspor", os.X_OK)
        assert _locked(repo, engine)

    def test_the_lock_survives_a_prune_and_a_plain_remove(self, repo: Path, fake_uv: Path) -> None:
        _, engine, _ = _install(repo, fake_uv)

        _git(repo, "worktree", "prune")
        remove = subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(engine)],
            capture_output=True,
            text=True,
            check=False,
        )

        assert remove.returncode != 0
        assert engine.is_dir()

    def test_a_merged_commit_moves_the_pin(self, repo: Path, fake_uv: Path) -> None:
        _, engine, _ = _install(repo, fake_uv)
        newer = _commit(repo, "next")
        _git(repo, "push", "-q", "origin", "main")

        done, _, _ = _install(repo, fake_uv, "--commit", newer)

        assert done.returncode == 0, done.stderr
        assert _git(engine, "rev-parse", "HEAD") == newer


class TestInstallerRefuses:
    def test_a_failed_smoke_check_does_not_install_the_launcher(
        self, repo: Path, fake_uv: Path
    ) -> None:
        uv = fake_uv / "uv"
        uv.write_text(
            '#!/bin/bash\nmkdir -p .venv/bin\nprintf "#!/bin/bash\\nexit 7\\n" '
            "> .venv/bin/lovspor\nchmod 755 .venv/bin/lovspor\n",
            encoding="utf-8",
        )

        done, engine, launcher = _install(repo, fake_uv)

        assert done.returncode == 1
        assert f"{engine}/.venv/bin/lovspor does not start" in done.stderr
        assert not launcher.exists()

    def test_the_shadow_ci_check_never_stops_the_install(self, repo: Path, fake_uv: Path) -> None:
        """P0 shadow: the published-SHA check only logs. Here the engine has no
        Python to run it, and the pin still lands."""
        checker = repo / "scripts" / "ci" / "published_sha.py"
        checker.parent.mkdir(parents=True)
        checker.write_text("raise SystemExit(1)\n", encoding="utf-8")
        _git(repo, "add", "scripts")
        _commit(repo, "checker")
        _git(repo, "push", "-q", "origin", "main")
        done, _engine, launcher = _install(repo, fake_uv)
        assert done.returncode == 0, done.stderr
        assert "published-sha observatory: check did not run" in done.stderr
        assert launcher.is_file()

    def test_a_commit_not_on_origin_main(self, repo: Path, fake_uv: Path) -> None:
        unpushed = _commit(repo, "local-only")

        done, engine, launcher = _install(repo, fake_uv, "--commit", unpushed)

        assert done.returncode == 1
        assert "is not on origin/main" in done.stderr
        assert not engine.exists()
        assert not launcher.exists()

    def test_an_engine_with_local_changes(self, repo: Path, fake_uv: Path) -> None:
        _, engine, _ = _install(repo, fake_uv)
        (engine / "base").write_text("edited", encoding="utf-8")

        done, _, _ = _install(repo, fake_uv)

        assert done.returncode == 1
        assert "has local changes" in done.stderr

    def test_a_relative_engine_path(self, repo: Path) -> None:
        done = subprocess.run(
            ["/bin/bash", str(INSTALLER), "--repo", str(repo), "--engine", "rel/engine"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

        assert done.returncode == 1
        assert "--engine must be an absolute path" in done.stderr
