import dataclasses

from harbor_fairness_agent.protocols import (
    AgentAttempt,
    Classification,
    FairnessAnalysis,
    TestResult,
)
from harbor_fairness_agent.results import FairnessResult


def _analysis() -> FairnessAnalysis:
    return FairnessAnalysis(
        problem_diagnosis="diag",
        hint="h",
        instruction_analysis="ia",
        classification=Classification.AGENT_MISTAKE,
        iteration=0,
    )


def test_fairness_result_serializes() -> None:
    analysis = _analysis()
    final = TestResult(passed=True, return_code=0, stdout="ok", stderr="")
    result = FairnessResult(
        passed=True,
        iterations=2,
        final_diff="d",
        final_test_result=final,
        analyses=[analysis],
        attempts=[
            AgentAttempt(iteration=0, diff="d0", test_result=final, analysis=analysis),
        ],
    )
    payload = dataclasses.asdict(result)
    assert payload["passed"] is True
    assert payload["iterations"] == 2
    assert payload["analyses"][0]["hint"] == "h"
    assert payload["analyses"][0]["problem_diagnosis"] == "diag"
    assert payload["analyses"][0]["classification"] == "agent_mistake"
    assert payload["attempts"][0]["analysis"]["iteration"] == 0


def test_agent_attempt_optional_analysis_defaults_none() -> None:
    final = TestResult(passed=True, return_code=0, stdout="", stderr="")
    a = AgentAttempt(iteration=0, diff="d", test_result=final)
    assert a.analysis is None
