"""Integration test for capturing test output and the agent diff to files
instead of inlining them in the hint prompt.

Uses a stand-in ``test.sh`` that fails with a ~400KB log, plus a coding
action that produces a ~200KB diff. Inlining either in the prompt overruns
the container's exec argument-length limit, which is the failure this
capture-to-file path exists to avoid — so the test asserts both that the
prompt stays small enough to pass as a shell argument *and* that the files
it points at hold the untruncated content.
"""

import shlex
from pathlib import Path

import pytest
from harbor.environments.docker.docker import DockerEnvironment

from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.hint_io import (
    diff_capture_path,
    stderr_capture_path,
    stdout_capture_path,
)
from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator
from harbor_fairness_agent.recording import IterationRecorder
from tests.fakes import (
    FakeAction,
    FakeResumableAgent,
    canned_analysis_json,
    make_fake_coding,
    noop_action,
    write_analysis_payload,
)

pytestmark = pytest.mark.integration

_NOISY_TESTS = Path(__file__).parent.parent / "fixtures" / "noisy-tests"

_MAX_PROMPT_CHARS = 10_000


def _big_diff_action() -> FakeAction:
    """Appends ~200KB to a tracked file. Tracked, because ``git diff HEAD``
    does not report untracked ones.
    """

    async def _action(env: DockerEnvironment, _instruction: str) -> None:
        result = await env.exec(
            command=(
                "{ echo '# DIFF_HEAD'; "
                "python3 -c \"print('# ' + 'D' * 200000)\"; "
                "echo '# DIFF_TAIL'; } >> pydantic/__init__.py"
            )
        )
        if result.return_code != 0:
            raise RuntimeError(f"_big_diff_action failed: {result.stderr}")

    return _action


def _prompt_probe_action(failures: list[str]) -> FakeAction:
    """Runs in the container at the moment the hint agent is invoked, with
    the rendered prompt as its instruction. Collects assertion failures
    rather than raising, so a break surfaces as a readable test failure
    instead of an orchestrator crash.
    """

    async def _action(env: DockerEnvironment, instruction: str) -> None:
        stdout_path = stdout_capture_path(0)
        stderr_path = stderr_capture_path(0)
        diff_path = diff_capture_path(0)

        for path in (stdout_path, stderr_path, diff_path):
            if path not in instruction:
                failures.append(f"prompt does not mention {path}")

        if len(instruction) > _MAX_PROMPT_CHARS:
            failures.append(
                f"prompt is {len(instruction)} chars, expected under "
                f"{_MAX_PROMPT_CHARS} — content is being inlined again"
            )
        for char, what in (("S", "stdout"), ("E", "stderr"), ("D", "diff")):
            if char * 100 in instruction:
                failures.append(f"prompt contains the inlined {what}")

        # The real wrappers hand the prompt to the inner CLI as a shell
        # argument inside the container. An oversized prompt fails here with
        # "Argument list too long" — the original bug.
        passed_as_arg = await env.exec(
            command=f"printf '%s' {shlex.quote(instruction)} | wc -c"
        )
        if passed_as_arg.return_code != 0:
            failures.append(
                f"prompt could not be passed as a shell argument: "
                f"exit={passed_as_arg.return_code} {passed_as_arg.stderr!r}"
            )

        for path, markers in (
            (stdout_path, ("STDOUT_HEAD", "STDOUT_TAIL")),
            (stderr_path, ("STDERR_HEAD", "STDERR_TAIL")),
            (diff_path, ("DIFF_HEAD", "DIFF_TAIL")),
        ):
            cat = await env.exec(command=f"cat {shlex.quote(path)}")
            if cat.return_code != 0:
                failures.append(f"{path} is missing: {cat.stderr!r}")
                continue
            for marker in markers:
                if marker not in (cat.stdout or ""):
                    failures.append(f"{path} is missing {marker}")

        await write_analysis_payload(env, canned_analysis_json())

    return _action


async def test_full_output_and_diff_land_in_files_the_prompt_points_at(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    failures: list[str] = []
    coding = make_fake_coding(
        actions=[_big_diff_action(), noop_action()],
        logs_dir=tmp_path / "coding",
    )
    hint = HintAgent(
        inner=FakeResumableAgent(
            actions=[_prompt_probe_action(failures)],
            logs_dir=tmp_path / "hint",
        )
    )

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve",
        max_iterations=2,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=_NOISY_TESTS,
    ).run()

    assert not failures, "\n".join(failures)
    assert result.passed is False

    # The read-back path still hands the recorder the whole log and diff,
    # not just what fits in a shell argument.
    iteration_dir = tmp_path / "iterations" / "0"
    for filename, markers in (
        ("test-stdout.txt", ("STDOUT_HEAD", "STDOUT_TAIL")),
        ("test-stderr.txt", ("STDERR_HEAD", "STDERR_TAIL")),
        ("diff.patch", ("DIFF_HEAD", "DIFF_TAIL")),
    ):
        recorded = (iteration_dir / filename).read_text()
        for marker in markers:
            assert marker in recorded, f"{filename} is missing {marker}"
