import io
import threading
from pathlib import Path

from harbor_fairness_agent.progress import ProgressReporter


def _lines(stream: io.StringIO) -> list[str]:
    return stream.getvalue().splitlines()


def test_running_emits_bracketed_task_name():
    out = io.StringIO()
    ProgressReporter(out).running("task-a")
    assert _lines(out) == ["[task-a] running"]


def test_finished_passed_includes_elapsed_seconds():
    out = io.StringIO()
    ProgressReporter(out).finished("task-a", rc=0, elapsed_s=37.4, log_path=Path("/tmp/x.log"))
    assert _lines(out) == ["[task-a] passed (37s)"]


def test_finished_failed_includes_rc_elapsed_and_log_path():
    out = io.StringIO()
    log = Path("/tmp/jobs/job-x/task-b.cli.log")
    ProgressReporter(out).finished("task-b", rc=2, elapsed_s=41.9, log_path=log)
    assert _lines(out) == [f"[task-b] failed rc=2 (41s) — log: {log}"]


def test_elapsed_truncates_not_rounds():
    out = io.StringIO()
    ProgressReporter(out).finished("t", rc=0, elapsed_s=37.9, log_path=Path("/x"))
    assert _lines(out) == ["[t] passed (37s)"]


def test_summary_reports_passed_failed_and_job_dir():
    out = io.StringIO()
    ProgressReporter(out).summary(passed=7, total=10, job_dir=Path("/jobs/fairness-1"))
    assert _lines(out) == ["fairness: 7/10 passed, 3 failed (job: /jobs/fairness-1)"]


def test_summary_all_passed():
    out = io.StringIO()
    ProgressReporter(out).summary(passed=3, total=3, job_dir=Path("/jobs/j"))
    assert _lines(out) == ["fairness: 3/3 passed, 0 failed (job: /jobs/j)"]


def test_default_stream_is_stderr(capsys):
    ProgressReporter().running("task-a")
    captured = capsys.readouterr()
    assert captured.err == "[task-a] running\n"
    assert captured.out == ""


def test_concurrent_emits_do_not_interleave_within_a_line():
    out = io.StringIO()
    reporter = ProgressReporter(out)

    def worker(name: str) -> None:
        for _ in range(50):
            reporter.running(name)

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    lines = _lines(out)
    assert len(lines) == 8 * 50
    assert all(line.startswith("[t") and line.endswith("] running") for line in lines)
