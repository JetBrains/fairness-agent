import json
import shlex
from importlib import resources

from harbor.environments.base import BaseEnvironment
from harbor.models.trial.paths import EnvironmentPaths

from harbor_fairness_agent.protocols import (
    AgentAttempt,
    Classification,
    FairnessAnalysis,
)

#: The filename written under the agent's logs dir. Stable across wrappers.
ANALYSIS_FILENAME = "analysis.json"

#: Directory inside the env holding all hint-agent IO.
AGENT_DIR: str = EnvironmentPaths.agent_dir.as_posix()

#: Canonical path inside the env where hint agents write their JSON output.
ANALYSIS_OUTPUT_PATH: str = (
    EnvironmentPaths.agent_dir / ANALYSIS_FILENAME
).as_posix()


def stdout_capture_path(iteration: int) -> str:
    return (
        EnvironmentPaths.agent_dir / f"test-stdout-{iteration}.txt"
    ).as_posix()


def stderr_capture_path(iteration: int) -> str:
    return (
        EnvironmentPaths.agent_dir / f"test-stderr-{iteration}.txt"
    ).as_posix()


def diff_capture_path(iteration: int) -> str:
    return (EnvironmentPaths.agent_dir / f"diff-{iteration}.patch").as_posix()


def _load_template(name: str) -> str:
    return resources.files("harbor_fairness_agent.prompts").joinpath(name).read_text()


def _render_diff_note(attempt: AgentAttempt) -> str:
    if not attempt.diff:
        return (
            "The agent made no changes at all — its diff against the base "
            "commit is empty."
        )
    return (
        f"The agent's full diff against the base commit was captured to "
        f"`{diff_capture_path(attempt.iteration)}`. Read it to see what the "
        f"agent actually changed."
    )


def _render_previous_hints(
    previous_analyses: list[FairnessAnalysis], none_marker: str
) -> str:
    if not previous_analyses:
        return none_marker
    return "\n".join(
        f"- Iteration {a.iteration}: {a.hint}" for a in previous_analyses
    )


def render_analysis_prompt(
    attempt: AgentAttempt,
    previous_analyses: list[FairnessAnalysis],
) -> str:
    previous_block = _render_previous_hints(
        previous_analyses, "(none yet — this is the first hint)"
    )
    return _load_template("hint_analysis.md").format(
        test_stdout_path=stdout_capture_path(attempt.iteration),
        test_stderr_path=stderr_capture_path(attempt.iteration),
        test_exit_code=attempt.test_result.return_code,
        diff_note=_render_diff_note(attempt),
        previous_hints=previous_block,
        output_path=ANALYSIS_OUTPUT_PATH,
    )


def render_pass_analysis_prompt(
    attempt: AgentAttempt,
    previous_analyses: list[FairnessAnalysis],
) -> str:
    return _load_template("pass_analysis.md").format(
        test_stdout_path=stdout_capture_path(attempt.iteration),
        test_stderr_path=stderr_capture_path(attempt.iteration),
        test_exit_code=attempt.test_result.return_code,
        diff_note=_render_diff_note(attempt),
        previous_hints=_render_previous_hints(
            previous_analyses,
            "(none — the tests passed on the first attempt, without any hint)",
        ),
        output_path=ANALYSIS_OUTPUT_PATH,
    )


class AnalysisParseError(Exception):
    pass


async def consume_analysis(
    env: BaseEnvironment, iteration: int
) -> FairnessAnalysis:
    cat = await env.exec(command=f"cat {shlex.quote(ANALYSIS_OUTPUT_PATH)}")
    await env.exec(command=f"rm -f {shlex.quote(ANALYSIS_OUTPUT_PATH)}")
    try:
        data = json.loads(cat.stdout)
    except json.JSONDecodeError as e:
        raise AnalysisParseError(
            f"could not parse JSON at {ANALYSIS_OUTPUT_PATH}: "
            f"{e.msg} (line {e.lineno}, column {e.colno})"
        ) from e
    if not isinstance(data, dict):
        raise AnalysisParseError(
            f"expected JSON object at {ANALYSIS_OUTPUT_PATH}, "
            f"got {type(data).__name__}"
        )
    try:
        return FairnessAnalysis(
            iteration=iteration, **{k: v for k, v in data.items() if v}
        )
    except (TypeError, ValueError) as e:
        raise AnalysisParseError(
            f"JSON at {ANALYSIS_OUTPUT_PATH} did not match the expected shape: {e}"
        ) from e


def render_retry_prompt(err: AnalysisParseError, *, passed: bool = False) -> str:
    if passed:
        fields = ["problem_diagnosis", "instruction_analysis"]
        classifications = [
            Classification.FAIR_TASK,
            Classification.UNFAIR_TASK,
            Classification.UNSURE,
        ]
    else:
        fields = ["problem_diagnosis", "hint", "instruction_analysis"]
        classifications = [
            Classification.AGENT_MISTAKE,
            Classification.UNFAIR_TASK,
            Classification.UNSURE,
        ]
    example = json.dumps(
        {**{f: "..." for f in fields}, "classification": classifications[0].value}
    )
    return _load_template("hint_retry.md").format(
        err=err,
        output_path=ANALYSIS_OUTPUT_PATH,
        example=example,
        classifications=", ".join(f"`{c.value}`" for c in classifications),
    )
