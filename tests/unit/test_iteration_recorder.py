import json
from pathlib import Path

from harbor_fairness_agent.protocols import (
    AgentAttempt,
    Classification,
    FairnessAnalysis,
    TestResult,
    UsageMetrics,
)
from harbor_fairness_agent.recording import IterationRecorder
from harbor_fairness_agent.results import FairnessResult


def _passing(stdout: str = "ok", stderr: str = "") -> TestResult:
    return TestResult(passed=True, return_code=0, stdout=stdout, stderr=stderr)


def _failing(stdout: str = "FAIL\n", stderr: str = "ERR\n") -> TestResult:
    return TestResult(passed=False, return_code=1, stdout=stdout, stderr=stderr)


def _analysis(
    hint: str = "h",
    problem_diagnosis: str = "diag",
    instruction_analysis: str = "ia",
    classification: Classification = Classification.AGENT_MISTAKE,
    iteration: int = 0,
) -> FairnessAnalysis:
    return FairnessAnalysis(
        problem_diagnosis=problem_diagnosis,
        hint=hint,
        instruction_analysis=instruction_analysis,
        classification=classification,
        iteration=iteration,
    )


def test_save_attempt_writes_diff_and_test_streams(tmp_path: Path) -> None:
    rec = IterationRecorder(tmp_path)
    rec.save_attempt(
        AgentAttempt(
            iteration=2,
            diff="diff --git a/foo b/foo\n--- a/foo\n+++ b/foo\n@@ -1 +1 @@\n-x\n+y\n",
            test_result=_failing(stdout="OUT\n", stderr="ERR\n"),
        )
    )
    d = tmp_path / "2"
    assert "diff --git" in (d / "diff.patch").read_text()
    assert (d / "test-stdout.txt").read_text() == "OUT\n"
    assert (d / "test-stderr.txt").read_text() == "ERR\n"
    assert (d / "exit-code.txt").read_text() == "1"
    # No analysis on this attempt → no hint files. No usage either.
    assert not (d / "hint.md").exists()
    assert not (d / "analysis.json").exists()
    assert not (d / "usage.json").exists()


def test_save_attempt_writes_usage_when_present(tmp_path: Path) -> None:
    rec = IterationRecorder(tmp_path)
    rec.save_attempt(
        AgentAttempt(
            iteration=1,
            diff="",
            test_result=_failing(),
            usage=UsageMetrics(
                input_tokens=15,
                cache_read_input_tokens=100,
                cache_creation_input_tokens=200,
                output_tokens=50,
                cost_usd=0.25,
            ),
        )
    )
    payload = json.loads((tmp_path / "1" / "usage.json").read_text())
    assert payload == {
        "iteration": 1,
        "agent": "coding",
        "usage": {
            "input_tokens": 15,
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 200,
            "output_tokens": 50,
            "cost_usd": 0.25,
        },
    }


def test_save_attempt_writes_hint_and_analysis_when_present(tmp_path: Path) -> None:
    rec = IterationRecorder(tmp_path)
    rec.save_attempt(
        AgentAttempt(
            iteration=0,
            diff="",
            test_result=_failing(),
            analysis=_analysis(
                hint="try calling foo()",
                problem_diagnosis="agent called bar() instead of foo()",
                instruction_analysis="instruction explicitly named foo()",
                classification=Classification.AGENT_MISTAKE,
            ),
        )
    )
    d = tmp_path / "0"
    rendered = (d / "hint.md").read_text()
    assert rendered == (
        "# Iteration 0\n\n"
        "## Problem diagnosis\nagent called bar() instead of foo()\n\n"
        "## Hint\ntry calling foo()\n\n"
        "## Instruction analysis\ninstruction explicitly named foo()\n\n"
        "**Classification**: agent_mistake\n"
    )

    payload = json.loads((d / "analysis.json").read_text())
    assert payload == {
        "problem_diagnosis": "agent called bar() instead of foo()",
        "hint": "try calling foo()",
        "instruction_analysis": "instruction explicitly named foo()",
        "classification": "agent_mistake",
        "iteration": 0,
    }


def test_save_attempt_omits_hint_section_for_pass_analysis(tmp_path: Path) -> None:
    rec = IterationRecorder(tmp_path)
    rec.save_attempt(
        AgentAttempt(
            iteration=0,
            diff="",
            test_result=_passing(),
            analysis=_analysis(
                hint="",
                problem_diagnosis="TESTS OK: covers the behavior",
                instruction_analysis="everything is stated",
                classification=Classification.FAIR_TASK,
            ),
        )
    )
    assert (tmp_path / "0" / "hint.md").read_text() == (
        "# Iteration 0\n\n"
        "## Problem diagnosis\nTESTS OK: covers the behavior\n\n"
        "## Instruction analysis\neverything is stated\n\n"
        "**Classification**: fair_task\n"
    )
    payload = json.loads((tmp_path / "0" / "analysis.json").read_text())
    assert payload["hint"] == ""
    assert payload["classification"] == "fair_task"


def test_write_summary_serializes_result(tmp_path: Path) -> None:
    rec = IterationRecorder(tmp_path)
    analysis = _analysis(hint="h")
    final = _passing()
    result = FairnessResult(
        passed=True,
        iterations=2,
        final_diff="diff",
        final_test_result=final,
        analyses=[analysis],
        attempts=[
            AgentAttempt(
                iteration=0,
                diff="d0",
                test_result=final,
                analysis=analysis,
                usage=UsageMetrics(input_tokens=10, output_tokens=2, cost_usd=0.1),
            ),
            AgentAttempt(iteration=1, diff="d1", test_result=final),
        ],
    )
    rec.write_summary(result)
    payload = json.loads((tmp_path / "summary.json").read_text())
    assert payload["passed"] is True
    assert payload["iterations"] == 2
    assert payload["analyses"][0]["hint"] == "h"
    assert payload["analyses"][0]["classification"] == "agent_mistake"
    assert payload["final_test_result"]["passed"] is True
    assert payload["usage"][0] == {
        "iteration": 0,
        "agent": "coding",
        "usage": {
            "input_tokens": 10,
            "cache_read_input_tokens": None,
            "cache_creation_input_tokens": None,
            "output_tokens": 2,
            "cost_usd": 0.1,
        },
    }
    assert payload["usage"][1] == {
        "iteration": 1,
        "agent": "coding",
        "usage": None,
    }
    assert payload["usage_totals"] == {
        "input_tokens": 10,
        "cache_read_input_tokens": None,
        "cache_creation_input_tokens": None,
        "output_tokens": 2,
        "cost_usd": 0.1,
    }
