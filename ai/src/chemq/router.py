"""W1 交付物：意图路由（NL -> QueryPlan）。

验收标准（见 domains/<领域>/eval/golden.jsonl 的 intent 字段）：
  · 意图分类准确率 ≥ 90%
  · 单次调用成本 < $0.002，P95 延迟 < 1.5s（用 haiku）
  · 缓存命中时 cache_read_tokens > 0（证明 prompt caching 生效）

TODO(W1):
  1. 读领域包的 metric_dictionary.yaml，渲染成 system 前缀
  2. 用 Llm.parse(schema=QueryPlan) 拿结构化结果
  3. 写 5 条 few-shot（含 1 条该拒答的），放在 system 里而不是 user 里 —— 才能进缓存
"""
from __future__ import annotations

import importlib
from dataclasses import replace

from .config import settings
from .domain import domain
from .llm import Llm, LlmResult
from .prompts import render, string
from .schemas import Intent, QueryPlan, RouterOutput

yaml = importlib.import_module("yaml")

# 提示词正文在 prompts/<locale>/router_role.md（通用规则），领域相关的词在 domain.yaml 的 prompt_slots。
# {DATA_RANGE} 是单花括号：不是领域空位，是 plan() 每次调用时才填的数据覆盖区间。
SYSTEM_ROLE = render("router_role")


def few_shot_examples() -> str:
    """把领域包的 router_examples.yaml 渲染成 few-shot 文本。编号按顺序自动生成。

    格式（标签按语言取 prompts/<locale>/strings.yaml）：
        [示例 N] (说明)
        用户提问：…
        解析结果：…
    """
    examples = yaml.safe_load(domain().router_examples_path.read_text(encoding="utf-8")) or []
    label, q, a = string("router_example_label"), string("router_example_question"), string("router_example_plan")
    blocks = []
    for i, ex in enumerate(examples, 1):
        head = f"[{label} {i}]" + (f" {ex['note']}" if ex.get("note") else "")
        blocks.append(f"{head}\n{q}{ex['question']}\n{a}{ex['plan']}\n")
    return "\n" + string("router_examples_title") + "\n" + "\n".join(blocks)


FEW_SHOT_EXAMPLES = few_shot_examples()


def data_range() -> str:
    """数据覆盖区间，不要在 prompt 里写死 —— 换数据就会忘记改。

    读领域包的 coverage.yaml：make catalog 从数据库里查出来写的（和语义层目录同一次生成）。
    不在这里现查数据库：Router 是第一步，不该因为数据库慢或连不上就整个问答起不来。
    """
    path = domain().coverage_path
    if not path.exists():
        raise FileNotFoundError(f"缺少 {path}。先跑 make catalog（需要数据库已 make seed）")
    cov = yaml.safe_load(path.read_text(encoding="utf-8"))
    return string("data_range", extra={"start": cov["start"], "end": cov["end"]})


def load_metric_dictionary() -> str:
    raw = domain().metric_dictionary_path.read_text(encoding="utf-8")
    yaml.safe_load(raw)  # 启动即校验，坏字典不要等到线上才炸
    return raw


def metric_dictionary_block() -> str:
    return string("metric_dictionary_title") + "\n" + load_metric_dictionary()


def derive_intent(out: RouterOutput) -> Intent:
    """意图由代码组合，不让模型选（12/7，Router 修法 (b)）。

        scope 是 out_of_scope      → out_of_scope（问候、闲聊、无关请求也在这里；12/11 去掉了 chitchat）
        要查数据 + 要解释          → mixed
        只要查数据                 → metric_query
        只要解释，或两个都不要     → knowledge_lookup

    两个都不要（"Tell me about Benmore"）按 12/7 Hui 的决定走 knowledge_lookup：查不到资料会说没找到，
    不会去跑 SQL，判错的代价最小；判成 out_of_scope 就直接拒答了。
    """
    if out.scope != "in_scope":
        return out.scope
    if out.needs_data:
        return "mixed" if out.needs_explanation else "metric_query"
    return "knowledge_lookup"


def to_plan(out: RouterOutput) -> QueryPlan:
    intent = derive_intent(out)
    return QueryPlan(
        intent=intent,
        metrics=out.metrics,
        dimensions=out.dimensions,
        filters=out.filters,
        time_range=out.time_range,
        compare_range=out.compare_range,
        needs_knowledge=intent in ("knowledge_lookup", "mixed"),
        reasoning=out.reasoning,
    )


def route(question: str, llm: Llm | None = None) -> LlmResult:
    """模型原样的输出：parsed 是 RouterOutput（带两段证据）。make eval-router 看它找判错卡在哪。"""
    llm = llm or Llm()
    system = Llm.cached_system(
        SYSTEM_ROLE.replace("{DATA_RANGE}", data_range()),
        FEW_SHOT_EXAMPLES,  # <-- 将 Few-shot 硬编码在 System 块中
        metric_dictionary_block(),  # 最长、最稳定的字典放最后
    )
    return llm.parse(
        model=settings().model_router,
        system=system,
        user=question,
        schema=RouterOutput,
    )


def plan(question: str, llm: Llm | None = None) -> LlmResult:
    """pipeline 用的：parsed 是 QueryPlan，意图已经由代码组合好。"""
    res = route(question, llm)
    return replace(res, parsed=to_plan(res.parsed))
