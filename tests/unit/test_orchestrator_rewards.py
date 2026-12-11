from dataclasses import dataclass

import pytest

from harbor_fairness_agent.rewards import REWARD_JSON_PATH, REWARD_TXT_PATH

# ---------------------------------------------------------------------------
# Fake env
# ---------------------------------------------------------------------------

@dataclass
class _ExecResult:
    stdout: str = ""
    stderr: str = ""
    return_code: int = 0


class _FakeEnv:
    """Dispatches commands by prefix; supports rm, bash, cat, mkdir, git, upload_dir."""

    def __init__(
        self,
        *,
        test_exit_code: int = 0,
        test_stdout: str = "test output",
        test_stderr: str = "",
        files: dict[str, str] | None = None,
    ) -> None:
        self._files = dict(files or {})
        self._test_exit_code = test_exit_code
        self._test_stdout = test_stdout
        self._test_stderr = test_stderr
        self.commands: list[str] = []

    async def exec(self, command: str, **_: object) -> _ExecResult:
        self.commands.append(command)
        if command.startswith("rm "):
            return _ExecResult(return_code=0)
        if command.startswith("test -e "):
            return _ExecResult(return_code=0 if REWARD_JSON_PATH in self._files else 1)
        if command.startswith("bash /tests/test.sh"):
            self._last_test_stdout_path = self._extract_redirect(command, ">", 0)
            self._last_test_stderr_path = self._extract_redirect(command, "2>", 1)
            return _ExecResult(return_code=self._test_exit_code, stderr=self._test_stderr)
        if command.startswith("mkdir "):
            return _ExecResult(return_code=0)
        if command.startswith("git "):
            return _ExecResult(return_code=0)
        if command.startswith("cat "):
            path = self._extract_path(command)
            # Test stdout/stderr capture paths
            if path == self._last_test_stdout_path:
                return _ExecResult(stdout=self._test_stdout)
            if path == self._last_test_stderr_path:
                return _ExecResult(stdout=self._test_stderr)
            # Any other cat: check files dict
            content = self._files.get(path)
            if content is not None:
                return _ExecResult(stdout=content)
            # Return empty for unknown paths (cat creates empty output on some systems)
            # but for reward files we want to signal missing
            if "reward" in path:
                return _ExecResult(return_code=1, stderr=f"cat: {path}: No such file")
            return _ExecResult(stdout="")
        return _ExecResult(return_code=0)

    def _extract_path(self, command: str) -> str:
        return command.split(" ", 1)[1].strip("'\"")

    @staticmethod
    def _extract_redirect(command: str, marker: str, idx: int) -> str:
        parts = command.split(marker, 2)
        if len(parts) <= idx + 1:
            return ""
        return parts[idx + 1].strip().split()[0].strip("'\"")

    async def upload_dir(self, source_dir, target_dir):
        self.commands.append(f"upload {source_dir} -> {target_dir}")


# ---------------------------------------------------------------------------
# Helper: isolate _run_test_script
# ---------------------------------------------------------------------------

class _FakeRecorder:
    def save_attempt(self, _attempt):
        pass


def _make_orchestrator(
    test_exit_code: int = 0,
    test_stdout: str = "out",
    test_stderr: str = "",
    files: dict[str, str] | None = None,
    max_iterations: int = 1,
):
    from pathlib import Path

    from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator

    env = _FakeEnv(
        test_exit_code=test_exit_code,
        test_stdout=test_stdout,
        test_stderr=test_stderr,
        files=files,
    )

    return env, Orchestrator(
        env=env,
        instruction="fix the bug",
        max_iterations=max_iterations,
        agents=object.__new__(LoopAgents),
        recorder=object.__new__(_FakeRecorder),
        tests_dir=Path("/tmp/tests"),
    )


# ---------------------------------------------------------------------------
# _run_test_script tests
# ---------------------------------------------------------------------------

async def test_exit_zero_reward_one_passes() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_TXT_PATH: "1"},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is True
    assert result.return_code == 0
    assert result.rewards == {"reward": 1.0}
    assert result.error is None


async def test_exit_zero_reward_json_one_passes() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_JSON_PATH: '{"reward": 1}'},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is True
    assert result.rewards == {"reward": 1.0}
    assert result.error is None


async def test_exit_zero_reward_json_multi_one_passes() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_JSON_PATH: '{"reward": 1, "coverage": 1}'},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is True
    assert result.rewards == {"reward": 1.0, "coverage": 1.0}


async def test_exit_zero_reward_zero_fails() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_TXT_PATH: "0"},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.return_code == 0
    assert result.rewards == {"reward": 0.0}
    assert result.error is None


async def test_nonzero_exit_reward_one_still_fails() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=1,
        files={REWARD_TXT_PATH: "1"},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.return_code == 1
    assert result.rewards == {"reward": 1.0}
    assert result.error is None


async def test_exit_zero_no_reward_file_fails() -> None:
    _env, orch = _make_orchestrator(test_exit_code=0)
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.rewards is None
    assert result.error is not None
    assert "reward file" in result.error


async def test_exit_zero_malformed_reward_json_fails() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_JSON_PATH: "{broken"},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.rewards is None
    assert result.error is not None
    assert "malformed" in result.error


async def test_exit_zero_nonfinite_reward_fails() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_TXT_PATH: "inf"},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.rewards is None
    assert result.error is not None
    assert "not finite" in result.error


async def test_json_precedence_over_txt() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={
            REWARD_JSON_PATH: '{"reward": 0}',
            REWARD_TXT_PATH: '1',
        },
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.rewards == {"reward": 0.0}


async def test_stale_reward_cleanup() -> None:
    env, orch = _make_orchestrator(test_exit_code=0)
    await orch._run_test_script(iteration=0)
    cmd_strs = env.commands
    rm_cmds = [c for c in cmd_strs if c.startswith("rm")]
    assert len(rm_cmds) == 1
    bash_idx = next(i for i, c in enumerate(cmd_strs) if c.startswith("bash"))
    rm_idx = next(i for i, c in enumerate(cmd_strs) if c.startswith("rm"))
    assert rm_idx < bash_idx


async def test_reward_zero_distinct_from_missing() -> None:
    _env0, orch0 = _make_orchestrator(test_exit_code=0, files={REWARD_TXT_PATH: "0"})
    r0 = await orch0._run_test_script(iteration=0)
    assert r0.rewards == {"reward": 0.0}

    _env_none, orch_none = _make_orchestrator(test_exit_code=0)
    r_none = await orch_none._run_test_script(iteration=0)
    assert r_none.rewards is None


async def test_exit_zero_json_boolean_rejected() -> None:
    _env, orch = _make_orchestrator(
        test_exit_code=0,
        files={REWARD_JSON_PATH: '{"reward": true}'},
    )
    result = await orch._run_test_script(iteration=0)
    assert result.passed is False
    assert result.rewards is None
    assert result.error is not None
    assert "not a finite number" in result.error


async def test_transport_error_propagates() -> None:
    """If env.exec raises, the exception propagates — not swallowed as failure."""

    class _BrokenEnv:
        def __init__(self):
            self.commands: list[str] = []

        async def exec(self, command: str, **_: object) -> _ExecResult:
            self.commands.append(command)
            raise ConnectionError("container lost")

        async def upload_dir(self, source_dir, target_dir):
            self.commands.append("upload")

    from pathlib import Path

    from harbor_fairness_agent.orchestrator import LoopAgents, Orchestrator

    broken = _BrokenEnv()
    orch = Orchestrator(
        env=broken,
        instruction="fix",
        max_iterations=1,
        agents=object.__new__(LoopAgents),
        recorder=object.__new__(_FakeRecorder),
        tests_dir=Path("/tmp/tests"),
    )
    with pytest.raises(ConnectionError, match="container lost"):
        await orch._run_test_script(iteration=0)
