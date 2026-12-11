#!/usr/bin/env python3
"""Router 单独评测：只调 Router（Haiku），看意图判得对不对、稳不稳。

为什么要单独一个脚本（12/7，方向 A）：
    run_eval 每题都走完整流程（Router + text2sql + 查库 + 知识库），Router 判错只是其中一种失败。
    这次只改 Router，所以需要一个便宜、可重复跑的量具：同一道题跑 N 次，
    能看出 N038 那种"3 次错 2 次"的不稳定，而不只是一次的对错。

题目文件（YAML 列表），每项至少有 id、question、intent，其他字段忽略：
    router_intent（可选）：Router 这一步该判成什么，和最终意图不同时才写。例如 N029 问 2026-03-15，
        Router 判 metric_query 是对的，out_of_scope 是后面的代码（check_time）按数据覆盖区间改的。
    - domains/<领域>/eval/router_dev.yaml   Hui 写的开发题（改代码前写好，先跑基线）
    - domains/<领域>/eval/cases.yaml        golden 也能直接跑，只看意图
holdout 不能用这个脚本跑：holdout 只测一次。文件里 set: holdout 的题一律跳过（chem 的 cases.yaml 里就混着）。

用法:
    make eval-router DOMAIN=nz_power FILE=domains/nz_power/eval/router_dev.yaml REPEAT=3 REPORT=runs/router-dev-base.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import get_args

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai" / "src"))

import yaml  # noqa: E402

from chemq.schemas import Intent  # noqa: E402

INTENTS = set(get_args(Intent))


def load_router_cases(content: bytes, *, where: str = "题目文件") -> list[dict]:
    """校验并返回 [{id, question, intent}]。出错就抛 ValueError，不跑半套题。

    set: holdout 的题直接跳过，连格式都不看：holdout 只测一次，开发评测碰都不碰它。
    """
    data = yaml.safe_load(content) or []
    if not isinstance(data, list):
        raise ValueError(f"{where} 应该是一个列表")
    cases, seen, problems = [], set(), []
    for n, item in enumerate(data, 1):
        if not isinstance(item, dict):
            problems.append(f"第 {n} 项不是字典")
            continue
        if item.get("set") == "holdout":
            continue
        cid = str(item.get("id") or "").strip()
        label = cid or f"第 {n} 项"
        question = str(item.get("question") or "").strip()
        intent = item.get("router_intent") or item.get("intent")
        if not cid:
            problems.append(f"第 {n} 项缺 id")
        elif cid in seen:
            problems.append(f"{cid} 重复")
        if not question:
            problems.append(f"{label} 的 question 是空的")
        if intent not in INTENTS:
            problems.append(f"{label} 的 intent={intent!r} 不在 {sorted(INTENTS)} 里")
        seen.add(cid)
        cases.append({"id": cid, "question": question, "intent": intent})
    if problems:
        raise ValueError(f"{where} 有 {len(problems)} 处问题：" + "；".join(problems))
    if not cases:
        raise ValueError(f"{where} 没有题（holdout 题不算）")
    return cases


def summarize(results: list[dict], repeat: int) -> dict:
    """results: [{id, expected, got: [intent, ...]}]。got 里出错的调用记成 "error:<类名>"。"""
    calls = sum(len(r["got"]) for r in results)
    correct = sum(g == r["expected"] for r in results for g in r["got"])
    always = [r["id"] for r in results if all(g == r["expected"] for g in r["got"])]
    never = [r["id"] for r in results if not any(g == r["expected"] for g in r["got"])]
    flaky = [r["id"] for r in results if r["id"] not in always and r["id"] not in never]
    return {
        "repeat": repeat,
        "n_cases": len(results),
        "call_acc": round(correct / calls, 4) if calls else 0.0,
        "always_right": len(always),
        "flaky": flaky,
        "always_wrong": never,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, required=True)
    ap.add_argument("--repeat", type=int, default=1, help="每题跑几次，看稳不稳（默认 1）")
    ap.add_argument("--only", help="只跑指定的题，逗号分隔")
    ap.add_argument("--json", type=Path, help="报告写到哪里")
    ap.add_argument("--label", help="这次运行的名字，写进报告")
    ap.add_argument("--dry", action="store_true", help="不调模型，只校验题目文件")
    args = ap.parse_args()
    if args.repeat < 1:
        print("--repeat 至少是 1", file=sys.stderr)
        return 2

    try:
        content = args.file.resolve().read_bytes()
        cases = load_router_cases(content, where=str(args.file))
    except (OSError, ValueError) as exc:
        print(f"题目文件校验失败：{exc}", file=sys.stderr)
        return 2
    if args.only:
        want = {x.strip().upper() for x in args.only.split(",")}
        cases = [c for c in cases if c["id"].upper() in want]
        if not cases:
            print(f"--only {args.only} 一道题都没选中", file=sys.stderr)
            return 2
    if args.dry:
        print(f"✓ {len(cases)} 题格式正确：{dict(Counter(c['intent'] for c in cases))}")
        return 0

    # 这几个 import 会读领域包和 .env，--dry 不需要它们
    from chemq.config import settings
    from chemq.domain import domain
    from chemq.prompts import string
    from chemq.router import route, to_plan

    as_of = domain().as_of
    results, cost = [], 0.0
    for case in cases:
        got, outputs = [], []
        for _ in range(args.repeat):
            message = string("router_user_message", extra={"as_of": as_of, "question": case["question"]})
            try:
                res = route(message)          # 模型原样输出（带两段证据），意图用 to_plan 组合，和 pipeline 一样
                got.append(to_plan(res.parsed).intent)
                outputs.append(res.parsed.model_dump(include={
                    "scope", "data_evidence", "needs_data", "explanation_evidence", "needs_explanation",
                    "reasoning"}))
                cost += res.usage.cost_usd
            except Exception as exc:  # noqa: BLE001 —— 一次调用出错不该让整轮作废，记下来
                got.append(f"error:{type(exc).__name__}")
                outputs.append({"error": str(exc)[:200]})
        ok = sum(g == case["intent"] for g in got)
        mark = "✓" if ok == len(got) else ("✗" if ok == 0 else "~")
        print(f"{mark} {case['id']:<8} 期望 {case['intent']:<17} 实际 {', '.join(got)}")
        results.append({"id": case["id"], "expected": case["intent"], "got": got, "router_output": outputs})

    summary = summarize(results, args.repeat)
    print(f"\n调用准确率 {summary['call_acc']:.2f}（{len(cases)} 题 × {args.repeat} 次）"
          f"  每次都对 {summary['always_right']}/{len(cases)}"
          f"  不稳定 {summary['flaky'] or '无'}  每次都错 {summary['always_wrong'] or '无'}"
          f"  花费 ${cost:.4f}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({
            "label": args.label,
            "file": str(args.file),
            "file_sha256": hashlib.sha256(content).hexdigest()[:12],
            "model": settings().model_router,
            "as_of": as_of,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "cost_usd": round(cost, 4),
            **summary,
            "results": results,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"报告：{args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
