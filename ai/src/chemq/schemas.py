"""所有跨层数据结构。

刻意用 pydantic 定义，因为它们同时是 Claude structured outputs 的 JSON Schema 来源：
    client.messages.parse(..., output_format=QueryPlan)
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .prompts import string

Intent = Literal["metric_query", "knowledge_lookup", "mixed", "chitchat", "out_of_scope"]


class TimeRange(BaseModel):
    start: str = Field(description=string("schema_time_start"))
    end: str = Field(description=string("schema_time_end"))
    grain: Literal["day", "month", "quarter", "year"] = "month"


class QueryPlan(BaseModel):
    """W1 产出：把中文问题结构化。不含 SQL —— 意图和取数分两步，便于单独评测。

    12/7 起模型不直接填它：模型填 RouterOutput，router.to_plan() 组合出 intent 再转成它。
    下游（pipeline、coverage、text2sql）照旧只认 QueryPlan。
    """
    model_config = ConfigDict(json_schema_extra={"description": string("schema_query_plan")})

    intent: Intent
    metrics: list[str] = Field(default_factory=list, description=string("schema_metrics"))
    dimensions: list[str] = Field(default_factory=list, description=string("schema_dimensions"))
    filters: dict[str, str] = Field(default_factory=dict)
    time_range: TimeRange | None = None
    compare_range: TimeRange | None = Field(
        default=None,
        description=string("schema_compare_range"),
    )

    needs_knowledge: bool = Field(description=string("schema_needs_knowledge"))
    reasoning: str = Field(description=string("schema_reasoning"))


class RouterOutput(BaseModel):
    """Router 让模型填的结构（12/7 方向 A，Router 修法 (b)）。意图不让模型选，由 router.to_plan() 用代码组合。

    为什么：以前模型一次从 5 个意图里选一个，"数字 + 一句很短的追问"（N038 "…, and is that a market price?"）
    常被选成 metric_query —— 判断点不起眼，4 选 1 时被主问题盖过去。拆成两个独立的是/否：
    要不要查数据、要不要解释，各自单独判断，组合交给代码。
    每个是/否前面先抄一段问题原话做证据（字段顺序就是生成顺序：先找证据再下结论），判错时也能看出卡在哪。

    scope 没有 chitchat（12/11 Hui 选 A）：第一版有，chem 的"帮我写一封辞职信"、注入指令被判成 chitchat。
    下游对 chitchat 和 out_of_scope 一样处理（都拒答），多一个选项只多一种判错方式。Intent 里的 chitchat 保留。
    """
    model_config = ConfigDict(json_schema_extra={"description": string("schema_router_output")})

    scope: Literal["in_scope", "out_of_scope"] = Field(description=string("schema_scope"))
    data_evidence: str = Field(description=string("schema_data_evidence"))
    needs_data: bool = Field(description=string("schema_needs_data"))
    explanation_evidence: str = Field(description=string("schema_explanation_evidence"))
    needs_explanation: bool = Field(description=string("schema_needs_explanation"))
    metrics: list[str] = Field(default_factory=list, description=string("schema_metrics"))
    dimensions: list[str] = Field(default_factory=list, description=string("schema_dimensions"))
    filters: dict[str, str] = Field(default_factory=dict)
    time_range: TimeRange | None = None
    compare_range: TimeRange | None = Field(
        default=None,
        description=string("schema_compare_range"),
    )
    reasoning: str = Field(description=string("schema_reasoning"))


class SqlCandidate(BaseModel):
    """W2 产出。

    refuse_reason 是 text2sql 这一层的「拒答出口」。

    没有它的时候，模型判断出"用语义层答不了"，唯一能做的就是把拒绝写成一条
    SQL 字面量：SELECT '查询被拒绝：……' AS 提示。这条 SQL 能过护栏（只读、
    不碰表）、能执行、返回一行，于是被当成了答案，refused=False。Q010 真实发生过。
    schema 里表达不了的东西，模型只能塞进它能表达的地方。
    """
    model_config = ConfigDict(json_schema_extra={"description": string("schema_sql_candidate")})

    sql: str = Field(
        default="",
        description=string("schema_sql"),
    )
    refuse_reason: str | None = Field(
        default=None,
        description=string("schema_refuse_reason"),
    )
    metric_definitions_used: list[str] = Field(
        default_factory=list, description=string("schema_metric_definitions_used")
    )
    assumptions: list[str] = Field(default_factory=list, description=string("schema_assumptions"))


class GuardVerdict(BaseModel):
    ok: bool
    rewritten_sql: str | None = None
    violations: list[str] = Field(default_factory=list)


class Citation(BaseModel):
    doc_id: str
    title: str
    chunk_id: int
    snippet: str


class Answer(BaseModel):
    """最终返回给前端的统一结构，也是评测读的对象。

    intent / refused / cost_usd 这三个字段前端用不上，但 evals/run_eval.py 要读：
    没有它们，评测拿到的永远是 getattr 的默认值，分数恒为 0 —— 而且不报错。
    「被评测的对象要暴露评测需要的信息」，这是可测性的最低要求。
    """
    trace_id: str
    answer: str

    # --- 给评测用 ---
    intent: Intent | None = Field(
        default=None, description=string("schema_answer_intent")
    )
    refused: bool = Field(default=False, description=string("schema_answer_refused"))
    no_data: bool = Field(default=False, description=string("schema_answer_no_data"))
    cost_usd: float = Field(default=0.0, description=string("schema_answer_cost"))
    numbers_from_sql: bool = Field(
        default=True, description=string("schema_answer_numbers_from_sql")
    )
    sql: str | None = None
    rows: list[dict] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    needs_human_review: bool = False
