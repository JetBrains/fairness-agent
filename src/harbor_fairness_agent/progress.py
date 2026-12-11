import sys
import threading
from pathlib import Path
from typing import TextIO


class ProgressReporter:
    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stderr
        self._lock = threading.Lock()

    def running(self, task_name: str) -> None:
        self._emit(f"[{task_name}] running")

    def finished(
        self, task_name: str, rc: int, elapsed_s: float, log_path: Path
    ) -> None:
        secs = int(elapsed_s)
        if rc == 0:
            self._emit(f"[{task_name}] passed ({secs}s)")
        else:
            self._emit(
                f"[{task_name}] failed rc={rc} ({secs}s) — log: {log_path}"
            )

    def summary(self, passed: int, total: int, job_dir: Path) -> None:
        failed = total - passed
        self._emit(
            f"fairness: {passed}/{total} passed, {failed} failed (job: {job_dir})"
        )

    def _emit(self, line: str) -> None:
        with self._lock:
            print(line, file=self._stream, flush=True)
