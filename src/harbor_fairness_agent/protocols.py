from dataclasses import dataclass
from enum import StrEnum

from pydantic import field_validator
from pydantic.dataclasses import dataclass as pydantic_dataclass


@dataclass
class TestResult:
    passed: bool
    return_code: int
    stdout: str
    stderr: str
    rewards: dict[str, float] | None = None
    error: str | None = None

    __test__ = False  # tell pytest not to collect this as a test class


class Classification(StrEnum):

    AGENT_MISTAKE = "agent_mistake"   # task fair; agent made an error
    UNFAIR_TASK = "unfair_task"       # instruction underspecified, or tests
                                      # check unstated / over-specific behaviour
    UNSURE = "unsure"                 # cannot determine
    FAIR_TASK = "fair_task"           # only for an attempt that passed


class PassAnalysisMode(StrEnum):
    NEVER = "never"
    FIRST = "first"
    ANY = "any"


@pydantic_dataclass
class FairnessAnalysis:

    iteration: int
    problem_diagnosis: str = "(missing problem_diagnosis)"
    hint: str = "(missing hint)"
    instruction_analysis: str = "(missing instruction_analysis)"
    classification: Classification = Classification.UNSURE

    @field_validator("classification", mode="before")
    @classmethod
    def _coerce_classification(cls, v: object) -> Classification:
        if isinstance(v, Classification):
            return v
        try:
            return Classification(v) if v else Classification.UNSURE
        except ValueError:
            return Classification.UNSURE


@dataclass
class UsageMetrics:
    # Fields hold whatever the inner agent's CLI reports. Codex reports
    # input_tokens inclusive of cached tokens and has no cache-creation
    # notion, so cache_creation_input_tokens stays None there.
    input_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


def aggregate_usage(usages: list[UsageMetrics | None], *, require_complete: bool = False) -> UsageMetrics:
    def total(field: str) -> int | float | None:
        values = [
            v for u in usages if u is not None
            if (v := getattr(u, field)) is not None
        ]
        return sum(values) if values and (not require_complete or len(values) == len(usages)) else None

    return UsageMetrics(
        input_tokens=total("input_tokens"),
        cache_read_input_tokens=total("cache_read_input_tokens"),
        cache_creation_input_tokens=total("cache_creation_input_tokens"),
        output_tokens=total("output_tokens"),
        cost_usd=total("cost_usd"),
    )


@dataclass
class AgentAttempt:

    iteration: int
    diff: str
    test_result: TestResult
    analysis: FairnessAnalysis | None = None
    usage: UsageMetrics | None = None
