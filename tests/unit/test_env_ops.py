"""Run repository snapshot helpers against real Git without Docker or models."""

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from harbor.environments.base import ExecResult

from harbor_fairness_agent._env_ops import (
    _git_diff_head_to_file,
    _git_reset_hard,
    _git_stash_apply,
    _git_stash_pop,
    _git_stash_push,
)


class LocalGitEnvironment:
    def __init__(self, root: Path, scratch: Path):
        self.root = root
        self.scratch = scratch

    async def exec(self, command: str, timeout_sec=None):
        process = await asyncio.create_subprocess_shell(
            command, cwd=self.root, env={**os.environ, "TMPDIR": str(self.scratch)},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_sec)
        return ExecResult(return_code=process.returncode, stdout=stdout.decode(), stderr=stderr.decode())

    def git(self, *args: str) -> str:
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True)


@pytest.fixture
def repository(tmp_path):
    assert shutil.which("git"), "Missing precondition: git must be installed"
    root = tmp_path / "solver tree"
    root.mkdir()
    scratch = tmp_path / "scratch space"
    scratch.mkdir()
    env = LocalGitEnvironment(root, scratch)
    env.git("init", "-q")
    (root / ".gitignore").write_text(".venv/\n")
    (root / "tracked.py").write_text("original\n")
    env.git("add", ".")
    env.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "Test fixture")
    return env


@pytest.mark.parametrize("solver_changed", [False, True])
async def test_restore_keeps_ignored_dependencies_and_solver_work(repository, solver_changed):
    env = repository
    dependency = env.root / ".venv" / "installed.txt"
    dependency.parent.mkdir()
    dependency.write_text("preinstalled dependency\n")
    if solver_changed:
        (env.root / "tracked.py").write_text("solver change\n")
        (env.root / "new source.py").write_text("solver's new source\n")
    stash = await _git_stash_push(env)
    await _git_stash_apply(env, stash)
    (env.root / "tracked.py").write_text("test modification\n")
    (env.root / "test-generated.txt").write_text("discard this\n")

    await _git_reset_hard(env)
    await _git_stash_pop(env, stash)

    assert dependency.read_text() == "preinstalled dependency\n"
    assert (env.root / "tracked.py").read_text() == ("solver change\n" if solver_changed else "original\n")
    assert not (env.root / "test-generated.txt").exists()
    if solver_changed:
        assert (env.root / "new source.py").read_text() == "solver's new source\n"


@pytest.mark.parametrize("name", ["new.py", "nested dir/new 'source'.py", "-new.py"])
async def test_diff_includes_untracked_source_without_changing_index(repository, name, tmp_path):
    env = repository
    source = env.root / name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("def answer():\n    return 42\n")
    index = env.root / ".git" / "index"
    index_before = index.read_bytes()

    patch = await _git_diff_head_to_file(env, str(tmp_path / "captured patch.diff"))

    assert "new file mode" in patch
    assert "+def answer():" in patch
    assert "+    return 42" in patch
    assert index.read_bytes() == index_before
    assert env.git("diff", "--cached") == ""
    assert not list(env.scratch.iterdir())


async def test_diff_covers_staged_unstaged_new_and_deleted_files(repository, tmp_path):
    env = repository
    (env.root / "tracked.py").write_text("staged\n")
    env.git("add", "tracked.py")
    (env.root / "tracked.py").write_text("working tree\n")
    (env.root / ".gitignore").unlink()
    (env.root / "new.py").write_text("new source\n")
    index = env.root / ".git" / "index"
    index_before = index.read_bytes()

    patch = await _git_diff_head_to_file(env, str(tmp_path / "mixed.patch"))

    assert "+working tree" in patch
    assert "+new source" in patch
    assert "deleted file mode" in patch
    assert index.read_bytes() == index_before
    assert "+staged" in env.git("diff", "--cached")


async def test_failed_diff_capture_keeps_index_and_removes_temporary_files(repository, tmp_path):
    env = repository
    (env.root / "new.py").write_text("new source\n")
    index = env.root / ".git" / "index"
    index_before = index.read_bytes()

    with pytest.raises(RuntimeError, match="Command failed"):
        await _git_diff_head_to_file(env, str(tmp_path))  # A directory cannot receive the patch.

    assert index.read_bytes() == index_before
    assert not list(env.scratch.iterdir())
