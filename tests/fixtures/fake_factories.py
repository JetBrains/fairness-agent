"""Fake :class:`AgentPair` factories used by integration tests.

Tests point ``[agent].kind`` at one of these via the ``module:callable``
import-path form, e.g.::

    [agent]
    kind = "tests.fixtures.fake_factories:make_recovering_pair"

The signature matches the production builders in
:mod:`harbor_fairness_agent.factory`: each factory takes the agent kwargs
dict and the agent ``logs_dir`` and returns an
:class:`~harbor_fairness_agent.factory.AgentPair`.
"""

from pathlib import Path
from typing import Any

from harbor_fairness_agent.factory import AgentPair
from tests.fakes import (
    apply_patch_only_file_action,
    apply_patch_revert_file_action,
    canned_analysis_json,
    make_fake_coding,
    make_fake_hint,
)


def make_recovering_pair(
    kwargs: dict[str, Any], logs_dir: Path, extra_env: dict[str, str]
) -> AgentPair:
    """Two-iteration recovery scenario: iter 0 applies the oracle patch
    but reverts ``src/_pytest/fixtures.py``; iter 1 re-applies just that
    file. Tests pass on iter 1.
    """
    patch_path = "/solution/pr-644.patch"
    revert_file = "pydantic/main.py"
    return AgentPair(
        coding=make_fake_coding(
            actions=[
                apply_patch_revert_file_action(patch_path, revert_file),
                apply_patch_only_file_action(patch_path, revert_file),
            ],
            logs_dir=logs_dir / "coding",
        ),
        hint=make_fake_hint(
            analyses=[
                canned_analysis_json(
                    problem_diagnosis="fixture-error path still leaks pytest internals",
                    hint="fixture-value errors should suppress internal tracebacks like other usage errors",
                    instruction_analysis="consistent error-message cleanup is inferable from the instruction",
                    classification="agent_mistake",
                ),
            ],
            logs_dir=logs_dir / "hint",
        ),
    )
