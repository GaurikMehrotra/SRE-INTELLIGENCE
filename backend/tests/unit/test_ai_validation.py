import json

import httpx
import pytest

from app.modules.ai import validation
from app.modules.ai.pack import EvidencePack, PackItem
from app.modules.ai.providers.base import LLMConfig, ProviderError
from app.modules.ai.providers.http_providers import AnthropicProvider, OpenAICompatibleProvider


def item(ref: str, kind: str) -> PackItem:
    return PackItem(ref, kind, "test", "orders", None, f"{kind} {ref}", "", "", False, True, [])


def pack(sufficient: bool) -> EvidencePack:
    corr = {"sufficiency": {"sufficient": sufficient, "reasons": ["Top candidate score 0.20 is below 0.40"]}}
    return EvidencePack(
        {"number": 1}, [item("E1", "metric"), item("E2", "deployment"), item("E3", "metric")], corr, None
    )


OUTPUT = {
    "summary": "Orders errors rose after a deploy.",
    "observations": [
        {"statement": "Error rate rose", "evidence_refs": ["E1", "E99"]},
        {"statement": "Made-up fact", "evidence_refs": ["E42"]},
    ],
    "hypotheses": [
        {
            "statement": "Bad deploy",
            "confidence": "high",
            "supporting_evidence": ["E1", "E3"],
            "category": "deployment",
        },
        {"statement": "Deploy + metric", "confidence": "high", "supporting_evidence": ["E1", "E2"]},
        {"statement": "Uncited", "confidence": "medium", "supporting_evidence": []},
    ],
    "recommended_checks": [
        {"title": "Logs", "action_type": "query_logs", "params": {"service": "orders"}},
        {"title": "Shell", "action_type": "run_shell", "params": {"cmd": "rm -rf /"}},
        {"title": "Rollback", "action_type": "rollback_deployment", "params": {"service": "orders"}},
        {"title": "Bad params", "action_type": "query_logs", "params": {"service": "Bad Name!"}},
    ],
    "suggested_queries": [
        {"kind": "metrics", "spec": {"signal": "error_rate", "services": ["orders"]}},
        {"kind": "metrics", "spec": {"signal": "drop table"}},
    ],
}


def test_validation_drops_uncited_caps_confidence_and_filters_actions() -> None:
    parsed = validation.parse("summary", "```json\n" + json.dumps(OUTPUT) + "\n```")
    out, issues = validation.validate("summary", parsed, pack(sufficient=True))
    assert [o["evidence_refs"] for o in out["observations"]] == [["E1"]]
    confs = {h["statement"]: h["confidence"] for h in out["hypotheses"]}
    assert confs == {"Bad deploy": "medium", "Deploy + metric": "high"}  # same-kind support is capped
    assert [c["action_type"] for c in out["recommended_checks"]] == ["query_logs", "rollback_deployment"]
    assert out["recommended_checks"][1]["requires_approval"] is True
    assert len(out["suggested_queries"]) == 1
    codes = {i["code"] for i in issues}
    assert {
        "unknown_evidence_ref",
        "uncited_observation",
        "uncited_hypothesis",
        "confidence_capped",
        "unknown_action",
        "invalid_action_params",
        "invalid_query",
    } <= codes
    assert out["abstained"] is False


def test_abstention_enforced_when_evidence_insufficient() -> None:
    parsed = validation.parse("summary", json.dumps(OUTPUT))
    out, issues = validation.validate("summary", parsed, pack(sufficient=False))
    assert out["abstained"] is True and "insufficient" in out["abstention_reason"]
    assert all(h["confidence"] == "low" for h in out["hypotheses"])
    assert any(i["code"] == "abstention_enforced" for i in issues)


def test_parse_rejects_extra_fields_and_garbage() -> None:
    with pytest.raises(validation.ParseFailure):
        validation.parse("summary", "I think it's the database.")
    with pytest.raises(validation.ParseFailure):
        validation.parse("summary", json.dumps({"summary": "x", "execute": "rollback now"}))


async def test_anthropic_provider_parses_usage_and_retries_429() -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "rate"})
        assert req.headers["x-api-key"] == "k" and json.loads(req.content)["temperature"] == 0
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "{}"}],
                "usage": {"input_tokens": 11, "output_tokens": 3},
                "stop_reason": "end_turn",
            },
        )

    p = AnthropicProvider(
        LLMConfig("anthropic", "m", api_key="k", max_retries=2), httpx.MockTransport(handler)
    )
    r = await p.complete("sys", "user", max_tokens=10)
    assert (r.text, r.input_tokens, r.output_tokens, r.attempts) == ("{}", 11, 3, 2)
    await p.aclose()


async def test_openai_compatible_requires_base_url_and_fails_fast_on_4xx() -> None:
    p = OpenAICompatibleProvider(LLMConfig("openai_compatible", "llama"))
    with pytest.raises(ProviderError):
        await p.complete("s", "u", max_tokens=5)
    await p.aclose()
    t = httpx.MockTransport(lambda r: httpx.Response(401, text="bad key"))
    p = OpenAICompatibleProvider(LLMConfig("openai_compatible", "llama", base_url="http://llm:8000/v1"), t)
    with pytest.raises(ProviderError) as exc:
        await p.complete("s", "u", max_tokens=5)
    assert exc.value.status == 401 and not exc.value.retryable
    await p.aclose()
