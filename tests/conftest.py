"""Shared fixtures for integration tests.

Image build pattern:
    - The session-scoped ``example_task_image`` fixture builds the
      example-task Docker image exactly once per pytest session. Under
      pytest-xdist, the build is coordinated across workers via a file lock
      (Docker also serialises builds of the same tag internally, so the lock
      is belt-and-suspenders).

Per-test isolation:
    - The function-scoped ``example_task_env`` fixture spins up a fresh
      ``DockerEnvironment`` (= a new container) for each test and tears it
      down at test end. There is no cross-test container reuse.
"""

import asyncio
import os
import time
from pathlib import Path

import pytest
import pytest_asyncio
from harbor.environments.docker.docker import DockerEnvironment
from harbor.models.task.task import Task
from harbor.models.trial.paths import TrialPaths

EXAMPLE_TASK_DIR = Path(__file__).parent / "fixtures" / "example-task"


@pytest.fixture(scope="session")
def example_task() -> Task:
    return Task(EXAMPLE_TASK_DIR)


@pytest.fixture(scope="session")
def example_task_image(tmp_path_factory, worker_id, example_task: Task) -> str:
    """Ensure the example-task Docker image is built exactly once per session.

    Returns the image tag (``hb__example-task``) once the build is complete.
    """
    image_tag = f"hb__{example_task.name}"

    if worker_id == "master":
        _build_image_once(example_task, tmp_path_factory.mktemp("image-build"))
        return image_tag

    # xdist: serialize across workers with a file lock on the shared root tmp.
    root_tmp = tmp_path_factory.getbasetemp().parent
    lock_path = root_tmp / "fairness-image.lock"
    marker_path = root_tmp / "fairness-image.ready"
    deadline = time.time() + 600
    while True:
        if marker_path.exists():
            return image_tag
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.time() > deadline:
                raise TimeoutError("Timed out waiting for example-task image build")
            time.sleep(2)
            continue
        try:
            _build_image_once(example_task, tmp_path_factory.mktemp("image-build"))
            marker_path.write_text("ok")
            return image_tag
        finally:
            os.close(fd)
            try:
                os.unlink(str(lock_path))
            except FileNotFoundError:
                pass


def _build_image_once(task: Task, scratch_dir: Path) -> None:
    """Trigger an image build by starting+stopping a throwaway environment."""
    trial_paths = TrialPaths(scratch_dir)
    trial_paths.mkdir()
    env = DockerEnvironment(
        environment_dir=task.paths.environment_dir,
        environment_name=task.name,
        session_id=f"{task.name}__image-build",
        trial_paths=trial_paths,
        task_env_config=task.config.environment,
    )

    async def _go() -> None:
        await env.start(force_build=False)
        await env.stop(delete=True)

    asyncio.run(_go())


@pytest_asyncio.fixture
async def example_task_env(
    tmp_path: Path, example_task: Task, example_task_image: str
) -> DockerEnvironment:
    """Spin up a fresh container for one test and tear it down after."""
    trial_paths = TrialPaths(tmp_path / "trial")
    trial_paths.mkdir()
    env = DockerEnvironment(
        environment_dir=example_task.paths.environment_dir,
        environment_name=example_task.name,
        session_id=f"{example_task.name}__{tmp_path.name}",
        trial_paths=trial_paths,
        task_env_config=example_task.config.environment,
    )
    await env.start(force_build=False)
    try:
        yield env
    finally:
        await env.stop(delete=True)


@pytest.fixture
def trial_paths(tmp_path: Path) -> TrialPaths:
    paths = TrialPaths(tmp_path / "trial")
    paths.mkdir()
    return paths
