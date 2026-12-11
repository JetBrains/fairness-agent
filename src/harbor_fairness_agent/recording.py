
import dataclasses
import json
from pathlib import Path
from typing import Any

from harbor_fairness_agent.protocols import (
    AgentAttempt,
    FairnessAnalysis,
    aggregate_usage,
)
from harbor_fairness_agent.results import FairnessResult


# Usage is only ever collected for coding runs (the hint agent's runs are
# excluded by design), but the record says so explicitly so readers of the
# artifacts don't have to know that.
def _usage_record(attempt: AgentAttempt) -> dict[str, Any]:
    return {
        "iteration": attempt.iteration,
        "agent": "coding",
        "usage": (
            dataclasses.asdict(attempt.usage)
            if attempt.usage is not None
            else None
        ),
    }


def render_analysis_markdown(analysis: FairnessAnalysis) -> str:
    hint_section = f"## Hint\n{analysis.hint}\n\n" if analysis.hint else ""
    return (
        f"# Iteration {analysis.iteration}\n\n"
        f"## Problem diagnosis\n{analysis.problem_diagnosis}\n\n"
        f"{hint_section}"
        f"## Instruction analysis\n{analysis.instruction_analysis}\n\n"
        f"**Classification**: {analysis.classification.value}\n"
    )


class IterationRecorder:
    def __init__(self, root: Path | str) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def save_attempt(self, attempt: AgentAttempt) -> None:
        d = self._root / str(attempt.iteration)
        d.mkdir(parents=True, exist_ok=True)
        (d / "diff.patch").write_text(attempt.diff)
        (d / "test-stdout.txt").write_text(attempt.test_result.stdout)
        (d / "test-stderr.txt").write_text(attempt.test_result.stderr)
        (d / "exit-code.txt").write_text(str(attempt.test_result.return_code))
        if attempt.analysis is not None:
            (d / "hint.md").write_text(render_analysis_markdown(attempt.analysis))
            (d / "analysis.json").write_text(
                json.dumps(dataclasses.asdict(attempt.analysis), indent=2)
            )
        if attempt.usage is not None:
            (d / "usage.json").write_text(
                json.dumps(_usage_record(attempt), indent=2)
            )

    def write_summary(self, result: FairnessResult) -> None:
        payload: dict[str, Any] = {
            "passed": result.passed,
            "iterations": result.iterations,
            "analyses": [dataclasses.asdict(a) for a in result.analyses],
            "final_test_result": dataclasses.asdict(result.final_test_result),
            "usage": [_usage_record(a) for a in result.attempts],
            "usage_totals": dataclasses.asdict(
                aggregate_usage([a.usage for a in result.attempts])
            ),
        }
        (self._root / "summary.json").write_text(json.dumps(payload, indent=2))
