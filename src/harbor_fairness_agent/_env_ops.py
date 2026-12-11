import logging
import shlex

from harbor.environments.base import BaseEnvironment, ExecResult

logger = logging.getLogger(__name__)


async def _exec(
    env: BaseEnvironment,
    command: str,
    timeout_sec: int | None = None,
    fail_loudly: bool = True,
) -> ExecResult:
    result = await env.exec(command=command, timeout_sec=timeout_sec)
    if fail_loudly and result.return_code != 0:
        raise RuntimeError(
            f"Command failed (exit {result.return_code}): {command}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
    return result


async def _read_file(env: BaseEnvironment, path: str) -> str:
    result = await _exec(env, f"cat {shlex.quote(path)}")
    return result.stdout or ""


async def _mkdir_p(env: BaseEnvironment, path: str) -> None:
    await _exec(env, f"mkdir -p {shlex.quote(path)}")


async def _git_diff_head_to_file(env: BaseEnvironment, path: str) -> str:
    # Intent-to-add makes new files visible to diff. Use a temporary index so
    # capturing an attempt cannot stage files or alter the solver's index.
    await _exec(env, f"""set -e
index=$(mktemp)
trap 'rm -f "$index" "$index.lock"' EXIT
export GIT_INDEX_FILE="$index"
git read-tree HEAD
git add --intent-to-add --all -- :/
git diff HEAD > {shlex.quote(path)}
""")
    return await _read_file(env, path)


async def _git_stash_push(env: BaseEnvironment) -> str | None:
    """Stash tracked + untracked changes. Returns the stash ref or None if nothing to stash.

    Note: this *removes* the changes from the working tree (that's what
    ``git stash push`` does). To get the agent's work back into the tree
    before running tests, call :func:`_git_stash_apply`.
    """
    status = await _exec(env, "git status --porcelain")
    no_changes = not (status.stdout or "").strip()
    if no_changes:
        return None
    await _exec(env, "git stash push -u --quiet -m fairness-stash")
    return "stash@{0}"


async def _git_stash_apply(env: BaseEnvironment, stash_ref: str | None) -> None:
    """Re-apply a stash without removing it from the stack."""
    if stash_ref is None:
        return
    await _exec(env, f"git stash apply --quiet {shlex.quote(stash_ref)}")


async def _git_stash_pop(env: BaseEnvironment, stash_ref: str | None) -> None:
    if stash_ref is None:
        return
    await _exec(env, f"git stash pop --quiet {shlex.quote(stash_ref)}")


async def _git_reset_hard(env: BaseEnvironment) -> None:
    await _exec(env, "git reset --hard --quiet")
    # The stash includes untracked files but not ignored dependencies from the
    # task image. Keep those ignored files during cleanup too.
    await _exec(env, "git clean -fd --quiet")
