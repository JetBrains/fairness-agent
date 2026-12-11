import importlib.metadata
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from harbor.agents.capabilities import AgentCapabilities

from harbor_fairness_agent.fairness_agent import FairnessAgent


def make_agent(tmp_path, monkeypatch, **kwargs):
    pair = SimpleNamespace(coding=SimpleNamespace(setup=AsyncMock(), capabilities=AgentCapabilities()), hint=object())
    monkeypatch.setattr(FairnessAgent, "_build_pair", lambda *args: pair)
    return FairnessAgent(logs_dir=tmp_path / "logs", max_iterations=2, **kwargs)


async def test_task_tests_resolved_before_inner_setup(tmp_path, monkeypatch):
    task = tmp_path / "snapshot"
    (task / "tests").mkdir(parents=True)
    (task / "tests/test.sh").write_text("true")
    agent = make_agent(tmp_path, monkeypatch)
    environment = SimpleNamespace(environment_dir=task / "environment")

    await agent.setup(environment)

    assert agent._tests_dir == task / "tests"
    agent.agents.coding.setup.assert_awaited_once_with(environment)


async def test_missing_snapshot_tests_fail_before_inner_setup(tmp_path, monkeypatch):
    agent = make_agent(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="selected task"):
        await agent.setup(SimpleNamespace(environment_dir=tmp_path / "environment"))
    agent.agents.coding.setup.assert_not_awaited()



def test_version_is_the_installed_package_version(tmp_path, monkeypatch):
    agent = make_agent(tmp_path, monkeypatch)
    assert agent.version() == importlib.metadata.version("harbor-fairness-agent")
