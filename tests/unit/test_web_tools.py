from pathlib import Path

from harbor_fairness_agent.agents.claude_code import ResumableClaudeCode
from harbor_fairness_agent.agents.codex import ResumableCodex
from harbor_fairness_agent.fairness_agent import FairnessAgent


def test_claude_web_tools_are_disallowed() -> None:
    agent = ResumableClaudeCode(
        logs_dir=Path("/tmp/logs"),
        disable_web_tools=True,
    )
    assert "--disallowedTools WebSearch,WebFetch" in agent.build_cli_flags()


def test_codex_web_search_is_disabled() -> None:
    agent = ResumableCodex(
        logs_dir=Path("/tmp/logs"),
        disable_web_tools=True,
    )
    assert "-c web_search=disabled" in agent.build_cli_flags()


def test_fairness_flag_maps_to_claude_configuration(tmp_path: Path) -> None:
    agent = FairnessAgent(
        logs_dir=tmp_path,
        inner_agent_kind="harbor.claude_code",
        max_iterations=1,
        disable_web_tools=True,
    )
    assert "--disallowedTools WebSearch,WebFetch" in (
        agent.agents.coding._inner.build_cli_flags()
    )


def test_fairness_flag_maps_to_codex_configuration(tmp_path: Path) -> None:
    agent = FairnessAgent(
        logs_dir=tmp_path,
        inner_agent_kind="harbor.codex",
        max_iterations=1,
        disable_web_tools=True,
    )
    assert "-c web_search=disabled" in (
        agent.agents.coding._inner.build_cli_flags()
    )
