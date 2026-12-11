import json

import pytest

from harbor_fairness_agent.agents.claude_code import parse_claude_usage
from harbor_fairness_agent.agents.codex import parse_codex_usage
from harbor_fairness_agent.protocols import UsageMetrics, aggregate_usage


def _claude_result_line(
    *,
    input_tokens: int = 15,
    cache_read: int = 403494,
    cache_creation: int = 44748,
    output_tokens: int = 3542,
    cost: float = 0.57,
) -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "total_cost_usd": cost,
            "usage": {
                "input_tokens": input_tokens,
                "cache_read_input_tokens": cache_read,
                "cache_creation_input_tokens": cache_creation,
                "output_tokens": output_tokens,
                "server_tool_use": {"web_search_requests": 0},
            },
        }
    )


def test_parse_claude_usage_extracts_result_event() -> None:
    stream = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init"}),
            json.dumps({"type": "assistant", "message": {}}),
            _claude_result_line(),
        ]
    )
    usage = parse_claude_usage(stream)
    assert usage == UsageMetrics(
        input_tokens=15,
        cache_read_input_tokens=403494,
        cache_creation_input_tokens=44748,
        output_tokens=3542,
        cost_usd=0.57,
    )


def test_parse_claude_usage_truncated_stream_is_all_null() -> None:
    stream = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init"}),
            '{"type": "assistant", "mess',  # killed mid-write
        ]
    )
    assert parse_claude_usage(stream) == UsageMetrics()


def test_parse_claude_usage_skips_trailing_garbage() -> None:
    stream = _claude_result_line() + "\nnot json at all\n"
    assert parse_claude_usage(stream).cost_usd == 0.57


def test_parse_claude_usage_empty_stream_is_all_null() -> None:
    assert parse_claude_usage("") == UsageMetrics()


def _codex_turn_line(
    *, input_tokens: int, cached: int, output_tokens: int
) -> str:
    return json.dumps(
        {
            "type": "turn.completed",
            "usage": {
                "input_tokens": input_tokens,
                "cached_input_tokens": cached,
                "output_tokens": output_tokens,
            },
        }
    )


def test_parse_codex_usage_sums_turns_without_cost() -> None:
    stream = "\n".join(
        [
            json.dumps({"type": "item.completed"}),
            _codex_turn_line(input_tokens=100, cached=60, output_tokens=10),
            _codex_turn_line(input_tokens=200, cached=140, output_tokens=30),
        ]
    )
    usage = parse_codex_usage(stream, model_name=None)
    assert usage == UsageMetrics(
        input_tokens=300,
        cache_read_input_tokens=200,
        cache_creation_input_tokens=None,
        output_tokens=40,
        cost_usd=None,
    )


def test_parse_codex_usage_no_turns_is_all_null() -> None:
    stream = json.dumps({"type": "item.completed"})
    assert parse_codex_usage(stream, model_name="gpt-5") == UsageMetrics()


def test_parse_codex_usage_costs_via_litellm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import litellm

    monkeypatch.setattr(
        litellm,
        "model_cost",
        {
            "fake-model": {
                "input_cost_per_token": 2e-6,
                "output_cost_per_token": 8e-6,
                "cache_read_input_token_cost": 5e-7,
            }
        },
    )
    stream = _codex_turn_line(input_tokens=1000, cached=400, output_tokens=50)
    usage = parse_codex_usage(stream, model_name="openai/fake-model")
    assert usage.cost_usd == pytest.approx(
        600 * 2e-6 + 400 * 5e-7 + 50 * 8e-6
    )


def test_parse_codex_usage_unknown_model_leaves_cost_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import litellm

    monkeypatch.setattr(litellm, "model_cost", {})
    stream = _codex_turn_line(input_tokens=1000, cached=400, output_tokens=50)
    usage = parse_codex_usage(stream, model_name="mystery-model")
    assert usage.cost_usd is None
    assert usage.input_tokens == 1000


def test_aggregate_usage_sums_available_fields() -> None:
    totals = aggregate_usage(
        [
            UsageMetrics(input_tokens=10, output_tokens=1, cost_usd=0.5),
            None,
            UsageMetrics(input_tokens=20, cache_read_input_tokens=7),
        ]
    )
    assert totals == UsageMetrics(
        input_tokens=30,
        cache_read_input_tokens=7,
        cache_creation_input_tokens=None,
        output_tokens=1,
        cost_usd=0.5,
    )


def test_aggregate_usage_all_missing_is_all_null() -> None:
    assert aggregate_usage([None, UsageMetrics()]) == UsageMetrics()
    assert aggregate_usage([]) == UsageMetrics()
