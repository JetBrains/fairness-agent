import json
from pathlib import Path

import pytest
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.installed.codex import Codex

from harbor_fairness_agent.agents.claude_code import ResumableClaudeCode
from harbor_fairness_agent.agents.codex import ResumableCodex
from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.fairness_agent import FairnessAgent
from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator
from harbor_fairness_agent.protocols import AgentAttempt, FairnessAnalysis, TestResult
from tests.fakes import FakeResumableAgent, make_fake_coding, noop_action

INNER_KINDS = [("harbor.codex", ResumableCodex), ("harbor.claude_code", ResumableClaudeCode)]


@pytest.fixture
def atif_path(tmp_path: Path) -> Path:
    path = tmp_path / "trajectory.json"
    path.write_text(json.dumps({
        "schema_version": "ATIF-v1.6",
        "session_id": "prior",
        "agent": {"name": "prior-agent", "version": "1"},
        "steps": [{"step_id": 1, "source": "user", "message": "earlier request"}],
    }))
    return path


@pytest.mark.parametrize("kind", [kind for kind, _ in INNER_KINDS])
def test_trajectory_loading_is_declared_for_inner_agents_that_support_it(tmp_path, kind):
    agent = FairnessAgent(logs_dir=tmp_path, inner_agent_kind=kind, max_iterations=1)
    assert agent.capabilities.load_atif_trajectory
    assert agent.capabilities.load_native_trajectory


def test_trajectory_loading_is_refused_for_inner_agent_without_support(tmp_path):
    agent = FairnessAgent(
        logs_dir=tmp_path,
        inner_agent_kind="tests.fixtures.fake_factories:make_recovering_pair",
        max_iterations=1,
    )
    assert not agent.capabilities.load_atif_trajectory
    assert not agent.capabilities.load_native_trajectory
    assert not FairnessAgent.capabilities.load_atif_trajectory


@pytest.mark.parametrize("kind", [kind for kind, _ in INNER_KINDS])
def test_task_trajectory_reaches_inner_agent(tmp_path, atif_path, kind):
    agent = FairnessAgent(
        logs_dir=tmp_path,
        inner_agent_kind=kind,
        max_iterations=1,
        model_name="openai/test",
        load_trajectory=str(atif_path),
    )
    assert agent.agents.coding._inner.load_trajectory == atif_path


@pytest.mark.parametrize(("harbor_cls", "cls"), [(Codex, ResumableCodex), (ClaudeCode, ResumableClaudeCode)])
async def test_initial_run_loads_trajectory_through_inner_agent(monkeypatch, atif_path, harbor_cls, cls):
    calls = []

    async def run(self, instruction, environment, context):
        calls.append(("load" if self._load else "run", instruction))

    async def session_with_usage(*_args):
        return "session"

    monkeypatch.setattr(harbor_cls, "run", run)
    monkeypatch.setattr(cls, "_session_with_usage", session_with_usage)
    loaded = cls(logs_dir=atif_path.parent, model_name="openai/test", load_trajectory=str(atif_path))
    plain = cls(logs_dir=atif_path.parent, model_name="openai/test")

    assert await loaded.initial_run("task", object()) == "session"
    await plain.initial_run("task", object())

    assert calls == [("load", "task"), ("run", "task")]
    assert loaded._load is False


async def _run_failing_loop(monkeypatch, tmp_path, load_trajectory):
    coding = make_fake_coding([noop_action()] * 3, tmp_path / "coding", load_trajectory=load_trajectory)
    hint = HintAgent(FakeResumableAgent([noop_action()] * 2, tmp_path / "hint"))
    taken = []

    async def take_attempt(self, turn):
        taken.append(turn)
        result = TestResult(passed=False, return_code=1, stdout="", stderr="")
        return AgentAttempt(iteration=len(taken) - 1, diff="", test_result=result), None

    async def restore(self, stash_ref):
        return None

    async def consume_analysis(env, *, iteration):
        return FairnessAnalysis(iteration=iteration, hint=f"hint {iteration}")

    monkeypatch.setattr(Orchestrator, "_take_attempt", take_attempt)
    monkeypatch.setattr(Orchestrator, "_restore_agent_tree", restore)
    monkeypatch.setattr("harbor_fairness_agent.agents.hint.consume_analysis", consume_analysis)

    class Recorder:
        def save_attempt(self, attempt):
            pass

    result = await Orchestrator(
        env=object(),
        instruction="task",
        max_iterations=3,
        agents=LoopAgents(coding=coding, hint=hint),
        recorder=Recorder(),
        tests_dir=tmp_path,
    ).run()
    assert result.iterations == 3
    coding_inner: FakeResumableAgent = coding._inner
    hint_inner: FakeResumableAgent = hint._inner
    return coding_inner.calls, hint_inner.calls


async def test_task_trajectory_seeds_only_the_first_coding_iteration(monkeypatch, tmp_path, atif_path):
    coding_calls, hint_calls = await _run_failing_loop(monkeypatch, tmp_path, str(atif_path))
    assert coding_calls == ["load", "resume", "resume"]
    assert hint_calls == ["resume", "resume"]


async def test_loop_without_trajectory_is_unchanged(monkeypatch, tmp_path):
    coding_calls, hint_calls = await _run_failing_loop(monkeypatch, tmp_path, None)
    assert coding_calls == ["run", "resume", "resume"]
    assert hint_calls == ["resume", "resume"]
