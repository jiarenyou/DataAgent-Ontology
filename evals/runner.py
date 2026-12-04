"""Automated EDD Evaluation Runner for Phase 1 (2-way) & Phase 2 (3-way Hybrid GraphRAG)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from dataagent_ontology.agent_core.baseline_text2sql import BaselineText2SQLAgent
from dataagent_ontology.agent_core.baseline_vector_rag import BaselineVectorRAGAgent
from dataagent_ontology.agent_core.ontology_agent import OntologyAgent
from dataagent_ontology.config import PROJECT_ROOT, Settings
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import load_ontology

PHASE1_BENCHMARK_PATH = PROJECT_ROOT / "evals" / "phase1_benchmark.yaml"
PHASE2_BENCHMARK_PATH = PROJECT_ROOT / "evals" / "phase2_benchmark.yaml"
V2_BENCHMARK_PATH = PROJECT_ROOT / "evals" / "v2_benchmark.yaml"
RESULTS_DIR = PROJECT_ROOT / "evals" / "results"

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?%?")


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
    tool_calls: list[dict[str, Any]] | None = None,
    required_tools: list[str] | None = None,
    forbidden_tools: list[str] | None = None,
) -> tuple[bool, list[str]]:
    """Objective, deterministic grading covering keywords, metric tolerance, and v2.0 tool trajectory."""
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

    if tool_calls is not None:
        called_names = {str(tc.get("tool", "")) for tc in tool_calls}
        for req_t in required_tools or []:
            if req_t not in called_names:
                failures.append(f"missing_tool:{req_t}")
        for forb_t in forbidden_tools or []:
            if forb_t in called_names:
                failures.append(f"forbidden_tool_called:{forb_t}")

    return len(failures) == 0, failures


def run_evaluation(settings: Settings, phase: int = 2, limit: int | None = None) -> dict[str, Any]:
    """Run Phase 1 (Text2SQL vs Ontology) or Phase 2 (VectorRAG vs Text2SQL vs Ontology+GraphRAG)."""
    ontology = load_ontology()
    pg_store = PostgresKnowledgeStore(settings, ontology)
    neo4j_store = Neo4jKnowledgeStore(settings)
    rag_store = HybridGraphRAGStore(settings, pg_store) if phase >= 2 else None

    try:
        ontology_agent = OntologyAgent(settings, ontology, pg_store, neo4j_store, rag_store)
        baseline_sql_agent = BaselineText2SQLAgent(settings, pg_store)
        baseline_rag_agent = (
            BaselineVectorRAGAgent(settings, pg_store, rag_store) if rag_store is not None else None
        )

        bench_path = (
            V2_BENCHMARK_PATH
            if phase >= 3
            else (PHASE2_BENCHMARK_PATH if phase == 2 else PHASE1_BENCHMARK_PATH)
        )
        bench = yaml.safe_load(bench_path.read_text(encoding="utf-8"))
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

            sql_resp = baseline_sql_agent.ask(q, session_id=f"p{phase}-{case['id']}-sql")
            sql_ok, sql_fail = _grade_answer(sql_resp.answer, req_kw, expected_val, tolerance, unit)

            onto_resp = ontology_agent.ask(q, session_id=f"p{phase}-{case['id']}-onto")
            onto_ok, onto_fail = _grade_answer(
                onto_resp.answer,
                req_kw,
                expected_val,
                tolerance,
                unit,
                tool_calls=onto_resp.tool_calls if phase >= 3 else None,
                required_tools=case.get("required_tools"),
                forbidden_tools=case.get("forbidden_tools"),
            )

            row: dict[str, Any] = {
                "id": case["id"],
                "category": case["category"],
                "question": q,
                "expected_metric": expected_val,
                "unit": unit,
                "baseline_text2sql": {
                    "passed": sql_ok,
                    "failures": sql_fail,
                    "latency_ms": sql_resp.latency_ms,
                    "tool_calls": len(sql_resp.tool_calls),
                    "answer": sql_resp.answer,
                },
                "ontology": {
                    "passed": onto_ok,
                    "failures": onto_fail,
                    "latency_ms": onto_resp.latency_ms,
                    "tool_calls": len(onto_resp.tool_calls),
                    "answer": onto_resp.answer,
                },
            }

            if baseline_rag_agent is not None:
                rag_resp = baseline_rag_agent.ask(q, session_id=f"p{phase}-{case['id']}-vrag")
                rag_ok, rag_fail = _grade_answer(rag_resp.answer, req_kw, expected_val, tolerance, unit)
                row["baseline_vector_rag"] = {
                    "passed": rag_ok,
                    "failures": rag_fail,
                    "latency_ms": rag_resp.latency_ms,
                    "tool_calls": len(rag_resp.tool_calls),
                    "answer": rag_resp.answer,
                }

            rows.append(row)
    finally:
        neo4j_store.close()
        if rag_store is not None:
            rag_store.close()

    total = len(rows)
    sql_passed = sum(1 for r in rows if r["baseline_text2sql"]["passed"])
    onto_passed = sum(1 for r in rows if r["ontology"]["passed"])
    rag_passed = (
        sum(1 for r in rows if r["baseline_vector_rag"]["passed"]) if phase >= 2 else None
    )

    summary: dict[str, Any] = {
        "phase": phase,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "model": settings.llm_model,
        "embedding_model": settings.embedding_model if phase >= 2 else None,
        "total_cases": total,
        "baseline_text2sql_passed": sql_passed,
        "baseline_text2sql_accuracy": round(sql_passed / total, 4) if total else 0.0,
        "baseline_vector_rag_passed": rag_passed,
        "baseline_vector_rag_accuracy": round(rag_passed / total, 4) if (rag_passed is not None and total) else None,
        "ontology_passed": onto_passed,
        "ontology_accuracy": round(onto_passed / total, 4) if total else 0.0,
        "accuracy_lift_vs_text2sql": round((onto_passed - sql_passed) / total, 4) if total else 0.0,
        "accuracy_lift_vs_vector_rag": (
            round((onto_passed - rag_passed) / total, 4) if (rag_passed is not None and total) else None
        ),
        "cases": rows,
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = RESULTS_DIR / f"phase{phase}_results.json"
    md_path = RESULTS_DIR / f"phase{phase}_report.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(_render_markdown_report(summary), encoding="utf-8")
    summary["report_path"] = str(md_path)
    return summary


def run_phase1_evaluation(settings: Settings, limit: int | None = None) -> dict[str, Any]:
    return run_evaluation(settings, phase=1, limit=limit)


def _render_markdown_report(summary: dict[str, Any]) -> str:
    phase = summary["phase"]
    lines = [
        f"# Phase {phase} 评测对比报告：DataAgent-Ontology vs Baselines",
        "",
        f"- **评测时间**：{summary['generated_at']}",
        f"- **推理模型**：`{summary['model']}`"
        + (f" | **向量模型**：`{summary['embedding_model']}`" if summary.get("embedding_model") else ""),
        f"- **测试题数**：{summary['total_cases']} 题",
        f"- **Baseline Text2SQL 准确率**：**{summary['baseline_text2sql_passed']}/{summary['total_cases']} ({summary['baseline_text2sql_accuracy']:.1%})**",
    ]
    if summary.get("baseline_vector_rag_passed") is not None:
        lines.append(
            f"- **Baseline Pure Vector RAG 准确率**：**{summary['baseline_vector_rag_passed']}/{summary['total_cases']} ({summary['baseline_vector_rag_accuracy']:.1%})**"
        )
    lines.append(
        f"- **DataAgent-Ontology (+ Hybrid GraphRAG) 准确率**：**{summary['ontology_passed']}/{summary['total_cases']} ({summary['ontology_accuracy']:.1%})**"
    )
    lines.append(
        f"- **相对 Text2SQL 净提升**：**+{summary['accuracy_lift_vs_text2sql']:.1%}**"
    )
    if summary.get("accuracy_lift_vs_vector_rag") is not None:
        lines.append(
            f"- **相对 Pure Vector RAG 净提升**：**+{summary['accuracy_lift_vs_vector_rag']:.1%}**"
        )
    lines.extend(["", "## 逐题对比明细", ""])

    if phase >= 2:
        lines.append("| 题号 | 考察维度 | Pure Vector RAG | Baseline Text2SQL | Ontology + GraphRAG | Ontology 未通过原因 |")
        lines.append("| :--- | :--- | :---: | :---: | :---: | :--- |")
        for c in summary["cases"]:
            v_mark = "PASS" if c["baseline_vector_rag"]["passed"] else "FAIL"
            s_mark = "PASS" if c["baseline_text2sql"]["passed"] else "FAIL"
            o_mark = "PASS" if c["ontology"]["passed"] else "FAIL"
            o_err = ", ".join(c["ontology"]["failures"]) or "-"
            lines.append(f"| {c['id']} | {c['category']} | {v_mark} | {s_mark} | {o_mark} | `{o_err}` |")
    else:
        lines.append("| 题号 | 考察维度 | Baseline Text2SQL | Ontology Agent | Baseline 失败原因 | Ontology 失败原因 |")
        lines.append("| :--- | :--- | :---: | :---: | :--- | :--- |")
        for c in summary["cases"]:
            s_mark = "PASS" if c["baseline_text2sql"]["passed"] else "FAIL"
            o_mark = "PASS" if c["ontology"]["passed"] else "FAIL"
            s_err = ", ".join(c["baseline_text2sql"]["failures"]) or "-"
            o_err = ", ".join(c["ontology"]["failures"]) or "-"
            lines.append(f"| {c['id']} | {c['category']} | {s_mark} | {o_mark} | `{s_err}` | `{o_err}` |")

    lines.append("")
    return "\n".join(lines)
