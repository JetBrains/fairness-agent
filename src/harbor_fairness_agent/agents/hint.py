import dataclasses

from harbor.environments.base import BaseEnvironment

from harbor_fairness_agent.agents.resumable import AgentSession, ResumableAgent
from harbor_fairness_agent.hint_io import (
    AnalysisParseError,
    consume_analysis,
    render_analysis_prompt,
    render_pass_analysis_prompt,
    render_retry_prompt,
)
from harbor_fairness_agent.protocols import (
    AgentAttempt,
    Classification,
    FairnessAnalysis,
)


def _without_classification(
    analysis: FairnessAnalysis, not_applicable: Classification
) -> FairnessAnalysis:
    if analysis.classification is not not_applicable:
        return analysis
    return dataclasses.replace(analysis, classification=Classification.UNSURE)


class HintAgent[Session: AgentSession]:

    def __init__(self, inner: ResumableAgent[Session]) -> None:
        self._inner = inner
        self.usages = []

    async def produce_analysis(
        self,
        forked: Session,
        attempt: AgentAttempt,
        previous_analyses: list[FairnessAnalysis],
        env: BaseEnvironment,
    ) -> FairnessAnalysis:
        analysis = await self._analyze(
            forked, attempt, render_analysis_prompt(attempt, previous_analyses), env
        )
        return _without_classification(analysis, Classification.FAIR_TASK)

    async def produce_pass_analysis(
        self,
        forked: Session,
        attempt: AgentAttempt,
        previous_analyses: list[FairnessAnalysis],
        env: BaseEnvironment,
    ) -> FairnessAnalysis:
        analysis = await self._analyze(
            forked,
            attempt,
            render_pass_analysis_prompt(attempt, previous_analyses),
            env,
        )
        return dataclasses.replace(
            _without_classification(analysis, Classification.AGENT_MISTAKE),
            hint="",
        )

    async def _analyze(
        self,
        forked: Session,
        attempt: AgentAttempt,
        prompt: str,
        env: BaseEnvironment,
    ) -> FairnessAnalysis:
        turn = await self._inner.resume(forked, prompt, env)
        self.usages.append(turn.usage)
        try:
            return await consume_analysis(env, iteration=attempt.iteration)
        except AnalysisParseError as err:
            turn = await self._inner.resume(
                turn,
                render_retry_prompt(err, passed=attempt.test_result.passed),
                env,
            )
            self.usages.append(turn.usage)
            return await consume_analysis(env, iteration=attempt.iteration)
