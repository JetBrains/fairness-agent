import importlib.metadata
import logging
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.config import AgentConfig
from harbor.utils.env import resolve_env_vars

from harbor_fairness_agent.config import InnerAgentSpec
from harbor_fairness_agent.factory import AgentPair, build_agent_pair
from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator
from harbor_fairness_agent.protocols import PassAnalysisMode
from harbor_fairness_agent.recording import IterationRecorder

logger = logging.getLogger(__name__)

class FairnessAgent(BaseAgent):
    SUPPORTS_ATIF: bool = False

    @staticmethod
    def name() -> str:
        return "fairness"

    def version(self) -> str | None:
        return importlib.metadata.version("harbor-fairness-agent")

    def __init__(
        self,
        logs_dir: Path,
        inner_agent_kind: str | None = None,
        max_iterations: int | None = None,
        disable_web_tools: bool = True,
        analyze_passing_attempt: str = PassAnalysisMode.NEVER,
        extra_env: dict[str, str] | None = None,
        inner_agent: dict | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, **kwargs)
        if inner_agent is not None:
            config = AgentConfig.model_validate(inner_agent)
            kinds = {"codex": "harbor.codex", "claude-code": "harbor.claude_code"}
            if config.name not in kinds or config.import_path:
                raise ValueError("Fairness inner_agent must select codex or claude-code")
            inner_agent_kind = kinds[config.name]
            kwargs = {**kwargs, **config.kwargs, "model_name": config.model_name}
            extra_env = {**(extra_env or {}), **resolve_env_vars(config.env)}
            if config.skills or config.mcp_servers or config.load_trajectory:
                raise ValueError("Fairness currently requires an inner agent without skills/MCP/loaded trajectory")
        if max_iterations is None or int(max_iterations) < 1:
            raise ValueError("max_iterations must be positive")
        self._max_iterations = int(max_iterations)
        self._analyze_passing_attempt = PassAnalysisMode(analyze_passing_attempt)
        self._tests_dir: Path | None = None
        self._extra_env.update(extra_env or {})
        pair = self._build_pair(
            inner_agent_kind, extra_env or {}, kwargs, disable_web_tools
        )
        self.agents = LoopAgents(coding=pair.coding, hint=pair.hint)
        # Harbor checks these on the instance before it accepts a task's
        # trajectory.json. The inner agent receives load_trajectory with the
        # other kwargs and loads it, so the wrapper supports it when the inner
        # agent does.
        inner = pair.coding.capabilities
        self.capabilities = AgentCapabilities(
            load_atif_trajectory=inner.load_atif_trajectory,
            load_native_trajectory=inner.load_native_trajectory,
        )

    def _build_pair(
        self,
        inner_agent_kind: str | None,
        extra_env: dict[str, str],
        inner_kwargs: dict[str, Any],
        disable_web_tools: bool,
    ) -> AgentPair:
        if inner_agent_kind is None:
            raise ValueError(
                "FairnessAgent: inner_agent_kind is required."
            )
        inner_kwargs = dict(inner_kwargs)
        inner_kwargs["disable_web_tools"] = disable_web_tools
        return build_agent_pair(
            InnerAgentSpec(kind=inner_agent_kind, kwargs=inner_kwargs),
            self.logs_dir,
            extra_env=extra_env,
        )

    async def setup(self, environment: BaseEnvironment) -> None:
        # Harbor hands the task directory only to Oracle, so derive it from the
        # resolved task snapshot that environment_dir sits in.
        self._tests_dir = environment.environment_dir.parent / "tests"
        if not (self._tests_dir / "test.sh").is_file():
            raise ValueError("The selected task must contain tests/test.sh")
        # Coding and hint share the same inner BaseAgent; setup via coding
        # covers both.
        await self.agents.coding.setup(environment)

    async def load(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        # Harbor calls load instead of run when the task has a trajectory.
        # The inner agent loads it at the start of the first coding run.
        await self.run(instruction, environment, context)

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        if self._tests_dir is None:
            raise RuntimeError("FairnessAgent.setup must run before run")
        recorder = IterationRecorder(
            self.logs_dir.parent / "artifacts" / "iterations"
        )
        result = await Orchestrator(
            env=environment,
            instruction=instruction,
            max_iterations=self._max_iterations,
            agents=self.agents,
            recorder=recorder,
            tests_dir=self._tests_dir,
            analyze_passing_attempt=self._analyze_passing_attempt,
        ).run()
        recorder.write_summary(result)
        import json
        from dataclasses import asdict

        from harbor_fairness_agent.protocols import aggregate_usage
        usage = aggregate_usage([a.usage for a in result.attempts] + self.agents.hint.usages, require_complete=True)
        context.n_input_tokens = usage.input_tokens
        context.n_cache_tokens = usage.cache_read_input_tokens
        context.n_output_tokens = usage.output_tokens
        context.cost_usd = usage.cost_usd
        context.metadata = {"fairness_diagnostic_passed": result.passed, "iterations": result.iterations}
        (self.logs_dir.parent / "artifacts" / "iterations" / "all-usage.json").write_text(
            json.dumps({"total": asdict(usage), "hints": [asdict(u) if u else None for u in self.agents.hint.usages]}, indent=2)
        )
        logger.info(
            "fairness loop finished: passed=%s iterations=%d",
            result.passed,
            result.iterations,
        )
