from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harbor_fairness_agent.protocols import UsageMetrics


@dataclass
class AgentSession:
    session_id: str
    # Set by the run that produced this session; None on forks (no run).
    usage: UsageMetrics | None = None


@runtime_checkable
class Resumable[Session: AgentSession](Protocol):

    async def initial_run(
        self, instruction: str, env: BaseEnvironment
    ) -> Session: ...

    async def resume(
        self, prior: Session, instruction: str, env: BaseEnvironment
    ) -> Session: ...

    async def fork(self, prior: Session, env: BaseEnvironment) -> Session: ...


class ResumableAgent[Session: AgentSession](BaseAgent, Resumable[Session]):
    pass


async def start_session(
    agent: BaseAgent, instruction: str, env: BaseEnvironment
) -> None:
    # A task can ship a prior session (Harbor's load_trajectory). Only the
    # first coding run starts from it; later runs and the hint forks resume
    # the coding session, which already contains it.
    start = agent.run if agent.load_trajectory is None else agent.load
    await start(instruction, env, AgentContext())
