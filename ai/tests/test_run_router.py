"""Router 单独评测的题目校验和汇总（evals/run_router.py）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from run_router import load_router_cases, summarize  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _yaml(text: str) -> bytes:
    return text.encode("utf-8")


def test_loads_id_question_intent_and_ignores_other_fields():
    cases = load_router_cases(_yaml(
        "- {id: A1, intent: mixed, question: q1, sql: SELECT 1, week: 3}\n"
        "- {id: A2, intent: metric_query, question: q2}\n"))
    assert cases == [{"id": "A1", "question": "q1", "intent": "mixed"},
                     {"id": "A2", "question": "q2", "intent": "metric_query"}]


def test_router_intent_overrides_final_intent():
    """N029：时间早于数据覆盖区间，Router 判 metric_query 是对的，out_of_scope 是 check_time 改的。"""
    cases = load_router_cases(_yaml(
        "- {id: N029, intent: out_of_scope, router_intent: metric_query, question: q}\n"))
    assert cases[0]["intent"] == "metric_query"


def test_skips_holdout_cases():
    """holdout 只测一次：误把它当开发题反复跑，就失去了"没见过"这个前提。chem 的 cases.yaml 里混着 holdout 题。"""
    cases = load_router_cases(_yaml(
        "- {set: holdout, id: H1, intent: mixed, question: q}\n"
        "- {set: golden, id: G1, intent: mixed, question: g}\n"))
    assert [c["id"] for c in cases] == ["G1"]
    with pytest.raises(ValueError, match="没有题"):
        load_router_cases(_yaml("- {set: holdout, id: H1, intent: mixed, question: q}\n"))


@pytest.mark.parametrize("text, problem", [
    ("- {id: A1, intent: mixed, question: ''}\n", "question 是空的"),
    ("- {id: A1, intent: mixd, question: q}\n", "intent='mixd'"),
    ("- {intent: mixed, question: q}\n", "缺 id"),
    ("- {id: A1, intent: mixed, question: q}\n- {id: A1, intent: mixed, question: r}\n", "A1 重复"),
    ("{id: A1}\n", "应该是一个列表"),
    ("", "没有题"),
])
def test_rejects_bad_files_as_a_whole(text, problem):
    with pytest.raises(ValueError, match=problem):
        load_router_cases(_yaml(text))


def test_summary_separates_stable_flaky_and_wrong():
    s = summarize([
        {"id": "A", "expected": "mixed", "got": ["mixed", "mixed", "mixed"]},
        {"id": "B", "expected": "mixed", "got": ["mixed", "metric_query", "metric_query"]},
        {"id": "C", "expected": "mixed", "got": ["metric_query", "error:APIError", "metric_query"]},
    ], repeat=3)
    assert s["n_cases"] == 3 and s["always_right"] == 1
    assert s["flaky"] == ["B"] and s["always_wrong"] == ["C"]
    assert s["call_acc"] == round(4 / 9, 4)


@pytest.mark.parametrize("domain_id", ["chem", "nz_power"])
def test_golden_cases_file_loads_for_router_only_runs(domain_id):
    """golden 的 cases.yaml 也能直接拿来只测意图。"""
    path = ROOT / "domains" / domain_id / "eval" / "cases.yaml"
    assert load_router_cases(path.read_bytes())
