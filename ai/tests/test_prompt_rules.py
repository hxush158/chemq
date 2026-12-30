"""提示词里的规则和示例：该有的要有，评测题原话不能出现（W2 的泄题教训）。"""
import json

import pytest

from chemq import router
from chemq.config import settings
from chemq.domain import domain
from chemq.text2sql import system_role

GOLDEN = domain().golden_path


def _golden_questions() -> list[str]:
    return [json.loads(x)["question"] for x in GOLDEN.read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.mark.parametrize("q", _golden_questions())
def test_router_examples_do_not_contain_golden_questions(q):
    assert q not in router.FEW_SHOT_EXAMPLES


def test_dev_questions_never_appear_in_prompts():
    """12/22：开发题（set: dev）也不能写进提示词和示例，否则复现出来的只是背题。"""
    dev = domain().dev_path
    if not dev.exists():
        pytest.skip("这个领域没有开发题")
    prompts = [router.SYSTEM_ROLE, router.FEW_SHOT_EXAMPLES, system_role(settings().sql_dialect)]
    for line in dev.read_text(encoding="utf-8").splitlines():
        if line.strip():
            case = json.loads(line)
            assert not any(case["question"] in p for p in prompts), case["id"]


def test_router_treats_described_metric_plus_why_as_mixed():
    """W3 Q020：数字已经写在问题里（"只有一半"），router 判成了 knowledge_lookup。"""
    assert "描述了某个指标的情况" in router.SYSTEM_ROLE
    assert "[示例 11]" in router.FEW_SHOT_EXAMPLES


def test_text2sql_leaves_the_why_to_knowledge_base():
    """W3 Q009 / Q020：SQL 为了解释原因加了按装置分组 / 逐日明细，行数对不上。"""
    r = system_role("postgres")
    assert "原因由知识库回答" in r and "不要为了解释原因额外加明细行" in r


def test_rule16_keeps_the_named_comparison_period():
    """rule 16 第一版写了"不要加对比维度"，Q009 就只返回了 3 月、把 2 月丢了 —— 规则矫枉过正。"""
    r = system_role("postgres")
    assert "点名的对比期" in r and "两期都要返回" in r
    assert "或对比维度" not in r


def test_energy_cost_and_sales_volume_are_supported_metrics():
    """W4 新题验证：「能源成本」带"成本"两个字被一律拒答、「销量」不在字典里被 text2sql 拒答。"""
    import yaml

    from chemq.router import load_metric_dictionary

    d = yaml.safe_load(load_metric_dictionary())
    names = {m["name"] for m in d["metrics"]}
    assert {"能源成本", "销量"} <= names
    assert any("能源成本是支持的指标" in r for r in d["rules"])
    assert "不要因为名字里带\"成本\"两个字" in router.SYSTEM_ROLE


def test_holdout_questions_never_appear_in_any_prompt():
    """新题验证集的题目不能出现在任何提示词、示例、工具说明里，否则验证就失效了。"""
    from chemq import agents, tools
    from chemq.text2sql import system_role

    holdout = GOLDEN.parent / "holdout.jsonl"
    if not holdout.exists():
        pytest.skip("先 make golden 生成 holdout.jsonl")
    prompts = [router.SYSTEM_ROLE, router.FEW_SHOT_EXAMPLES, system_role("postgres"),
               agents.SYSTEM_PROMPT, tools.DESC_RUN_SQL]
    for line in holdout.read_text(encoding="utf-8").splitlines():
        if line.strip():
            q = json.loads(line)["question"]
            assert not any(q in p for p in prompts), q


@pytest.mark.parametrize("domain_id", ["chem", "nz_power"])
def test_router_examples_cover_every_intent_and_never_copy_golden(domain_id):
    """11/15 NZ 基线：NZ 的示例里一道 mixed / knowledge_lookup 都没有，数值加解释题全被判成纯数值。
    每个领域的示例都要覆盖四种意图；上面那条泄题检查只看默认领域，这里每个领域都查。

    12/7 起示例写的是 RouterOutput（不写 intent）：每条都要能按 RouterOutput 解析，意图用 to_plan 组合出来再数；
    证据必须是问题原话，证据和是/否一致 —— 示例自己不守规矩，模型也学不会。"""
    import yaml

    from chemq.domain import load_domain
    from chemq.router import derive_intent
    from chemq.schemas import RouterOutput
    d = load_domain(domain_id)
    text = d.router_examples_path.read_text(encoding="utf-8")
    intents = set()
    for n, ex in enumerate(yaml.safe_load(text), 1):
        out = RouterOutput.model_validate_json(ex["plan"])
        for evidence, value in ((out.data_evidence, out.needs_data),
                                (out.explanation_evidence, out.needs_explanation)):
            assert evidence in ex["question"], (n, evidence)
            assert bool(evidence.strip()) == value, (n, evidence, value)
        intents.add(derive_intent(out))
    assert {"metric_query", "knowledge_lookup", "mixed", "out_of_scope"} <= intents, intents
    golden = [json.loads(x)["question"] for x in d.golden_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    for q in golden:
        assert q not in text, q
    # 12/7：Router 开发题（make eval-router 用）同样不能出现在示例里，否则测的是背题。空题跳过（Hui 还没写完时）。
    dev = d.golden_path.parent / "router_dev.yaml"
    if dev.exists():
        import yaml
        for item in yaml.safe_load(dev.read_text(encoding="utf-8")) or []:
            q = str(item.get("question") or "").strip()
            if q:
                assert q not in text, item.get("id")


def test_external_holdout_never_appears_in_prompts():
    """NZ 的 holdout 在仓库外，上面那条只查仓库里的文件，查不到它。make check-holdout 用环境变量把路径传进来。
    失败时只报行号、不打印题目原文：输出可以放心贴给别人看。"""
    import os
    from pathlib import Path

    from chemq import agents, kb_answer, tools

    path = os.environ.get("CHEMQ_HOLDOUT_FILE")
    if not path:
        pytest.skip("没有指定 CHEMQ_HOLDOUT_FILE（用 make check-holdout）")
    from chemq.domain import domain as current_domain
    demo_examples = "\n".join((current_domain().config.get("demo") or {}).get("examples") or [])
    prompts = [router.SYSTEM_ROLE, router.FEW_SHOT_EXAMPLES, system_role(settings().sql_dialect),
               agents.SYSTEM_PROMPT, tools.DESC_RUN_SQL, kb_answer.SYSTEM_PROMPT,
               demo_examples]                     # 演示界面的示例问题也是公开展示的
    leaked = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            question = json.loads(line)["question"]
            if any(question in p for p in prompts):
                leaked.append(line_no)
    assert not leaked, f"holdout 第 {leaked} 行的题目出现在提示词里"


def test_demo_examples_are_not_golden_questions():
    """演示界面的示例问题公开展示，不能是 golden 原题（golden 用来调规则，示例答对说明不了什么）。"""
    from chemq.domain import load_domain
    d = load_domain("nz_power")
    examples = (d.config.get("demo") or {}).get("examples") or []
    assert examples
    golden = {json.loads(x)["question"] for x in d.golden_path.read_text(encoding="utf-8").splitlines() if x.strip()}
    assert not set(examples) & golden


@pytest.mark.parametrize("locale, phrase", [
    ("en", "The language of a question never makes it out_of_scope"),
    ("zh", "问题用什么语言，永远不是判 out_of_scope 的理由"),
])
def test_router_never_refuses_a_question_for_its_language(locale, phrase):
    """12/30 RD15、RD20、RD22：英文模板写着 "the user's English question"，模型把中文题判成 out_of_scope，
    理由是 "The system accepts English questions only"。回答语言由领域包决定，提问语言不限。"""
    from chemq.prompts import PROMPTS_DIR
    text = (PROMPTS_DIR / locale / "router_role.md").read_text(encoding="utf-8")
    assert phrase in text
    assert "English question" not in text and "中文问题" not in text


@pytest.mark.parametrize("locale, phrase", [
    ("en", "Asking which status or kind a value is"),
    ("zh", "问一个值属于哪种状态或类别"),
])
def test_status_questions_count_as_explanation(locale, phrase):
    """12/30 RD17 "Final or interim?"（holdout2 H213 同类）：数据能显示状态，模型就判成纯取数。
    Hui 定 A：问状态也算要解释 —— 用户要知道"interim 以后可能被修正"，不只是一个标签。"""
    from chemq.prompts import PROMPTS_DIR
    assert phrase in (PROMPTS_DIR / locale / "router_role.md").read_text(encoding="utf-8")
