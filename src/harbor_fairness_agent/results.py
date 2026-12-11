from dataclasses import dataclass, field

from harbor_fairness_agent.protocols import (
    AgentAttempt,
    FairnessAnalysis,
    TestResult,
)


@dataclass
class FairnessResult:
    passed: bool
    iterations: int
    final_diff: str
    final_test_result: TestResult
    analyses: list[FairnessAnalysis] = field(default_factory=list)
    attempts: list[AgentAttempt] = field(default_factory=list)
