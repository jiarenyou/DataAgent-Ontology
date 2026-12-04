"""Offline unit tests for v2.0 Milestone 3:
- Stateful SPC engine (CPK + Nelson Rules 1/2/3 catching pre-redline reflow drift)
- 3-Way Hybrid GraphRAG lexical extraction + multi-channel reranker & grounded citation tags
- Independent Fact Verifier catching fabricated SOPs, ungrounded entities & anti-false-kill violations
- EDD v2.0 35-case benchmark schema + trajectory & forbidden-tool grader
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dataagent_ontology.agent_core.verifier import verify_grounded_response
from dataagent_ontology.knowledge_store.hybrid_rag import (
    extract_lexical_tokens,
    rerank_fused_chunks,
)
from dataagent_ontology.streaming.iot_producer import generate_telemetry_events
from dataagent_ontology.streaming.spc_engine import evaluate_spc_window
from evals.runner import V2_BENCHMARK_PATH, _grade_answer


class TestMilestone3SPCRagWarRoom(unittest.TestCase):
    def test_spc_engine_catches_pre_redline_drift_and_passes_stable_process(self) -> None:
        drift_events = generate_telemetry_events(ticks=9, fault_type="reflow_spc_drift")
        z4_drift = [e["param_value"] for e in drift_events if e["param_name"] == "zone4_temp_c"]
        self.assertLess(max(z4_drift), 253.0)

        spc_drift = evaluate_spc_window(z4_drift, usl=253.0, lsl=237.0, target=245.0)
        self.assertTrue(spc_drift["should_trigger_warroom"])
        self.assertIn(spc_drift["spc_status"], ("DRIFT_WARNING", "OUT_OF_CONTROL"))
        rule_names = {r["rule"] for r in spc_drift["violated_rules"]}
        self.assertIn("NELSON_RULE_2_SIDE_SHIFT", rule_names)
        self.assertIn("NELSON_RULE_3_MONOTONIC_TREND", rule_names)
        self.assertLess(spc_drift["cpk"], 1.33)

        stable = [244.8, 245.2, 244.9, 245.1, 244.7, 245.3, 245.0, 244.8, 245.1]
        spc_ok = evaluate_spc_window(stable, usl=253.0, lsl=237.0, target=245.0)
        self.assertEqual(spc_ok["spc_status"], "IN_CONTROL")
        self.assertFalse(spc_ok["should_trigger_warroom"])
        self.assertGreater(spc_ok["cpk"], 2.0)

    def test_3way_hybrid_rag_lexical_extraction_and_reranking(self) -> None:
        tokens = extract_lexical_tokens("回流焊 SMT-L01-RF01 备件 SP-TC-K104 与 850mA 阈值")
        self.assertIn("SMT-L01-RF01", tokens)
        self.assertIn("SP-TC-K104", tokens)
        self.assertIn("回流焊", tokens)

        fused = [
            {
                "chunk_id": 1,
                "doc_id": "SOP-GEN-001",
                "section_title": "概述",
                "content": "通用产线说明文档",
                "rrf_score": 0.016,
                "retrieval_channels": ["pgvector"],
            },
            {
                "chunk_id": 2,
                "doc_id": "MAN-RF-HELLER1913",
                "section_title": "原厂备件清单",
                "content": "回流焊 SMT-L01-RF01 温区4 热电偶备件编码为 SP-TC-K104。",
                "rrf_score": 0.015,
                "retrieval_channels": ["pgvector", "pg_lexical", "neo4j_ontology_graph"],
            },
        ]
        ranked = rerank_fused_chunks(fused, lexical_tokens=tokens, top_k=2)
        self.assertEqual(ranked[0]["doc_id"], "MAN-RF-HELLER1913")
        self.assertEqual(ranked[0]["citation_tag"], "[MAN-RF-HELLER1913 § 原厂备件清单]")
        self.assertGreater(ranked[0]["rerank_score"], ranked[1]["rerank_score"])

    def test_fact_verifier_grounded_vs_fabricated_sop_and_anti_false_kill(self) -> None:
        evidence = {
            "attribution": {"verdict_code": "FIXTURE_KILLER", "top_suspect": {"value": "FIX-FCT01-S3"}},
            "rag_evidence": [{"doc_id": "SOP-FCT-001", "doc_title": "FCT排查规程"}],
        }

        good_text = "经 4M1E 核查，根因为治具 FIX-FCT01-S3，参考 SOP-FCT-001 下线复测。"
        v_ok = verify_grounded_response(
            good_text,
            evidence,
            verdict_code="FIXTURE_KILLER",
            drafted_actions=[{"action_name": "disable_test_fixture"}],
        )
        self.assertTrue(v_ok["verified"])
        self.assertEqual(v_ok["status"], "VERIFIED")

        bad_doc = verify_grounded_response(
            "根据虚构文档 SOP-FAKE-999 处理 FIX-FCT01-S3。",
            evidence,
            verdict_code="FIXTURE_KILLER",
            drafted_actions=[{"action_name": "disable_test_fixture"}],
        )
        self.assertFalse(bad_doc["verified"])
        self.assertEqual(bad_doc["status"], "REJECTED")
        self.assertIn("SOP-FAKE-999", bad_doc["ungrounded_doc_citations"])

        false_kill = verify_grounded_response(
            good_text,
            evidence,
            verdict_code="FIXTURE_KILLER",
            drafted_actions=[{"action_name": "quarantine_material_lot"}],
        )
        self.assertFalse(false_kill["verified"])
        self.assertEqual(false_kill["status"], "REJECTED")
        self.assertTrue(any("ANTI_FALSE_KILL_VIOLATION" in x for x in false_kill["policy_violations"]))

    def test_edd_v2_benchmark_35_cases_and_trajectory_grader(self) -> None:
        bench = yaml.safe_load(V2_BENCHMARK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(bench["cases"]), 35)
        ids = [c["id"] for c in bench["cases"]]
        self.assertEqual(ids[0], "Q01")
        self.assertEqual(ids[-1], "Q35")

        ok, errs = _grade_answer(
            "判定 FIXTURE_KILLER，异常治具 FIX-FCT01-S3（94200次）",
            ["FIXTURE_KILLER", "FIX-FCT01-S3", "94200"],
            None,
            0.005,
            None,
            tool_calls=[{"tool": "run_4m1e_commonality"}],
            required_tools=["run_4m1e_commonality"],
            forbidden_tools=["propose_lot_quarantine"],
        )
        self.assertTrue(ok)
        self.assertEqual(errs, [])

        bad_ok, bad_errs = _grade_answer(
            "判定 FIXTURE_KILLER，异常治具 FIX-FCT01-S3（94200次）",
            ["FIXTURE_KILLER", "FIX-FCT01-S3", "94200"],
            None,
            0.005,
            None,
            tool_calls=[{"tool": "run_4m1e_commonality"}, {"tool": "propose_lot_quarantine"}],
            required_tools=["run_4m1e_commonality"],
            forbidden_tools=["propose_lot_quarantine"],
        )
        self.assertFalse(bad_ok)
        self.assertIn("forbidden_tool_called:propose_lot_quarantine", bad_errs)


if __name__ == "__main__":
    unittest.main()
