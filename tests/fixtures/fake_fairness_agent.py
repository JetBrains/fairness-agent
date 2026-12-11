"""``FairnessAgent`` variant for integration tests that drive a real
``harbor run``. Only overrides :meth:`setup` to upload ``/solution``, which
Harbor otherwise uploads for ``OracleAgent`` alone and which the fake coding
agents apply as their patch.
"""

from pathlib import Path

from harbor.environments.base import BaseEnvironment

from harbor_fairness_agent.fairness_agent import FairnessAgent

_EXAMPLE_TASK_DIR = Path(__file__).parent / "example-task"


class SolutionUploadingFairnessAgent(FairnessAgent):
    @staticmethod
    def name() -> str:
        return "test-uploading-fairness"

    async def setup(self, environment: BaseEnvironment) -> None:
        await environment.upload_dir(
            source_dir=_EXAMPLE_TASK_DIR / "solution", target_dir="/solution"
        )
        await super().setup(environment)
