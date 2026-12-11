import logging
import shlex
from dataclasses import dataclass
from pathlib import Path

from harbor.environments.base import BaseEnvironment

from harbor_fairness_agent._env_ops import (
    _exec,
    _git_diff_head_to_file,
    _git_reset_hard,
    _git_stash_apply,
    _git_stash_pop,
    _git_stash_push,
    _mkdir_p,
    _read_file,
)
from harbor_fairness_agent.agents.coding import CodingAgent
from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.agents.resumable import AgentSession
from harbor_fairness_agent.hint_io import (
    AGENT_DIR,
    diff_capture_path,
    stderr_capture_path,
    stdout_capture_path,
)
from harbor_fairness_agent.protocols import (
    AgentAttempt,
    FairnessAnalysis,
    PassAnalysisMode,
    TestResult,
)
from harbor_fairness_agent.recording import IterationRecorder
from harbor_fairness_agent.results import FairnessResult
from harbor_fairness_agent.rewards import (
    all_values_equal_one,
    read_rewards,
    remove_stale_rewards,
)

logger = logging.getLogger(__name__)


@dataclass
class LoopAgents[TurnType: AgentSession]:
    """The two swappable pieces the user configures.

    The hint agent operates on a fork of the coding agent's session, so it
    inherently uses the same underlying LLM as the coding agent.
    """

    coding: CodingAgent[TurnType]
    hint: HintAgent[TurnType]


class Orchestrator[TurnType: AgentSession]:
    """Drives the fairness loop. Owns the env, instruction, agents, and
    recorder so the per-iteration helpers don't have to pass them around.
    """

    def __init__(
        self,
        env: BaseEnvironment,
        instruction: str,
        max_iterations: int,
        agents: LoopAgents[TurnType],
        recorder: IterationRecorder,
        tests_dir: Path,
        analyze_passing_attempt: PassAnalysisMode = PassAnalysisMode.NEVER,
    ) -> None:
        self._env = env
        self._instruction = instruction
        self._max_iterations = max_iterations
        self._agents = agents
        self._recorder = recorder
        self._tests_dir = tests_dir
        self._analyze_passing_attempt = analyze_passing_attempt
        self._tests_uploaded = False
        self._attempts_taken = 0

    async def run(self) -> FairnessResult:
        current_turn = await self._agents.coding.initial_run(self._instruction, self._env)
        attempts: list[AgentAttempt] = []
        analyses: list[FairnessAnalysis] = []

        attempt, stash_ref = await self._take_attempt(current_turn)
        attempts.append(attempt)
        self._recorder.save_attempt(attempt)

        while (
            not attempt.test_result.passed
            and len(attempts) < self._max_iterations
        ):
            forked = await self._agents.coding.fork(current_turn, self._env)
            analysis = await self._agents.hint.produce_analysis(
                forked, attempt, list(analyses), self._env,
            )
            attempt.analysis = analysis
            analyses.append(analysis)
            self._recorder.save_attempt(attempt)
            await self._restore_agent_tree(stash_ref)
            current_turn = await self._agents.coding.continue_run(
                analysis.hint, current_turn, self._env
            )
            attempt, stash_ref = await self._take_attempt(current_turn)
            attempts.append(attempt)
            self._recorder.save_attempt(attempt)

        if self._should_analyze_pass(attempt):
            forked = await self._agents.coding.fork(current_turn, self._env)
            analysis = await self._agents.hint.produce_pass_analysis(
                forked, attempt, list(analyses), self._env,
            )
            attempt.analysis = analysis
            analyses.append(analysis)
            self._recorder.save_attempt(attempt)

        # Tests passed, or we ran out of iterations. The tree still has the
        # test patch from the last take_attempt — restore.
        await self._restore_agent_tree(stash_ref)
        return self._build_result(attempts, analyses)

    def _should_analyze_pass(self, attempt: AgentAttempt) -> bool:
        if not attempt.test_result.passed:
            return False
        if self._analyze_passing_attempt is PassAnalysisMode.FIRST:
            return attempt.iteration == 0
        return self._analyze_passing_attempt is PassAnalysisMode.ANY

    async def _take_attempt(
        self, turn: TurnType
    ) -> tuple[AgentAttempt, str | None]:
        iteration = self._attempts_taken
        self._attempts_taken += 1
        await _mkdir_p(self._env, AGENT_DIR)
        diff = await _git_diff_head_to_file(
            self._env, diff_capture_path(iteration)
        )
        stash_ref = await _git_stash_push(self._env)
        await _git_stash_apply(self._env, stash_ref)
        await self._ensure_tests_uploaded()
        test_result = await self._run_test_script(iteration)
        return (
            AgentAttempt(
                iteration=iteration,
                diff=diff,
                test_result=test_result,
                usage=turn.usage,
            ),
            stash_ref,
        )

    async def _ensure_tests_uploaded(self) -> None:
        if self._tests_uploaded:
            return
        await self._env.upload_dir(
            source_dir=self._tests_dir, target_dir="/tests"
        )
        self._tests_uploaded = True

    async def _restore_agent_tree(self, stash_ref: str | None) -> None:
        await _git_reset_hard(self._env)
        await _git_stash_pop(self._env, stash_ref)
        # /logs/verifier can be a bind mount in Docker. Clear its contents,
        # not the mountpoint, before the next solver turn.
        await _exec(self._env, "rm -rf /tests/* /tests/.[!.]* /tests/..?* "
                              "/logs/verifier/* /logs/verifier/.[!.]* /logs/verifier/..?*")
        self._tests_uploaded = False

    @staticmethod
    def _build_result(
        attempts: list[AgentAttempt], analyses: list[FairnessAnalysis]
    ) -> FairnessResult:
        last = attempts[-1]
        return FairnessResult(
            passed=last.test_result.passed,
            iterations=len(attempts),
            final_diff=last.diff,
            final_test_result=last.test_result,
            analyses=analyses,
            attempts=attempts,
        )

    async def _run_test_script(self, iteration: int) -> TestResult:
        stdout_path = stdout_capture_path(iteration)
        stderr_path = stderr_capture_path(iteration)
        await remove_stale_rewards(self._env)
        result = await _exec(
            self._env,
            f"bash /tests/test.sh "
            f"> {shlex.quote(stdout_path)} 2> {shlex.quote(stderr_path)}",
            fail_loudly=False,
        )
        if result.return_code != 0:
            rewards, error = await read_rewards(self._env)
            return TestResult(
                passed=False,
                return_code=result.return_code,
                stdout=await _read_file(self._env, stdout_path),
                stderr=await _read_file(self._env, stderr_path),
                rewards=rewards,
                error=error,
            )
        rewards, error = await read_rewards(self._env)
        if error is not None:
            return TestResult(
                passed=False,
                return_code=0,
                stdout=await _read_file(self._env, stdout_path),
                stderr=await _read_file(self._env, stderr_path),
                rewards=rewards,
                error=error,
            )
        if rewards is not None and all_values_equal_one(rewards):
            return TestResult(
                passed=True,
                return_code=0,
                stdout=await _read_file(self._env, stdout_path),
                stderr=await _read_file(self._env, stderr_path),
                rewards=rewards,
            )
        return TestResult(
            passed=False,
            return_code=0,
            stdout=await _read_file(self._env, stdout_path),
            stderr=await _read_file(self._env, stderr_path),
            rewards=rewards,
            error=None,
        )
