from pathlib import Path

import pytest

from harbor_fairness_agent.fairness_agent import FairnessAgent
from harbor_fairness_agent.protocols import PassAnalysisMode


def _agent(tmp_path: Path, **kwargs: str) -> FairnessAgent:
    return FairnessAgent(
        logs_dir=tmp_path,
        inner_agent_kind="harbor.claude_code",
        max_iterations=1,
        **kwargs,
    )


def test_pass_analysis_is_off_by_default(tmp_path: Path) -> None:
    assert _agent(tmp_path)._analyze_passing_attempt is PassAnalysisMode.NEVER


@pytest.mark.parametrize("value", ["never", "first", "any"])
def test_pass_analysis_mode_is_parsed_from_the_kwarg(
    tmp_path: Path, value: str
) -> None:
    agent = _agent(tmp_path, analyze_passing_attempt=value)
    assert agent._analyze_passing_attempt is PassAnalysisMode(value)


@pytest.mark.parametrize("value", ["always", "true", ""])
def test_unknown_pass_analysis_mode_is_rejected(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValueError):
        _agent(tmp_path, analyze_passing_attempt=value)
