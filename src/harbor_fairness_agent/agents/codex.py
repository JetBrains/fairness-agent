import logging
import re
import shlex
import uuid
from dataclasses import dataclass

from harbor.agents.installed.codex import Codex
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.paths import EnvironmentPaths

from harbor_fairness_agent.agents.resumable import (
    AgentSession,
    Resumable,
    start_session,
)
from harbor_fairness_agent.protocols import UsageMetrics
from harbor_fairness_agent.usage_io import json_events, read_agent_stream

logger = logging.getLogger(__name__)


@dataclass
class CodexSession(AgentSession):
    session_jsonl_path: str = ""


# Harbor's Codex.run copies $CODEX_HOME/sessions/ here in its finally block
# and wipes $CODEX_HOME, so this is the only place the rollout JSONL survives
# between runs.
_CODEX_SESSIONS_ROOT = (EnvironmentPaths.agent_dir / "sessions").as_posix()

# rollout-<TIMESTAMP>-<UUID>.jsonl. TIMESTAMP also contains hyphens; the UUID
# has the strict 8-4-4-4-12 hex shape so we anchor on that.
_UUID_RE = re.compile(
    r"-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$"
)


async def _find_latest_session_path(env: BaseEnvironment) -> str:
    result = await env.exec(
        command=(
            f"set -o pipefail; "
            f"ls -t {shlex.quote(_CODEX_SESSIONS_ROOT)}/*/*/*/rollout-*.jsonl"
            f" | head -1"
        )
    )
    if result.return_code != 0:
        raise RuntimeError(
            f"Failed to list session JSONLs under {_CODEX_SESSIONS_ROOT}: "
            f"exit={result.return_code} "
            f"stdout={(result.stdout or '').strip()!r} "
            f"stderr={(result.stderr or '').strip()!r}"
        )
    path = (result.stdout or "").strip()
    if not path:
        raise RuntimeError(
            f"No Codex session JSONL found under {_CODEX_SESSIONS_ROOT}"
        )
    return path


def _extract_uuid(path: str) -> str:
    match = _UUID_RE.search(path)
    if not match:
        raise RuntimeError(f"Could not extract session UUID from {path!r}")
    return match.group(1)


def parse_codex_usage(
    stream_text: str, model_name: str | None
) -> UsageMetrics:
    turn_usages = [
        event.get("usage") or {}
        for event in json_events(stream_text)
        if event.get("type") == "turn.completed"
    ]
    if not turn_usages:
        logger.warning(
            "No turn.completed event in codex stream; recording null usage"
        )
        return UsageMetrics()
    input_tokens = sum(u.get("input_tokens") or 0 for u in turn_usages)
    cached_tokens = sum(u.get("cached_input_tokens") or 0 for u in turn_usages)
    output_tokens = sum(u.get("output_tokens") or 0 for u in turn_usages)
    return UsageMetrics(
        input_tokens=input_tokens,
        cache_read_input_tokens=cached_tokens,
        output_tokens=output_tokens,
        cost_usd=_cost_from_litellm(
            model_name, input_tokens, cached_tokens, output_tokens
        ),
    )


# Codex never reports cost, so we estimate it from LiteLLM's pricing table
# the same way Harbor's Codex.populate_context_post_run does. None (not $0)
# when the model is missing from the table.
def _cost_from_litellm(
    model_name: str | None,
    input_tokens: int,
    cached_tokens: int,
    output_tokens: int,
) -> float | None:
    if not model_name:
        return None
    try:
        import litellm
    except ImportError:
        logger.warning("litellm not available; leaving codex cost_usd as None")
        return None

    pricing = None
    for key in (model_name, model_name.split("/", 1)[-1]):
        entry = litellm.model_cost.get(key)
        if entry:
            pricing = entry
            break
    if pricing is None:
        logger.warning(
            "No LiteLLM pricing entry for model %r; leaving codex cost_usd "
            "as None",
            model_name,
        )
        return None

    input_rate = pricing.get("input_cost_per_token") or 0.0
    output_rate = pricing.get("output_cost_per_token") or 0.0
    cache_read_rate = pricing.get("cache_read_input_token_cost", input_rate)
    if cache_read_rate is None:
        cache_read_rate = input_rate

    uncached_input = max(0, input_tokens - cached_tokens)
    return (
        uncached_input * input_rate
        + cached_tokens * cache_read_rate
        + output_tokens * output_rate
    )


async def _session_from_latest(env: BaseEnvironment) -> CodexSession:
    path = await _find_latest_session_path(env)
    return CodexSession(session_id=_extract_uuid(path), session_jsonl_path=path)


class ResumableCodex(Resumable[CodexSession], Codex):
    def __init__(
        self,
        *args,
        disable_web_tools: bool | str = True,
        **kwargs,
    ) -> None:
        if str(disable_web_tools).lower() in {"1", "true", "yes", "on"}:
            kwargs["web_search"] = "disabled"
        Codex.__init__(self, *args, **kwargs)

    async def initial_run(
        self, instruction: str, env: BaseEnvironment
    ) -> CodexSession:
        await start_session(self, instruction, env)
        return await self._session_with_usage(env)

    async def resume(
        self,
        prior: CodexSession,
        instruction: str,
        env: BaseEnvironment,
    ) -> CodexSession:
        await self._exec_resume(prior.session_id, instruction, env)
        return await self._session_with_usage(env)

    async def _session_with_usage(self, env: BaseEnvironment) -> CodexSession:
        session = await _session_from_latest(env)
        stream_path = (
            EnvironmentPaths.agent_dir / self._OUTPUT_FILENAME
        ).as_posix()
        stream = await read_agent_stream(env, stream_path)
        session.usage = parse_codex_usage(stream, self.model_name)
        return session

    async def fork(
        self, prior: CodexSession, env: BaseEnvironment
    ) -> CodexSession:
        new_uuid = str(uuid.uuid4())
        src = prior.session_jsonl_path
        dst = _UUID_RE.sub(f"-{new_uuid}.jsonl", src, count=1)
        if dst == src:
            raise RuntimeError(
                f"fork: source path missing UUID suffix: {src!r}"
            )
        # codex-rs/rollout/src/list.rs matches the requested id against the
        # filename, then validates session_meta.payload.id on the rollout's
        # first line — both must match, so we cp and rewrite the id.
        rewrite = (
            "import json, sys\n"
            "path, new_id = sys.argv[1], sys.argv[2]\n"
            "lines = open(path).readlines()\n"
            "event = json.loads(lines[0])\n"
            "event['payload']['id'] = new_id\n"
            "lines[0] = json.dumps(event) + '\\n'\n"
            "open(path, 'w').writelines(lines)\n"
        )
        result = await env.exec(
            command=(
                f"set -e; "
                f"cp {shlex.quote(src)} {shlex.quote(dst)} && "
                f"python3 -c {shlex.quote(rewrite)} "
                f"{shlex.quote(dst)} {shlex.quote(new_uuid)}"
            )
        )
        if result.return_code != 0:
            raise RuntimeError(
                f"fork: failed to copy/rewrite session JSONL "
                f"{prior.session_id} → {new_uuid}: "
                f"exit={result.return_code} "
                f"stdout={(result.stdout or '').strip()!r} "
                f"stderr={(result.stderr or '').strip()!r}"
            )
        return CodexSession(session_id=new_uuid, session_jsonl_path=dst)

    async def _exec_resume(
        self,
        session_id: str,
        instruction: str,
        environment: BaseEnvironment,
    ) -> None:
        # Native run builds the provider config, auth, tool policy, and cleanup.
        # Replace only its session selector: --last could select the hint fork.
        self._selected_session = str(uuid.UUID(session_id))
        previous = self._resume
        self._resume = True
        try:
            await Codex.run(self, instruction, environment, AgentContext())
        finally:
            self._resume = previous
            self._selected_session = None

    async def exec_as_agent(self, environment, *, command, **kwargs):
        selected = getattr(self, "_selected_session", None)
        if selected and "codex exec resume --last " in command:
            command = command.replace("codex exec resume --last ", "codex exec resume ", 1)
            # Positional SESSION_ID belongs after options, before the prompt.
            command = command.replace("-- ", f"-- {shlex.quote(selected)} ", 1)
        return await super().exec_as_agent(environment, command=command, **kwargs)
