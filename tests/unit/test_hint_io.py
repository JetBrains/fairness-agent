from dataclasses import dataclass

import pytest

from harbor_fairness_agent.hint_io import (
    ANALYSIS_OUTPUT_PATH,
    AnalysisParseError,
    consume_analysis,
    diff_capture_path,
    render_analysis_prompt,
    render_pass_analysis_prompt,
    render_retry_prompt,
    stderr_capture_path,
    stdout_capture_path,
)
from harbor_fairness_agent.protocols import (
    AgentAttempt,
    Classification,
    FairnessAnalysis,
    TestResult,
)


@dataclass
class _FakeExecResult:
    stdout: str
    return_code: int = 0
    stderr: str = ""


class _FakeEnv:
    def __init__(self, cat_stdout: str) -> None:
        self._cat_stdout = cat_stdout
        self.commands: list[str] = []

    async def exec(self, command: str, **_: object) -> _FakeExecResult:
        self.commands.append(command)
        if command.startswith("cat "):
            return _FakeExecResult(stdout=self._cat_stdout)
        return _FakeExecResult(stdout="")


def _attempt(
    stdout: str = "",
    stderr: str = "",
    diff: str = "",
    iteration: int = 0,
) -> AgentAttempt:
    return AgentAttempt(
        iteration=iteration,
        diff=diff,
        test_result=TestResult(
            passed=False, return_code=1, stdout=stdout, stderr=stderr
        ),
    )


def _analysis(iteration: int, hint: str) -> FairnessAnalysis:
    return FairnessAnalysis(
        problem_diagnosis="diag",
        hint=hint,
        instruction_analysis="ia",
        classification=Classification.AGENT_MISTAKE,
        iteration=iteration,
    )


def test_render_first_iteration_has_no_prior_hints_marker() -> None:
    out = render_analysis_prompt(_attempt(), previous_analyses=[])
    assert "(none yet — this is the first hint)" in out


def test_render_lists_previous_hints_with_full_text() -> None:
    out = render_analysis_prompt(
        _attempt(),
        previous_analyses=[
            _analysis(0, "missing null check"),
            _analysis(1, "should also handle dataclasses"),
        ],
    )
    assert "- Iteration 0: missing null check" in out
    assert "- Iteration 1: should also handle dataclasses" in out


def test_render_empty_diff_marker() -> None:
    out = render_analysis_prompt(_attempt(diff=""), previous_analyses=[])
    assert "made no changes at all" in out
    assert diff_capture_path(0) not in out


def test_render_points_at_this_iterations_capture_files() -> None:
    out = render_analysis_prompt(
        _attempt(diff="d", iteration=3), previous_analyses=[]
    )
    assert stdout_capture_path(3) in out
    assert stderr_capture_path(3) in out
    assert diff_capture_path(3) in out
    assert stdout_capture_path(2) not in out


def test_render_never_inlines_test_output_or_diff() -> None:
    out = render_analysis_prompt(
        _attempt(stdout="S" * 50_000, stderr="E" * 50_000, diff="D" * 50_000),
        previous_analyses=[],
    )
    assert "S" * 100 not in out
    assert "E" * 100 not in out
    assert "D" * 100 not in out
    assert len(out) < 5_000


def test_render_fills_all_template_placeholders() -> None:
    out = render_analysis_prompt(
        _attempt(stdout="o", stderr="e", diff="d"),
        previous_analyses=[_analysis(0, "h")],
    )
    for placeholder in (
        "{test_stdout_path}",
        "{test_stderr_path}",
        "{test_exit_code}",
        "{diff_note}",
        "{previous_hints}",
        "{output_path}",
    ):
        assert placeholder not in out


def test_render_bakes_in_canonical_output_path() -> None:
    out = render_analysis_prompt(_attempt(), previous_analyses=[])
    assert ANALYSIS_OUTPUT_PATH in out


async def test_consume_analysis_parses_well_formed_payload() -> None:
    payload = (
        '{"problem_diagnosis": "d", "hint": "h", '
        '"instruction_analysis": "ia", "classification": "agent_mistake"}'
    )
    env = _FakeEnv(cat_stdout=payload)
    analysis = await consume_analysis(env, iteration=2)
    assert analysis.iteration == 2
    assert analysis.hint == "h"
    assert analysis.classification == Classification.AGENT_MISTAKE


async def test_consume_analysis_raises_on_unparseable_json() -> None:
    env = _FakeEnv(cat_stdout="this is not json {{{")
    with pytest.raises(AnalysisParseError, match="could not parse JSON"):
        await consume_analysis(env, iteration=0)


async def test_consume_analysis_raises_on_non_object_root() -> None:
    env = _FakeEnv(cat_stdout="[1, 2, 3]")
    with pytest.raises(AnalysisParseError, match="expected JSON object"):
        await consume_analysis(env, iteration=0)


async def test_consume_analysis_raises_when_field_has_wrong_type() -> None:
    env = _FakeEnv(cat_stdout='{"problem_diagnosis": [1, 2, 3]}')
    with pytest.raises(AnalysisParseError, match="did not match the expected shape"):
        await consume_analysis(env, iteration=0)


async def test_consume_analysis_raises_when_iteration_collides_with_payload() -> None:
    env = _FakeEnv(cat_stdout='{"iteration": 7, "hint": "h"}')
    with pytest.raises(AnalysisParseError, match="did not match the expected shape"):
        await consume_analysis(env, iteration=0)


def _passing_attempt(iteration: int = 0) -> AgentAttempt:
    return AgentAttempt(
        iteration=iteration,
        diff="d",
        test_result=TestResult(passed=True, return_code=0, stdout="", stderr=""),
    )


def test_render_pass_prompt_points_at_capture_files_and_output_path() -> None:
    out = render_pass_analysis_prompt(_passing_attempt(2), previous_analyses=[])
    assert stdout_capture_path(2) in out
    assert stderr_capture_path(2) in out
    assert diff_capture_path(2) in out
    assert ANALYSIS_OUTPUT_PATH in out
    assert "fair_task" in out
    assert "agent_mistake" not in out
    assert "without any hint" in out
    assert "{" not in out.replace('{"problem_diagnosis"', "")


def test_render_pass_prompt_lists_previous_hints() -> None:
    out = render_pass_analysis_prompt(
        _passing_attempt(1), previous_analyses=[_analysis(0, "missing null check")]
    )
    assert "- Iteration 0: missing null check" in out
    assert "without any hint" not in out


def test_render_retry_prompt_names_the_classifications_of_its_mode() -> None:
    err = AnalysisParseError("boom")
    failed = render_retry_prompt(err)
    assert "`agent_mistake`, `unfair_task`, `unsure`" in failed
    assert '"hint"' in failed
    passed = render_retry_prompt(err, passed=True)
    assert "`fair_task`, `unfair_task`, `unsure`" in passed
    assert '"hint"' not in passed
