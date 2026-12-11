"""Scripted fakes for testing the orchestrator without a real LLM-backed agent.

A single :class:`FakeResumableAgent` (a Harbor ``BaseAgent`` and
``Resumable[FakeSession]``) drives both the coding and the hint side; only
the scripted actions differ. The production :class:`CodingAgent` and
:class:`HintAgent` wrap it — tests exercise the same code paths as
production, just with deterministic ``env.exec`` actions instead of a
real LLM.

These intentionally live with the test code, not in the production
package — they're test fixtures, not part of the published surface.
"""

import json
import shlex
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harbor_fairness_agent.agents.coding import CodingAgent
from harbor_fairness_agent.agents.hint import HintAgent
from harbor_fairness_agent.agents.resumable import (
    AgentSession,
    ResumableAgent,
    start_session,
)
from harbor_fairness_agent.protocols import (
    AgentAttempt,
    FairnessAnalysis,
    UsageMetrics,
)

# --- Session + action type ----------------------------------------------

@dataclass
class FakeSession(AgentSession):
    """:class:`AgentSession` subtype produced by the fake. Records which
    scripted action was just consumed — handy for test assertions.
    """

    action_index: int = -1


# A scripted action: receives the env and the instruction string. Actions
# run in the container's WORKDIR.
FakeAction = Callable[[BaseEnvironment, str], Awaitable[None]]


# --- The single fake inner ----------------------------------------------

class FakeResumableAgent(ResumableAgent[FakeSession]):
    """Harbor ``BaseAgent`` + ``Resumable[FakeSession]`` that runs scripted
    ``env.exec`` actions instead of invoking an LLM. One action per
    ``run()`` / ``load()`` / ``resume()`` call; ``calls`` records which of
    the three ran, in order.
    """

    def __init__(
        self,
        actions: list[FakeAction],
        logs_dir: Path,
        usages: list[UsageMetrics | None] | None = None,
        load_trajectory: str | None = None,
    ) -> None:
        super().__init__(logs_dir=logs_dir, load_trajectory=load_trajectory)
        self._actions = list(actions)
        self._usages = list(usages) if usages is not None else []
        self.index = 0
        self.calls: list[str] = []

    def _usage_for(self, action_index: int) -> UsageMetrics | None:
        if 0 <= action_index < len(self._usages):
            return self._usages[action_index]
        return None

    @staticmethod
    def name() -> str:
        return "fake"

    def version(self) -> str | None:
        return "0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        self.calls.append("run")
        await self._act(instruction, environment)

    async def load(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        self.calls.append("load")
        await self._act(instruction, environment)

    async def _act(self, instruction: str, environment: BaseEnvironment) -> None:
        if self.index >= len(self._actions):
            return  # silently no-op past the scripted actions
        action = self._actions[self.index]
        self.index += 1
        await action(environment, instruction)

    async def initial_run(
        self, instruction: str, env: BaseEnvironment
    ) -> FakeSession:
        await start_session(self, instruction, env)
        return FakeSession(
            session_id=str(uuid.uuid4()),
            action_index=self.index - 1,
            usage=self._usage_for(self.index - 1),
        )

    async def resume(
        self,
        prior: FakeSession,
        instruction: str,
        env: BaseEnvironment,
    ) -> FakeSession:
        self.calls.append("resume")
        await self._act(instruction, env)
        return FakeSession(
            session_id=prior.session_id,
            action_index=self.index - 1,
            usage=self._usage_for(self.index - 1),
        )

    async def fork(
        self, prior: FakeSession, env: BaseEnvironment
    ) -> FakeSession:
        # No real session to copy; just hand back a new id.
        return FakeSession(
            session_id=str(uuid.uuid4()), action_index=prior.action_index
        )


# --- Action builders ----------------------------------------------------

def apply_patch_action(patch_path: str) -> FakeAction:
    """Action that ``git apply``s a patch already present inside the env."""

    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        result = await env.exec(command=f"git apply {shlex.quote(patch_path)}")
        if result.return_code != 0:
            raise RuntimeError(
                f"apply_patch_action failed: {result.stdout}\n{result.stderr}"
            )

    return _action


def apply_patch_revert_file_action(
    patch_path: str, revert_file: str
) -> FakeAction:
    """Action that applies ``patch_path`` then reverts ``revert_file`` to HEAD.

    Simulates a near-miss agent attempt: most of the work is in place, but
    one critical file's changes are missing — so tests still fail.
    """

    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        apply = await env.exec(command=f"git apply {shlex.quote(patch_path)}")
        if apply.return_code != 0:
            raise RuntimeError(
                f"apply_patch_revert_file_action: apply failed: "
                f"{apply.stdout}\n{apply.stderr}"
            )
        revert = await env.exec(
            command=f"git checkout HEAD -- {shlex.quote(revert_file)}",
        )
        if revert.return_code != 0:
            raise RuntimeError(
                f"apply_patch_revert_file_action: revert failed: "
                f"{revert.stdout}\n{revert.stderr}"
            )

    return _action


def apply_patch_only_file_action(patch_path: str, only_file: str) -> FakeAction:
    """Apply only the hunks for ``only_file`` from ``patch_path``.

    Pairs with :func:`apply_patch_revert_file_action` — re-applies just the
    previously-reverted file's portion of the patch to complete the work
    on a follow-up iteration without re-touching files already patched.
    """

    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        result = await env.exec(
            command=(
                f"git apply --include={shlex.quote(only_file)} "
                f"{shlex.quote(patch_path)}"
            ),
        )
        if result.return_code != 0:
            raise RuntimeError(
                f"apply_patch_only_file_action failed: "
                f"{result.stdout}\n{result.stderr}"
            )

    return _action


def noop_action() -> FakeAction:
    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        return None

    return _action


def write_file_action(path: str, content: str) -> FakeAction:
    """Action that writes ``content`` to ``<path>`` (relative to ``WORKDIR``)."""

    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        cmd = (
            f"mkdir -p $(dirname {shlex.quote(path)}) && "
            f"cat > {shlex.quote(path)} <<'__FAIRNESS_EOF__'\n"
            f"{content}\n__FAIRNESS_EOF__\n"
        )
        result = await env.exec(command=cmd)
        if result.return_code != 0:
            raise RuntimeError(f"write_file_action failed: {result.stderr}")

    return _action


# --- Hint-side helpers --------------------------------------------------

def canned_analysis_json(
    *,
    problem_diagnosis: str = "(no problem diagnosis)",
    hint: str = "(no hint)",
    instruction_analysis: str = "(no instruction analysis)",
    classification: str = "unsure",
) -> str:
    return json.dumps(
        {
            "problem_diagnosis": problem_diagnosis,
            "hint": hint,
            "instruction_analysis": instruction_analysis,
            "classification": classification,
        }
    )


async def write_analysis_payload(env: BaseEnvironment, payload: str) -> None:
    cmd = (
        "mkdir -p /logs/agent && "
        f"echo {shlex.quote(payload)} > /logs/agent/analysis.json"
    )
    result = await env.exec(command=cmd)
    if result.return_code != 0:
        raise RuntimeError(f"write_analysis_payload failed: {result.stderr}")


def write_analysis_action(payload: str) -> FakeAction:
    """Action that writes a canned analysis JSON to ``/logs/agent/analysis.json``."""

    async def _action(env: BaseEnvironment, _instruction: str) -> None:
        await write_analysis_payload(env, payload)

    return _action


# --- Convenience constructors ------------------------------------------

class _RecordingHintAgent(HintAgent[FakeSession]):
    """Test-only :class:`HintAgent` subclass that records every
    ``produce_analysis`` invocation. Lets tests assert ``len(hint.received)``
    without inspecting private state.
    """

    def __init__(self, inner: FakeResumableAgent) -> None:
        super().__init__(inner)
        self.received: list[
            tuple[FakeSession, AgentAttempt, list[FairnessAnalysis]]
        ] = []
        self.received_passes: list[
            tuple[FakeSession, AgentAttempt, list[FairnessAnalysis]]
        ] = []

    async def produce_pass_analysis(
        self,
        forked: FakeSession,
        attempt: AgentAttempt,
        previous_analyses: list[FairnessAnalysis],
        env: BaseEnvironment,
    ) -> FairnessAnalysis:
        self.received_passes.append((forked, attempt, list(previous_analyses)))
        return await super().produce_pass_analysis(
            forked, attempt, previous_analyses, env
        )

    async def produce_analysis(
        self,
        forked: FakeSession,
        attempt: AgentAttempt,
        previous_analyses: list[FairnessAnalysis],
        env: BaseEnvironment,
    ) -> FairnessAnalysis:
        self.received.append((forked, attempt, list(previous_analyses)))
        return await super().produce_analysis(
            forked, attempt, previous_analyses, env
        )


def make_fake_coding(
    actions: list[FakeAction],
    logs_dir: Path,
    usages: list[UsageMetrics | None] | None = None,
    load_trajectory: str | None = None,
) -> CodingAgent[FakeSession]:
    return CodingAgent(
        inner=FakeResumableAgent(
            actions=actions,
            logs_dir=logs_dir,
            usages=usages,
            load_trajectory=load_trajectory,
        )
    )


def make_fake_hint(
    analyses: list[str],
    logs_dir: Path,
    usages: list[UsageMetrics | None] | None = None,
) -> _RecordingHintAgent:
    return _RecordingHintAgent(
        inner=FakeResumableAgent(
            actions=[write_analysis_action(a) for a in analyses],
            logs_dir=logs_dir,
            usages=usages,
        )
    )
