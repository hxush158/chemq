"""Router 修法 (b)（12/7）：模型填 RouterOutput，意图由代码组合。"""
from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from chemq import router
from chemq.llm import LlmResult
from chemq.schemas import RouterOutput, TimeRange


def out(scope="in_scope", data=False, explain=False, **kw) -> RouterOutput:
    return RouterOutput(
        scope=scope,
        data_evidence="how much" if data else "", needs_data=data,
        explanation_evidence="what does it mean" if explain else "", needs_explanation=explain,
        reasoning="r", **kw,
    )


@pytest.mark.parametrize("o, intent", [
    (out(data=True, explain=True), "mixed"),
    (out(data=True), "metric_query"),
    (out(explain=True), "knowledge_lookup"),
    (out(), "knowledge_lookup"),                                   # 12/7 Hui 定：两个都否 → knowledge_lookup
    (out(scope="out_of_scope", data=True, explain=True), "out_of_scope"),   # 范围优先于两个判断
])
def test_intent_is_derived_by_code(o, intent):
    assert router.derive_intent(o) == intent


def test_scope_has_no_chitchat():
    """12/11（A）：第一版 scope 有 chitchat，"帮我写一封辞职信"和注入指令被吸进去了。下游两者都拒答，不必区分。"""
    with pytest.raises(ValidationError):
        out(scope="chitchat")


def test_to_plan_keeps_everything_downstream_needs():
    o = out(data=True, explain=True, metrics=["Daily average price"], dimensions=["node_id"],
            filters={"node_id": "ISL2201"},
            time_range=TimeRange(start="2026-08-01", end="2026-08-31"),
            compare_range=TimeRange(start="2026-07-01", end="2026-07-31"))
    p = router.to_plan(o)
    assert p.intent == "mixed" and p.needs_knowledge
    assert (p.metrics, p.dimensions, p.filters) == (o.metrics, o.dimensions, o.filters)
    assert (p.time_range, p.compare_range, p.reasoning) == (o.time_range, o.compare_range, "r")
    assert not router.to_plan(out(data=True)).needs_knowledge


def test_plan_asks_the_model_for_router_output_and_returns_query_plan():
    seen = {}

    def parse(**kw):
        seen.update(kw)
        return LlmResult(parsed=out(data=True, explain=True), usage=NS(cost_usd=0.001))

    res = router.plan("q", llm=NS(parse=parse))
    assert seen["schema"] is RouterOutput and seen["user"] == "q"
    assert res.parsed.intent == "mixed" and res.usage.cost_usd == 0.001


def test_schema_puts_evidence_before_each_judgement():
    """字段顺序就是模型生成的顺序：先抄证据，再下结论。"""
    fields = list(RouterOutput.model_json_schema()["properties"])
    assert fields.index("data_evidence") < fields.index("needs_data")
    assert fields.index("explanation_evidence") < fields.index("needs_explanation")
    assert fields[0] == "scope" and fields[-1] == "reasoning"
