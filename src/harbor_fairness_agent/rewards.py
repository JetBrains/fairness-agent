"""Read and validate Harbor verifier reward files from inside the task environment."""

import json
import math
import shlex

from harbor.environments.base import BaseEnvironment

REWARD_JSON_PATH = "/logs/verifier/reward.json"
REWARD_TXT_PATH = "/logs/verifier/reward.txt"


async def remove_stale_rewards(env: BaseEnvironment) -> None:
    """Remove only reward.json and reward.txt so stale values cannot survive."""
    result = await env.exec(
        command=f"rm -f {shlex.quote(REWARD_JSON_PATH)} {shlex.quote(REWARD_TXT_PATH)}"
    )
    if result.return_code:
        raise RuntimeError("Cannot clear stale verifier rewards")


async def read_rewards(env: BaseEnvironment) -> tuple[dict[str, float] | None, str | None]:
    """Read reward file inside the environment; reward.json takes precedence.

    Returns (rewards, error). Missing or invalid files have an explicit error.
    Transport exceptions from env.exec propagate (not caught here).
    """
    json_result = await env.exec(
        command=f"cat {shlex.quote(REWARD_JSON_PATH)}",
    )
    if json_result.return_code == 0:
        raw = (json_result.stdout or "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            return None, f"malformed reward.json: {exc}"
        if not isinstance(data, dict):
            return None, f"reward.json must be a JSON object, got {type(data).__name__}"
        try:
            validated: dict[str, float] = {}
            for key, value in data.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return None, f"reward.json value for '{key}' is not a finite number"
                if not math.isfinite(value):
                    return None, f"reward.json value for '{key}' is not finite"
                validated[key] = float(value)
        except TypeError as exc:
            return None, f"reward.json validation error: {exc}"
        if not validated:
            return None, "reward.json must be nonempty"
        return validated, None

    exists = await env.exec(
        command=f"test -e {shlex.quote(REWARD_JSON_PATH)} || test -L {shlex.quote(REWARD_JSON_PATH)}"
    )
    if exists.return_code != 1:
        return None, "reward.json exists but cannot be read, or its existence could not be checked"

    txt_result = await env.exec(
        command=f"cat {shlex.quote(REWARD_TXT_PATH)}",
    )
    if txt_result.return_code == 0 and (txt_result.stdout or "").strip():
        raw = txt_result.stdout.strip()
        try:
            value = float(raw)
        except ValueError:
            return None, f"malformed reward.txt: cannot parse '{raw}' as a number"
        if not math.isfinite(value):
            return None, "reward.txt value is not finite"
        return {"reward": value}, None

    return None, "No readable verifier reward file"


def all_values_equal_one(rewards: dict[str, float]) -> bool:
    """All reward values must equal 1 for pass."""
    return bool(rewards) and all(v == 1 for v in rewards.values())
