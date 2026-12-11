from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment

from harbor_fairness_agent.agents.resumable import AgentSession, ResumableAgent


class CodingAgent[Session: AgentSession]:

    def __init__(self, inner: ResumableAgent[Session]) -> None:
        self._inner = inner

    @property
    def capabilities(self) -> AgentCapabilities:
        return self._inner.capabilities

    async def setup(self, env: BaseEnvironment) -> None:
        await self._inner.setup(env)

    async def initial_run(
        self, instruction: str, env: BaseEnvironment
    ) -> Session:
        return await self._inner.initial_run(instruction, env)

    async def continue_run(
        self, message: str, prior: Session, env: BaseEnvironment
    ) -> Session:
        return await self._inner.resume(prior, message, env)

    async def fork(self, prior: Session, env: BaseEnvironment) -> Session:
        return await self._inner.fork(prior, env)
