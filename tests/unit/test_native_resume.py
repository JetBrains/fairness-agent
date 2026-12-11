from pathlib import Path

import pytest
from harbor.agents.installed.codex import Codex

from harbor_fairness_agent.agents.codex import ResumableCodex
from harbor_fairness_agent.fairness_agent import FairnessAgent
from harbor_fairness_agent.protocols import UsageMetrics, aggregate_usage


def test_wrapper_exposes_inner_env_to_trial(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_HEADER", "header-value")
    agent = FairnessAgent(logs_dir=tmp_path, max_iterations=1,
                          inner_agent={"name": "codex", "env": {"HEADER": "${TEST_HEADER}"}})
    assert agent.extra_env["HEADER"] == "header-value"


async def test_resume_uses_native_provider_configuration(monkeypatch):
    seen = []
    async def run(self, instruction, environment, context):
        assert self._resume is True
        assert self._selected_session == "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
        seen.append(instruction)
    monkeypatch.setattr(Codex, "run", run)
    agent = ResumableCodex(logs_dir=Path("/tmp/fairness-test"), model_name="test")
    await agent._exec_resume("a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12, "continue", object())
    assert seen == ["continue"]
    assert agent._resume is False
    assert agent._selected_session is None


async def test_resume_replaces_only_native_session_selector(monkeypatch):
    seen = []
    async def execute(self, environment, *, command, **kwargs):
        seen.append((command, kwargs))
    monkeypatch.setattr(Codex, "exec_as_agent", execute)
    agent = ResumableCodex(logs_dir=Path("/tmp/fairness-test"), model_name="test")
    agent._selected_session = "exact-session"
    await agent.exec_as_agent(object(), command="codex exec resume --last --model test -- 'prompt'",
                              env={"AUTH_HEADER": "retained"})
    assert seen == [("codex exec resume --model test -- exact-session 'prompt'",
                     {"env": {"AUTH_HEADER": "retained"}})]


def test_incomplete_cost_stays_unknown():
    usage = aggregate_usage([UsageMetrics(cost_usd=1), UsageMetrics()], require_complete=True)
    assert usage.cost_usd is None


@pytest.mark.parametrize("identifier", ["--last", "shell;code"])
async def test_resume_rejects_invalid_session(identifier):
    agent = ResumableCodex(logs_dir=Path("/tmp/fairness-test"))
    with pytest.raises(ValueError):
        await agent._exec_resume(identifier, "continue", object())
