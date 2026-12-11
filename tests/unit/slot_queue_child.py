"""One deep-gate slot waiter in its own process, driven by test_quality_slot_queue.py (#1286).

argv: slot directory, slot count, poll seconds, hold seconds (negative: hold
until a line arrives on stdin), and optionally the queue's stall seconds.
Prints ``got <slot> <time>`` once it holds a slot and ``released <time>`` after.
"""

import signal
import sys
import time
from pathlib import Path

QUALITY = Path(__file__).resolve().parents[2] / "scripts" / "quality"
sys.path.insert(0, str(QUALITY))

import run_suite  # noqa: E402


def _configure(argv: list[str]) -> None:
    # A shell's background job starts with SIGINT ignored, and Python then keeps
    # it ignored; the cancellation tests need Ctrl-C's real behaviour.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    queue = getattr(run_suite, "slot_queue", None)
    if queue is not None and len(argv) > 5:
        queue.STALL_SECONDS = float(argv[5])
    getattr(run_suite, "install_termination", lambda: None)()


def main(argv: list[str]) -> int:
    directory, count, poll, hold = Path(argv[1]), int(argv[2]), float(argv[3]), float(argv[4])
    _configure(argv)
    handle = run_suite.acquire_slot(directory, count, poll=poll)
    print(f"got {Path(handle.name).name} {time.time()}", flush=True)
    if hold < 0:
        sys.stdin.readline()
    else:
        time.sleep(hold)
    handle.close()
    print(f"released {time.time()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
