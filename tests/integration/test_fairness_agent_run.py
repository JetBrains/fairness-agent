"""End-to-end integration tests for the fairness agent, run through a real
``harbor run`` subprocess.

The agent class is the real :class:`FairnessAgent` (wrapped by
``SolutionUploadingFairnessAgent`` only to upload ``/solution`` in setup,
since Harbor's verifier would otherwise upload ``/tests`` after the agent
finishes). The agent pair (coding + hint fakes) is wired via
``inner_agent_kind`` using the import-path form supported by
:func:`harbor_fairness_agent.factory.build_agent_pair`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_TASK_DIR = PROJECT_ROOT / "tests" / "fixtures" / "example-task"

_TEST_AGENT_IMPORT_PATH = (
    "tests.fixtures.fake_fairness_agent:SolutionUploadingFairnessAgent"
)


def _run_harbor_trial(
    kind: str, jobs_dir: Path
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    # Make ``tests.fixtures.*`` importable in the harbor subprocess.
    env["PYTHONPATH"] = (
        str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    )
    harbor_bin = Path(sys.executable).parent / "harbor"
    return subprocess.run(
        [
            str(harbor_bin),
            "run",
            "-p",
            str(EXAMPLE_TASK_DIR),
            "-a",
            _TEST_AGENT_IMPORT_PATH,
            "--ak",
            f"inner_agent_kind={kind}",
            "--ak",
            "max_iterations=10",
            "--disable-verification",
            "--timeout-multiplier",
            "20",
            "--jobs-dir",
            str(jobs_dir),
            "--job-name",
            EXAMPLE_TASK_DIR.name,
            "--yes",
        ],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        cwd=str(PROJECT_ROOT),
        timeout=300,
    )


def _job_summary(jobs_dir: Path) -> dict:
    job_dirs = [d for d in jobs_dir.iterdir() if d.is_dir()]
    assert len(job_dirs) == 1, f"expected 1 job dir, got {job_dirs}"

    trial_dirs = [d for d in job_dirs[0].iterdir() if d.is_dir()]
    assert len(trial_dirs) == 1, f"expected 1 trial dir, got {trial_dirs}"

    summary = trial_dirs[0] / "artifacts" / "iterations" / "summary.json"
    assert summary.exists(), f"summary.json missing at {summary}"
    return json.loads(summary.read_text())


def test_harbor_trial_recovers_after_one_hint(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"

    result = _run_harbor_trial(kind="tests.fixtures.fake_factories:make_recovering_pair", jobs_dir=jobs_dir)

    assert result.returncode == 0, result.stderr

    output = (result.stdout or "") + (result.stderr or "")
    assert "AgentTimeoutError" not in output, output
    summary = _job_summary(jobs_dir)
    assert summary["passed"] is True
    assert summary["iterations"] == 2


