"""Integration tests for the :class:`Orchestrator` against the real Docker env.

We use the fakes from ``tests.fakes`` (which themselves wrap a Harbor
``BaseAgent`` subclass) to drive deterministic scenarios; the env, git,
and ``test.sh`` are all real.
"""

import json
import shlex
from pathlib import Path

import pytest
from harbor.environments.docker.docker import DockerEnvironment

from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator
from harbor_fairness_agent.protocols import (
    Classification,
    PassAnalysisMode,
    UsageMetrics,
)
from harbor_fairness_agent.recording import IterationRecorder
from tests.fakes import (
    FakeAction,
    FakeResumableAgent,
    apply_patch_action,
    apply_patch_only_file_action,
    apply_patch_revert_file_action,
    canned_analysis_json,
    make_fake_coding,
    make_fake_hint,
    noop_action,
    write_analysis_payload,
)

pytestmark = pytest.mark.integration

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "example-task"


async def _upload_solution(env: DockerEnvironment) -> None:
    await env.upload_dir(source_dir=_FIXTURES / "solution", target_dir="/solution")


async def _upload_tests(env: DockerEnvironment) -> None:
    await env.upload_dir(source_dir=_FIXTURES / "tests", target_dir="/tests")


async def _read_repo_file(env: DockerEnvironment, path: str) -> str:
    """Read a file relative to the container's WORKDIR (the agent's repo)."""
    res = await env.exec(command=f"cat {shlex.quote(path)}")
    assert res.return_code == 0, f"cat failed: {res.stderr}"
    return res.stdout or ""


async def test_loop_passes_when_initial_run_is_correct(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    """Apply the oracle patch on iteration 0 → tests pass on iteration 0."""
    coding = make_fake_coding(
        actions=[apply_patch_action("/solution/pr-644.patch")],
        logs_dir=tmp_path / "coding",
    )
    hint = make_fake_hint(analyses=[], logs_dir=tmp_path / "hint")

    await _upload_solution(example_task_env)
    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=2,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=(_FIXTURES / "tests")
    ).run()

    assert result.passed is True
    assert result.iterations == 1
    assert hint.received == []  # never asked for a hint
    assert (tmp_path / "iterations" / "0" / "diff.patch").exists()


_PASS_ANALYSIS = canned_analysis_json(
    problem_diagnosis="TESTS OK: the tests cover the requested behavior",
    hint="must be dropped",
    instruction_analysis="everything the tests check is stated",
    classification="fair_task",
)

_FAIL_ANALYSIS = canned_analysis_json(
    problem_diagnosis="one file is missing",
    hint="Finish the change.",
    instruction_analysis="instruction is clear",
    classification="agent_mistake",
)


@pytest.mark.parametrize("mode", [PassAnalysisMode.FIRST, PassAnalysisMode.ANY])
async def test_first_attempt_pass_is_analyzed_when_enabled(
    tmp_path: Path, example_task_env: DockerEnvironment, mode: PassAnalysisMode
) -> None:
    coding = make_fake_coding(
        actions=[apply_patch_action("/solution/pr-644.patch")],
        logs_dir=tmp_path / "coding",
    )
    hint = make_fake_hint(analyses=[_PASS_ANALYSIS], logs_dir=tmp_path / "hint")

    await _upload_solution(example_task_env)

    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=1,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=IterationRecorder(tmp_path / "iterations"),
        tests_dir=(_FIXTURES / "tests"),
        analyze_passing_attempt=mode,
    ).run()

    assert result.passed is True
    assert result.iterations == 1
    assert hint.received == []
    assert len(hint.received_passes) == 1
    assert [a.classification for a in result.analyses] == [Classification.FAIR_TASK]
    assert result.analyses[0].hint == ""
    assert result.attempts[0].analysis is result.analyses[0]
    payload = json.loads(
        (tmp_path / "iterations" / "0" / "analysis.json").read_text()
    )
    assert payload["classification"] == "fair_task"
    assert payload["hint"] == ""
    # The agent's work survives the analysis turn and the test patch is gone.
    status = await example_task_env.exec(command="git status --porcelain")
    diff = await example_task_env.exec(command="git diff HEAD")
    assert (diff.stdout or "").strip() == result.final_diff.strip()
    assert "??" not in (status.stdout or "")


async def _analyze_first_attempt_pass(
    tmp_path: Path, env: DockerEnvironment, hint_payloads: list[str]
):
    coding = make_fake_coding(
        actions=[apply_patch_action("/solution/pr-644.patch")],
        logs_dir=tmp_path / "coding",
    )
    hint = make_fake_hint(analyses=hint_payloads, logs_dir=tmp_path / "hint")
    await _upload_solution(env)
    result = await Orchestrator(
        env=env,
        instruction="solve the task",
        max_iterations=1,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=IterationRecorder(tmp_path / "iterations"),
        tests_dir=(_FIXTURES / "tests"),
        analyze_passing_attempt=PassAnalysisMode.FIRST,
    ).run()
    return result, hint


async def test_pass_analysis_retries_after_malformed_json(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    result, hint = await _analyze_first_attempt_pass(
        tmp_path, example_task_env, ["this is not json {{{", _PASS_ANALYSIS]
    )

    assert result.passed is True
    assert len(hint.received_passes) == 1
    assert hint._inner.calls == ["resume", "resume"]
    assert len(hint.usages) == 2
    assert result.analyses[0].classification == Classification.FAIR_TASK


async def test_pass_analysis_never_reports_agent_mistake(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    result, _ = await _analyze_first_attempt_pass(
        tmp_path,
        example_task_env,
        [canned_analysis_json(classification="agent_mistake")],
    )

    assert result.passed is True
    assert result.analyses[0].classification == Classification.UNSURE


@pytest.mark.parametrize(
    ("mode", "expect_pass_analysis"),
    [(PassAnalysisMode.FIRST, False), (PassAnalysisMode.ANY, True)],
)
async def test_later_pass_is_analyzed_only_in_any_mode(
    tmp_path: Path,
    example_task_env: DockerEnvironment,
    mode: PassAnalysisMode,
    expect_pass_analysis: bool,
) -> None:
    coding = make_fake_coding(
        actions=[
            apply_patch_revert_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
            apply_patch_only_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
        ],
        logs_dir=tmp_path / "coding",
    )
    hint = make_fake_hint(
        analyses=[_FAIL_ANALYSIS, _PASS_ANALYSIS], logs_dir=tmp_path / "hint"
    )

    await _upload_solution(example_task_env)

    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=3,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=IterationRecorder(tmp_path / "iterations"),
        tests_dir=(_FIXTURES / "tests"),
        analyze_passing_attempt=mode,
    ).run()

    assert result.passed is True
    assert result.iterations == 2
    assert len(hint.received) == 1
    pass_dir = tmp_path / "iterations" / "1"
    if expect_pass_analysis:
        assert [a.classification for a in result.analyses] == [
            Classification.AGENT_MISTAKE,
            Classification.FAIR_TASK,
        ]
        _, attempt, previous = hint.received_passes[0]
        assert attempt.iteration == 1
        assert [a.hint for a in previous] == ["Finish the change."]
        assert (pass_dir / "analysis.json").exists()
    else:
        assert hint.received_passes == []
        assert len(result.analyses) == 1
        assert not (pass_dir / "analysis.json").exists()


async def test_loop_recovers_after_one_hint(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    """Iteration 0 applies the oracle patch but reverts a critical file
    (tests fail — near-miss attempt). Iteration 1 applies the full oracle
    patch (tests pass).
    """
    coding_usages = [
        UsageMetrics(input_tokens=100, output_tokens=10, cost_usd=0.1),
        UsageMetrics(input_tokens=200, output_tokens=20, cost_usd=0.2),
    ]
    coding = make_fake_coding(
        actions=[
            apply_patch_revert_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
            apply_patch_only_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
        ],
        logs_dir=tmp_path / "coding",
        usages=coding_usages,
    )
    hint = make_fake_hint(
        analyses=[
            canned_analysis_json(
                problem_diagnosis="agent did nothing on the first turn",
                hint="Apply the oracle solution patch.",
                instruction_analysis="instruction is clear; agent skipped it",
                classification="agent_mistake",
            ),
        ],
        logs_dir=tmp_path / "hint",
        # Distinct from the coding usages — must never show up in attempts.
        usages=[UsageMetrics(input_tokens=999999, cost_usd=99.0)],
    )

    await _upload_solution(example_task_env)
    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=3,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=(_FIXTURES / "tests")
    ).run()

    assert result.passed is True, f"expected pass, got: {result}"
    assert result.iterations == 2
    assert len(hint.received) == 1
    assert (tmp_path / "iterations" / "0" / "hint.md").exists()
    assert (tmp_path / "iterations" / "0" / "diff.patch").exists()
    assert (tmp_path / "iterations" / "1" / "diff.patch").exists()

    # Usage recorded per iteration comes from the coding runs only — the
    # hint agent's (deliberately outrageous) usage must not appear.
    assert [a.usage for a in result.attempts] == coding_usages
    for i, expected in enumerate(coding_usages):
        recorded = json.loads(
            (tmp_path / "iterations" / str(i) / "usage.json").read_text()
        )
        assert recorded["iteration"] == i
        assert recorded["agent"] == "coding"
        assert recorded["usage"]["input_tokens"] == expected.input_tokens
        assert recorded["usage"]["cost_usd"] == expected.cost_usd

    recorder.write_summary(result)
    summary = json.loads((tmp_path / "iterations" / "summary.json").read_text())
    assert summary["usage_totals"]["input_tokens"] == 300
    assert summary["usage_totals"]["cost_usd"] == 0.1 + 0.2


async def test_loop_recovers_when_hint_agent_first_writes_malformed_json(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    coding = make_fake_coding(
        actions=[
            apply_patch_revert_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
            apply_patch_only_file_action(
                "/solution/pr-644.patch", "pydantic/main.py"
            ),
        ],
        logs_dir=tmp_path / "coding",
    )
    hint = make_fake_hint(
        analyses=[
            "this is not json {{{",
            canned_analysis_json(
                problem_diagnosis="agent reverted a critical file",
                hint="Apply the full oracle patch.",
                instruction_analysis="instruction is clear",
                classification="agent_mistake",
            ),
        ],
        logs_dir=tmp_path / "hint",
    )

    await _upload_solution(example_task_env)
    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=3,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=(_FIXTURES / "tests")
    ).run()

    assert result.passed is True, f"expected pass, got: {result}"
    assert result.iterations == 2
    assert len(hint.received) == 1
    recovered = result.analyses[0]
    assert recovered.hint == "Apply the full oracle patch."
    assert recovered.classification == Classification.AGENT_MISTAKE
    assert (tmp_path / "iterations" / "0" / "hint.md").exists()


async def test_loop_exhausts_max_iterations_when_always_failing(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    coding = make_fake_coding(
        actions=[noop_action(), noop_action()], logs_dir=tmp_path / "coding"
    )
    hint = make_fake_hint(
        analyses=[
            canned_analysis_json(hint="try harder", classification="unsure"),
            canned_analysis_json(hint="try even harder", classification="unsure"),
        ],
        logs_dir=tmp_path / "hint",
    )

    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve the task",
        max_iterations=2,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=(_FIXTURES / "tests")
    ).run()

    assert result.passed is False
    assert result.iterations == 2
    # The last iteration is a verdict — no hint is produced for it.
    assert len(hint.received) == 1


async def test_stash_invariant_preserves_agent_changes(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    """After a failed iteration, the agent's working tree must be intact."""
    # ``pydantic/__init__.py`` is a Python module untouched by both the
    # solution patch (HISTORY.rst, pydantic/env_settings.py, pydantic/main.py)
    # and the test patch (tests/test_edge_cases.py), so a sentinel comment
    # there has no functional effect and won't conflict with stash/reset.
    sentinel = "# fairness-sentinel-marker"
    sentinel_file = "pydantic/__init__.py"

    async def _write_marker(env, _instruction):
        cmd = f"echo {shlex.quote(sentinel)} >> {sentinel_file}"
        result = await env.exec(command=cmd)
        assert result.return_code == 0

    async def _verify_then_apply(env, _instruction):
        # Before this action runs, the prior action's marker must still be in the file.
        cat = await env.exec(command=f"cat {sentinel_file}")
        assert sentinel in (cat.stdout or ""), (
            "stash invariant broken: previous action's marker is gone"
        )
        # Now apply the oracle patch on top.
        result = await env.exec(command="git apply /solution/pr-644.patch")
        assert result.return_code == 0

    coding = make_fake_coding(
        actions=[_write_marker, _verify_then_apply], logs_dir=tmp_path / "coding"
    )
    hint = make_fake_hint(
        analyses=[
            canned_analysis_json(
                hint="apply the patch", classification="agent_mistake"
            ),
        ],
        logs_dir=tmp_path / "hint",
    )

    await _upload_solution(example_task_env)
    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    result = await Orchestrator(
        env=example_task_env,
        instruction="solve",
        max_iterations=3,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir=(_FIXTURES / "tests")
    ).run()

    assert result.passed is True

    # And the sentinel survives until the end (since the agent's tree is restored).
    final = await _read_repo_file(example_task_env, f"/repo/{sentinel_file}")
    assert sentinel in final


def _probe_test_patch_action(visible_calls: list[bool]) -> FakeAction:
    """Action that records whether the test patch is applied to the working
    tree at the moment the action runs, then writes a stub analysis JSON.
    Used to assert the hint agent runs while the post-test tree is visible.
    """

    async def _action(env, _instruction: str) -> None:
        # The example-task's test.sh patches ``tests/test_edge_cases.py``.
        # ``git diff --quiet HEAD -- <file>`` exits 1 iff the file differs
        # from HEAD. If the test patch is in effect, exit code is 1.
        result = await env.exec(
            "git diff --quiet HEAD -- tests/test_edge_cases.py",
        )
        visible_calls.append(result.return_code == 1)
        await write_analysis_payload(
            env,
            canned_analysis_json(classification=Classification.UNSURE.value),
        )

    return _action


async def test_hint_agent_sees_test_patch_applied(
    tmp_path: Path, example_task_env: DockerEnvironment
) -> None:
    """The hint agent must run with the test patch still applied so it can
    inspect the failing tests / patched files.
    """
    coding = make_fake_coding(
        actions=[noop_action(), noop_action()], logs_dir=tmp_path / "coding"
    )
    visible_calls: list[bool] = []
    hint = HintAgent(
        inner=FakeResumableAgent(
            actions=[_probe_test_patch_action(visible_calls)] * 2,
            logs_dir=tmp_path / "hint",
        )
    )

    await _upload_tests(example_task_env)

    recorder = IterationRecorder(tmp_path / "iterations")
    await Orchestrator(
        env=example_task_env,
        instruction="solve",
        max_iterations=2,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=recorder,
        tests_dir = (_FIXTURES / "tests")
    ).run()

    assert visible_calls, "hint agent was never invoked"
    assert visible_calls[0], (
        "hint agent ran without the test patch applied — the tree was "
        "rolled back before produce_analysis was called"
    )
