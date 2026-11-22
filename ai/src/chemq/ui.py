"""演示界面（阶段二 W4）。只负责显示：问题经 HTTP 发给同一容器里的 FastAPI（/ask），不直接调 pipeline。

为什么隔一层 HTTP：界面和 AI 服务是两个可替换的组件；公网演示的每日上限只在 API 一处实现，
界面换成别的（或者有人绕过界面直接调 API）都不影响。生产环境会把两者拆成两个容器（docs/10 W4 部署形态）。

运行：streamlit run ai/src/chemq/ui.py（容器里由 scripts/start.sh 启动）。
示例问题和标题来自领域包 domain.yaml 的 demo 段，界面里不写任何领域内容。
"""
from __future__ import annotations

import os

import httpx
import streamlit as st

from chemq.config import settings
from chemq.coverage import load_coverage
from chemq.domain import domain

API_URL = os.environ.get("CHEMQ_API_URL", "http://127.0.0.1:8000")
ENGINES = {"duckdb": "DuckDB", "snowflake": "Snowflake", "postgres": "PostgreSQL"}
TIMEOUT_S = 90          # 数值加解释的题要调两次模型，p95 约 15 秒，留足余量

d = domain()
demo = d.config.get("demo") or {}
title = demo.get("title", d.display_name)

st.set_page_config(page_title=title, layout="wide")
st.title(title)
start, end = load_coverage()
st.caption(
    f"Engine: {ENGINES.get(settings().sql_dialect, settings().sql_dialect)} · "
    f"Data coverage: {start} to {end}. Numbers come from SQL over a semantic layer, never from the model. "
    "Data: www.emi.ea.govt.nz provided by the Electricity Authority (New Zealand), licensed under CC BY 4.0."
)

st.session_state.setdefault("question", "")


def _use(example: str) -> None:
    st.session_state.question = example


examples = demo.get("examples") or []
if examples:
    st.write("Try an example:")
    for i, example in enumerate(examples):
        st.button(example, key=f"example-{i}", on_click=_use, args=(example,))

with st.form("ask"):
    st.text_area("Your question", key="question", height=80)
    submitted = st.form_submit_button("Ask")


def _for_display(rows: list[dict]) -> list[dict]:
    """只改显示：小数保留 2 位（字典约定价格 2 位小数）。API 返回的数据和评测用的数据不变。"""
    return [{k: round(v, 2) if isinstance(v, float) else v for k, v in row.items()} for row in rows]


def _show(a: dict) -> None:
    if a.get("refused"):
        st.warning(a.get("answer") or "This question cannot be answered from the data.")
    elif a.get("no_data"):
        st.info(a.get("answer"))
    else:
        if a.get("answer"):
            st.markdown(a["answer"])
        if a.get("rows"):
            st.dataframe(_for_display(a["rows"]), hide_index=True)

    for note in a.get("notes") or []:
        st.caption(f"Note: {note}")
    for caveat in a.get("caveats") or []:
        st.warning(caveat)

    citations = a.get("citations") or []
    if citations:
        with st.expander(f"Sources ({len(citations)})"):
            for c in citations:
                st.markdown(f"**{c['title']}** `{c['doc_id']}#{c['chunk_id']}`")
                st.caption(c["snippet"])
    if a.get("sql"):
        with st.expander("SQL"):
            st.code(a["sql"], language="sql")

    facts = [f"intent: {a.get('intent')}", f"cost: US${a.get('cost_usd', 0):.4f}"]
    if a.get("rows") and a.get("numbers_from_sql"):
        facts.append("numbers from SQL")
    st.caption(" · ".join(facts))


if submitted and st.session_state.question.strip():
    with st.spinner("Thinking…"):
        try:
            r = httpx.post(
                f"{API_URL}/ask",
                json={"question": st.session_state.question.strip()},
                headers={"X-Chemq-User": "demo"},      # 演示没有网关，用固定的演示用户
                timeout=TIMEOUT_S,
            )
        except httpx.HTTPError:
            st.error("The answering service is not reachable. Please try again in a minute.")
        else:
            if r.status_code == 429:
                st.warning(r.json().get("detail", "Daily limit reached."))
            elif r.status_code != 200:
                st.error(f"The answering service returned an error ({r.status_code}).")
            else:
                _show(r.json())
