"""Automated Phase 1 EDD Evaluation Runner: Baseline Text2SQL vs Ontology Agent."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from dataagent_ontology.agent_core.baseline_text2sql import BaselineText2SQLAgent
from dataagent_ontology.agent_core.ontology_agent import OntologyAgent
from dataagent_ontology.config import PROJECT_ROOT, Settings
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import load_ontology

BENCHMARK_PATH = PROJECT_ROOT / "evals" / "phase1_benchmark.yaml"
RESULTS_DIR = PROJECT_ROOT / "evals" / "results"

_NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")


def _extract_numeric_candidates(text: str) -> list[float]:
    """Extract numeric values; percentages like 97.24% yield both 97.24 and 0.9724."""
    vals: list[float] = []
    for token in _NUM_RE.findall(text):
        if token.endswith("%"):
            num = float(token[:-1])
            vals.append(num)
            vals.append(num / 100.0)
        else:
            num = float(token)
            vals.append(num)
    return vals


def _grade_answer(
    answer: str,
    required_keywords: list[str],
    expected_value: float | None,
    tolerance: float,
    unit: str | None,
) -> tuple[bool, list[str]]:
    """Objective, deterministic grading (no LLM-as-judge variance)."""
    failures: list[str] = []
    upper_ans = answer.upper()

    for kw in required_keywords:
        if kw.upper() not in upper_ans:
            failures.append(f"missing:{kw}")

    if expected_value is not None:
        nums = _extract_numeric_candidates(answer)
        targets = [expected_value]
        if unit == "ratio":
            targets.append(expected_value * 100.0)
        matched = any(
            abs(n - t) <= (tolerance * 100.0 if t > 1.5 and unit == "ratio" else tolerance)
            for n in nums
            for t in targets
        )
        if not matched:
            expected_disp = f"{expected_value:.2%}" if unit == "ratio" else f"{expected_value}"
            failures.append(f"metric_mismatch(expected={expected_disp})")

    return len(failures) == 0, failures


def run_phase1_evaluation(settings: Settings, limit: int | None = None) -> dict[str, Any]:
    """Run all benchmark cases across Baseline Text2SQL and Ontology Agent."""
    ontology = load_ontology()
    pg_store = PostgresKnowledgeStore(settings, ontology)
    neo4j_store = Neo4jKnowledgeStore(settings)

    try:
        ontology_agent = OntologyAgent(settings, ontology, pg_store, neo4j_store)
        baseline_agent = BaselineText2SQLAgent(settings, pg_store)

        bench = yaml.safe_load(BENCHMARK_PATH.read_text(encoding="utf-8"))
        cases = bench["cases"][:limit] if limit else bench["cases"]
        rows: list[dict[str, Any]] = []

        for case in cases:
            expected_val: float | None = None
            tolerance = 0.005
            unit: str | None = None

            if "check_metric" in case:
                cm = case["check_metric"]
                mres = pg_store.query_metric(
                    metric_name=cm["metric_name"],
                    filters=cm.get("filters"),
                    date_from=cm.get("date_from"),
                    date_to=cm.get("date_to"),
                )
                expected_val = float(mres["rows"][0][cm["metric_name"]])
                tolerance = float(cm.get("tolerance", 0.005))
                unit = mres["unit"]

            req_kw = case.get("required_keywords", [])
            q = case["question"]

            base_resp = baseline_agent.ask(q, session_id=f"eval-{case['id']}-base")
            onto_resp = ontology_agent.ask(q, session_id=f"eval-{case['id']}-onto")

            base_ok, base_fail = _grade_answer(base_resp.answer, req_kw, expected_val, tolerance, unit)
            onto_ok, onto_fail = _grade_answer(onto_resp.answer, req_kw, expected_val, tolerance, unit)

            rows.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "question": q,
                    "expected_metric": expected_val,
                    "unit": unit,
                    "baseline": {
                        "passed": base_ok,
                        "failures": base_fail,
                        "latency_ms": base_resp.latency_ms,
                        "tool_calls": len(base_resp.tool_calls),
                        "answer": base_resp.answer,
                    },
                    "ontology": {
                        "passed": onto_ok,
                        "failures": onto_fail,
                        "latency_ms": onto_resp.latency_ms,
                        "tool_calls": len(onto_resp.tool_calls),
                        "answer": onto_resp.answer,
                    },
                }
            )
    finally:
        neo4j_store.close()

    total = len(rows)
    base_passed = sum(1 for r in rows if r["baseline"]["passed"])
    onto_passed = sum(1 for r in rows if r["ontology"]["passed"])

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "model": settings.llm_model,
        "total_cases": total,
        "baseline_passed": base_passed,
        "baseline_accuracy": round(base_passed / total, 4) if total else 0.0,
        "ontology_passed": onto_passed,
        "ontology_accuracy": round(onto_passed / total, 4) if total else 0.0,
        "accuracy_lift": round((onto_passed - base_passed) / total, 4) if total else 0.0,
        "cases": rows,
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = RESULTS_DIR / "phase1_results.json"
    md_path = RESULTS_DIR / "phase1_report.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(_render_markdown_report(summary), encoding="utf-8")
    summary["report_path"] = str(md_path)
    return summary


def _render_markdown_report(summary: dict[str, Any]) -> str:
    lines = [
        "# Phase 1 (v0.1) 评测对比报告：Baseline Text2SQL vs DataAgent-Ontology",
        "",
        f"- **评测时间**：{summary['generated_at']}",
        f"- **推理模型**：`{summary['model']}`",
        f"- **测试题数**：{summary['total_cases']} 题（智能手机制造：指标口径坑 + 编码消歧 + 报警根因 + 3级BOM + 批次双向追溯）",
        f"- **Baseline (裸表 Text2SQL) 准确率**：**{summary['baseline_passed']}/{summary['total_cases']} ({summary['baseline_accuracy']:.1%})**",
        f"- **DataAgent-Ontology 准确率**：**{summary['ontology_passed']}/{summary['total_cases']} ({summary['ontology_accuracy']:.1%})**",
        f"- **准确率净提升**：**+{summary['accuracy_lift']:.1%}**",
        "",
        "## 逐题对比明细",
        "",
        "| 题号 | 考察维度 | Baseline (Text2SQL) | Ontology Agent | Baseline 失败原因 | Ontology 失败原因 |",
        "| :--- | :--- | :---: | :---: | :--- | :--- |",
    ]
    for c in summary["cases"]:
        b_mark = "PASS" if c["baseline"]["passed"] else "FAIL"
        o_mark = "PASS" if c["ontology"]["passed"] else "FAIL"
        b_err = ", ".join(c["baseline"]["failures"]) or "-"
        o_err = ", ".join(c["ontology"]["failures"]) or "-"
        lines.append(f"| {c['id']} | {c['category']} | {b_mark} | {o_mark} | `{b_err}` | `{o_err}` |")
    lines.append("")
    return "\n".join(lines)
