import importlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from harbor_fairness_agent.agents.coding import CodingAgent
from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.config import InnerAgentSpec

logger = logging.getLogger(__name__)


class AgentPair(NamedTuple):
    coding: CodingAgent
    hint: HintAgent


PairBuilder = Callable[..., AgentPair]


def _build_claude_code_pair(
    kwargs: dict[str, Any],
    logs_dir: Path,
    extra_env: dict[str, str],
) -> AgentPair:
    from harbor_fairness_agent.agents.claude_code import ResumableClaudeCode

    inner = ResumableClaudeCode(
        logs_dir=logs_dir, extra_env=extra_env, **kwargs
    )
    return AgentPair(
        coding=CodingAgent(inner=inner),
        hint=HintAgent(inner=inner),
    )


def _build_codex_pair(
    kwargs: dict[str, Any],
    logs_dir: Path,
    extra_env: dict[str, str],
) -> AgentPair:
    from harbor_fairness_agent.agents.codex import ResumableCodex

    inner = ResumableCodex(
        logs_dir=logs_dir, extra_env=extra_env, **kwargs
    )
    return AgentPair(
        coding=CodingAgent(inner=inner),
        hint=HintAgent(inner=inner),
    )


_AGENTS: dict[str, PairBuilder] = {
    "harbor.claude_code": _build_claude_code_pair,
    "harbor.codex": _build_codex_pair,
}


def build_agent_pair(
    spec: InnerAgentSpec,
    logs_dir: Path,
    extra_env: dict[str, str] | None = None,
) -> AgentPair:
    builder: PairBuilder
    if ":" in spec.kind:
        module_path, _, attr = spec.kind.rpartition(":")
        builder = getattr(importlib.import_module(module_path), attr)
    elif spec.kind in _AGENTS:
        builder = _AGENTS[spec.kind]
    else:
        raise KeyError(
            f"Unknown agent kind: {spec.kind!r}. Registered: {sorted(_AGENTS)} "
            "(or pass a 'module.path:callable' import-path kind)."
        )
    return builder(spec.kwargs, logs_dir, extra_env or {})
