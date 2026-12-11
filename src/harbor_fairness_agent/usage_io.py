import json
import shlex

from harbor.environments.base import BaseEnvironment


async def read_agent_stream(env: BaseEnvironment, path: str) -> str:
    result = await env.exec(command=f"cat {shlex.quote(path)} 2>/dev/null")
    if result.return_code != 0:
        return ""
    return result.stdout or ""


def json_events(stream_text: str) -> list[dict]:
    events = []
    for line in stream_text.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events
