from dataclasses import dataclass

import pytest

from harbor_fairness_agent.rewards import (
    REWARD_JSON_PATH,
    REWARD_TXT_PATH,
    all_values_equal_one,
    read_rewards,
    remove_stale_rewards,
)

# ---------------------------------------------------------------------------
# Fake env
# ---------------------------------------------------------------------------

@dataclass
class _ExecResult:
    stdout: str = ""
    stderr: str = ""
    return_code: int = 0


class _FakeEnv:
    """Responds to cat and rm commands based on a content map."""

    def __init__(self, files: dict[str, str] | None = None) -> None:
        self._files = dict(files or {})
        self.commands: list[str] = []

    async def exec(self, command: str, **_: object) -> _ExecResult:
        self.commands.append(command)
        if command.startswith("rm "):
            # rm -f always succeeds
            return _ExecResult(return_code=0)
        if command.startswith("test -e "):
            return _ExecResult(return_code=0 if REWARD_JSON_PATH in self._files else 1)
        if command.startswith("cat "):
            # extract path (strip quotes)
            path = command.split(" ", 1)[1].strip("'\"")
            content = self._files.get(path)
            if content is None:
                return _ExecResult(return_code=1, stderr=f"cat: {path}: No such file or directory")
            return _ExecResult(stdout=content)
        return _ExecResult(return_code=0)


# ---------------------------------------------------------------------------
# remove_stale_rewards
# ---------------------------------------------------------------------------

async def test_remove_stale_rewards_issues_rm() -> None:
    env = _FakeEnv()
    await remove_stale_rewards(env)
    assert len(env.commands) == 1
    assert "rm" in env.commands[0]
    assert REWARD_JSON_PATH in env.commands[0]
    assert REWARD_TXT_PATH in env.commands[0]


# ---------------------------------------------------------------------------
# read_rewards — no files
# ---------------------------------------------------------------------------

async def test_read_rewards_no_files_returns_none() -> None:
    env = _FakeEnv()
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None


# ---------------------------------------------------------------------------
# read_rewards — reward.json precedence
# ---------------------------------------------------------------------------

async def test_read_rewards_json_takes_precedence_over_txt() -> None:
    env = _FakeEnv({
        REWARD_JSON_PATH: '{"reward": 0.5}',
        REWARD_TXT_PATH: '1',
    })
    rewards, error = await read_rewards(env)
    assert error is None
    assert rewards == {"reward": 0.5}


async def test_read_rewards_json_empty_does_not_fall_back() -> None:
    env = _FakeEnv({
        REWARD_JSON_PATH: "  ",
        REWARD_TXT_PATH: "1",
    })
    rewards, error = await read_rewards(env)
    assert error is not None
    assert rewards is None


async def test_unreadable_json_does_not_use_passing_text() -> None:
    class Unreadable(_FakeEnv):
        async def exec(self, command, **kwargs):
            if command == f"cat {REWARD_JSON_PATH}":
                return _ExecResult(return_code=1, stderr="Permission denied")
            return await super().exec(command, **kwargs)

    rewards, error = await read_rewards(Unreadable({REWARD_JSON_PATH: "{}", REWARD_TXT_PATH: "1"}))
    assert rewards is None
    assert "cannot be read" in error


# ---------------------------------------------------------------------------
# read_rewards — reward.txt fallback
# ---------------------------------------------------------------------------

async def test_read_rewards_txt_valid() -> None:
    env = _FakeEnv({REWARD_TXT_PATH: "1"})
    rewards, error = await read_rewards(env)
    assert error is None
    assert rewards == {"reward": 1.0}


async def test_read_rewards_txt_zero() -> None:
    env = _FakeEnv({REWARD_TXT_PATH: "0"})
    rewards, error = await read_rewards(env)
    assert error is None
    assert rewards == {"reward": 0.0}


async def test_read_rewards_txt_malformed() -> None:
    env = _FakeEnv({REWARD_TXT_PATH: "not-a-number"})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "malformed reward.txt" in error


async def test_read_rewards_txt_inf() -> None:
    env = _FakeEnv({REWARD_TXT_PATH: "inf"})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not finite" in error


# ---------------------------------------------------------------------------
# read_rewards — reward.json validation
# ---------------------------------------------------------------------------

async def test_read_rewards_json_valid_single() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": 1}'})
    rewards, error = await read_rewards(env)
    assert error is None
    assert rewards == {"reward": 1.0}


async def test_read_rewards_json_valid_multiple() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": 1, "steps": 3}'})
    rewards, error = await read_rewards(env)
    assert error is None
    assert rewards == {"reward": 1.0, "steps": 3.0}


async def test_read_rewards_json_empty_object_is_invalid() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: "{}"})
    rewards, error = await read_rewards(env)
    assert error is not None
    assert rewards is None


async def test_read_rewards_json_malformed() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: "{not json"})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "malformed reward.json" in error


async def test_read_rewards_json_not_object() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: "[1, 2]"})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "must be a JSON object" in error


async def test_read_rewards_json_boolean_value_rejected() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": true}'})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not a finite number" in error


async def test_read_rewards_json_string_value_rejected() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": "high"}'})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not a finite number" in error


async def test_read_rewards_json_null_value_rejected() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": null}'})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not a finite number" in error


async def test_read_rewards_json_nonfinite_nan() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": NaN}'})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not finite" in error


async def test_read_rewards_json_nonfinite_infinity() -> None:
    env = _FakeEnv({REWARD_JSON_PATH: '{"reward": Infinity}'})
    rewards, error = await read_rewards(env)
    assert rewards is None
    assert error is not None
    assert "not finite" in error


# ---------------------------------------------------------------------------
# all_values_equal_one
# ---------------------------------------------------------------------------

def test_all_one_true() -> None:
    assert all_values_equal_one({"reward": 1}) is True


def test_all_one_multiple_true() -> None:
    assert all_values_equal_one({"reward": 1, "steps": 1}) is True


def test_all_one_float_true() -> None:
    assert all_values_equal_one({"reward": 1.0}) is True


def test_all_one_zero_false() -> None:
    assert all_values_equal_one({"reward": 0}) is False


def test_all_one_partial_false() -> None:
    assert all_values_equal_one({"reward": 1, "steps": 0}) is False


def test_all_one_empty_false() -> None:
    assert all_values_equal_one({}) is False


def test_all_one_mixed_false() -> None:
    assert all_values_equal_one({"a": 1, "b": 1, "c": 0.5}) is False


# ---------------------------------------------------------------------------
# Transport errors propagate (not caught)
# ---------------------------------------------------------------------------

class _BrokenEnv:
    """Simulates transport failure by raising."""

    async def exec(self, command: str, **_: object) -> _ExecResult:
        raise ConnectionError("container unreachable")


async def test_read_rewards_transport_error_propagates() -> None:
    with pytest.raises(ConnectionError, match="container unreachable"):
        await read_rewards(_BrokenEnv())
