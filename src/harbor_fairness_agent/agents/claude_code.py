import logging
import shlex
import uuid
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harbor_fairness_agent.agents.resumable import (
    AgentSession,
    Resumable,
    start_session,
)
from harbor_fairness_agent.protocols import UsageMetrics
from harbor_fairness_agent.usage_io import json_events, read_agent_stream

logger = logging.getLogger(__name__)


@dataclass
class ClaudeCodeSession(AgentSession):
    # Claude Code names its session-storage subdir from the container's
    # WORKDIR (/repo → -repo, etc.), so the actual project dir isn't a
    # constant we can hardcode. We carry the full JSONL path on the
    # session — fork uses it to copy the right file, and the next
    # session's JSONL is discovered next to it.
    session_jsonl_path: str = ""


# Root under which Claude Code writes one or more projects/<encoded-cwd>/
# subdirectories of session JSONLs. $CLAUDE_CONFIG_DIR = /logs/agent/sessions
# is set by Harbor's ClaudeCode.
_CLAUDE_PROJECTS_ROOT = "/logs/agent/sessions/projects"

# Harbor's ClaudeCode tees the CLI's stream-json stdout here, overwritten on
# every invocation (including hint resumes) — so usage must be read
# immediately after the run that produced it.
_CLAUDE_STREAM_PATH = "/logs/agent/claude-code.txt"


def parse_claude_usage(stream_text: str) -> UsageMetrics:
    for event in reversed(json_events(stream_text)):
        if event.get("type") != "result":
            continue
        usage = event.get("usage") or {}
        return UsageMetrics(
            input_tokens=usage.get("input_tokens"),
            cache_read_input_tokens=usage.get("cache_read_input_tokens"),
            cache_creation_input_tokens=usage.get(
                "cache_creation_input_tokens"
            ),
            output_tokens=usage.get("output_tokens"),
            cost_usd=event.get("total_cost_usd"),
        )
    logger.warning("No result event in claude stream; recording null usage")
    return UsageMetrics()


def _load_template(name: str) -> str:
    return resources.files("harbor_fairness_agent.prompts").joinpath(name).read_text()


async def _find_latest_session_path(env: BaseEnvironment) -> str:
    result = await env.exec(
        command=(
            f"set -o pipefail; "
            f"ls -t {shlex.quote(_CLAUDE_PROJECTS_ROOT)}/*/*.jsonl | head -1"
        )
    )
    if result.return_code != 0:
        raise RuntimeError(
            f"Failed to list session JSONLs under {_CLAUDE_PROJECTS_ROOT}: "
            f"exit={result.return_code} "
            f"stdout={(result.stdout or '').strip()!r} "
            f"stderr={(result.stderr or '').strip()!r}"
        )
    path = (result.stdout or "").strip()
    if not path:
        raise RuntimeError(
            f"No Claude Code session JSONL found under {_CLAUDE_PROJECTS_ROOT}"
        )
    return path


async def _session_from_latest(env: BaseEnvironment) -> ClaudeCodeSession:
    path = await _find_latest_session_path(env)
    return ClaudeCodeSession(
        session_id=Path(path).stem, session_jsonl_path=path
    )


class ResumableClaudeCode(Resumable[ClaudeCodeSession], ClaudeCode):
    # Read by build_cli_flags to know whether to inject --resume <id>.
    # Set by resume() and cleared in its finally; instance state is the
    # only channel from resume() into Harbor's run() machinery, since
    # build_cli_flags is called without parameters from inside run().
    _resume_session_id: str | None = None

    def __init__(
        self,
        *args,
        disable_web_tools: bool | str = True,
        **kwargs,
    ) -> None:
        if str(disable_web_tools).lower() in {"1", "true", "yes", "on"}:
            kwargs["disallowed_tools"] = "WebSearch,WebFetch"
        ClaudeCode.__init__(self, *args, **kwargs)

    def build_cli_flags(self) -> str:
        flags = super().build_cli_flags()
        if self._resume_session_id is None:
            return flags
        resume_arg = f"--resume {shlex.quote(self._resume_session_id)}"
        return f"{flags} {resume_arg}" if flags else resume_arg

    async def initial_run(
        self, instruction: str, env: BaseEnvironment
    ) -> ClaudeCodeSession:
        await start_session(self, instruction, env)
        return await self._session_with_usage(env)

    async def resume(
        self,
        prior: ClaudeCodeSession,
        instruction: str,
        env: BaseEnvironment,
    ) -> ClaudeCodeSession:
        self._resume_session_id = prior.session_id
        try:
            await self.run(instruction, env, AgentContext())
        finally:
            self._resume_session_id = None
        return await self._session_with_usage(env)

    @staticmethod
    async def _session_with_usage(env: BaseEnvironment) -> ClaudeCodeSession:
        session = await _session_from_latest(env)
        stream = await read_agent_stream(env, _CLAUDE_STREAM_PATH)
        session.usage = parse_claude_usage(stream)
        return session

    async def fork(
        self, prior: ClaudeCodeSession, env: BaseEnvironment
    ) -> ClaudeCodeSession:
        new_session_id = str(uuid.uuid4())
        src = prior.session_jsonl_path
        # Place the fork next to the source so it lives under the same
        # claude-code project dir.
        dst = str(Path(src).parent / f"{new_session_id}.jsonl")
        # Verify the source exists and the destination ends up non-empty so
        # a silent disk-full / permission failure surfaces here, not later
        # as an opaque "claude --resume" error.
        result = await env.exec(
            command=(
                f"test -s {shlex.quote(src)} && "
                f"cp {shlex.quote(src)} {shlex.quote(dst)} && "
                f"test -s {shlex.quote(dst)}"
            )
        )
        if result.return_code != 0:
            raise RuntimeError(
                f"fork: failed to copy session JSONL "
                f"{prior.session_id} → {new_session_id}: "
                f"exit={result.return_code} "
                f"stdout={(result.stdout or '').strip()!r} "
                f"stderr={(result.stderr or '').strip()!r}"
            )
        return ClaudeCodeSession(
            session_id=new_session_id, session_jsonl_path=dst
        )
