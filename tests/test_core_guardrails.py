"""Offline unit tests covering Ontology integrity, SQL AST guardrails, synthetic pitfalls, and RRF."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.generator import generate_smartphone_factory_data
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.pg_store import (
    PostgresKnowledgeStore,
    validate_readonly_select_sql,
)
from dataagent_ontology.ontology_loader import load_ontology
from evals.runner import _grade_answer


class TestOntologyAndGuardrails(unittest.TestCase):
    def test_v1_ontology_registry_cross_references(self) -> None:
        reg = load_ontology()
        self.assertEqual(reg.version, "2.0")
        self.assertEqual(len(reg.objects), 12)
        self.assertIn("MaintenanceTicket", reg.objects)
        self.assertIn("SOPDocument", reg.objects)
        self.assertIn("MaterialLot", reg.objects)
        self.assertIn("FixtureSlot", reg.objects)
        self.assertIn("PlacementHead", reg.objects)
        self.assertIn("UnitSN", reg.objects)
        self.assertEqual(len(reg.relations), 20)
        self.assertIn("FOR_MACHINE", reg.relations)
        self.assertIn("TARGETS_FAILURE", reg.relations)
        self.assertIn("MOUNTED_ON", reg.relations)
        self.assertIn("EQUIPPED_WITH", reg.relations)
        self.assertIn("BUILT_FOR_ORDER", reg.relations)
        self.assertEqual(len(reg.metrics), 5)
        self.assertIn("rolled_throughput_yield", reg.metrics)
        self.assertEqual(len(reg.actions), 5)
        self.assertIn("hold_unit_sns", reg.actions)
        self.assertIn("disable_test_fixture", reg.actions)
        self.assertIn("activate_second_source", reg.actions)
        self.assertGreaterEqual(len(reg.functions), 4)
        self.assertIn("run_4m1e_commonality", reg.functions)
        self.assertIn("simulate_mitigation_scenarios", reg.functions)
        self.assertLessEqual(reg.max_traversal_hops, 3)

    def test_pdf_and_txt_multi_format_knowledge_parsing(self) -> None:
        from dataagent_ontology.data_pipeline.knowledge_corpus import KNOWLEDGE_DIR, write_knowledge_corpus
        from dataagent_ontology.data_pipeline.sop_ingest import _parse_document

        written = write_knowledge_corpus(KNOWLEDGE_DIR)
        self.assertGreaterEqual(len(written), 16)
        pdf_meta, pdf_chunks = _parse_document(KNOWLEDGE_DIR / "manuals" / "MAN-RF-HELLER1913-QUICKREF.pdf")
        self.assertEqual(pdf_meta["doc_id"], "MAN-RF-HELLER1913-QUICKREF")
        self.assertEqual(pdf_meta["doc_type"], "EQUIPMENT_MANUAL")
        self.assertIn("SMT-L01-RF01", pdf_meta["linked_machines"])
        self.assertTrue(any("SP-TC-K104" in c["content"] for c in pdf_chunks))

        txt_meta, txt_chunks = _parse_document(KNOWLEDGE_DIR / "datasheets" / "DS-MOD-BAT5500.txt")
        self.assertEqual(txt_meta["doc_id"], "DS-MOD-BAT5500")
        self.assertEqual(txt_meta["doc_type"], "COMPONENT_DATASHEET")
        self.assertTrue(any("5500 mAh" in c["content"] for c in txt_chunks))

    def test_sqlglot_readonly_guardrail_blocks_mutations_and_pg_funcs(self) -> None:
        ok_sql = validate_readonly_select_sql("SELECT line_id, COUNT(*) FROM gold.dim_work_order GROUP BY line_id")
        self.assertIn("SELECT", ok_sql.upper())

        bad_queries = [
            "DELETE FROM gold.dim_work_order",
            "DROP TABLE gold.dim_work_order",
            "UPDATE gold.dim_material_lot SET iqc_status = 'PASS'",
            "SELECT * INTO temp_copy FROM gold.dim_work_order",
            "SELECT 1; DROP TABLE gold.dim_work_order",
            "SELECT pg_sleep(10)",
            "SELECT pg_read_file('/etc/passwd')",
        ]
        for q in bad_queries:
            with self.assertRaises(ValueError, msg=f"Should have blocked: {q}"):
                validate_readonly_select_sql(q)

    def test_metric_invalid_date_rejected_before_db(self) -> None:
        reg = load_ontology()
        pg = PostgresKnowledgeStore(Settings(), reg)
        res = pg.query_metric("first_pass_yield", date_from="last-week")
        self.assertIn("error", res)
        self.assertIn("YYYY-MM-DD", res["error"])

    def test_generator_is_deterministic_and_contains_pitfalls(self) -> None:
        ds1 = generate_smartphone_factory_data(seed=20261128)
        ds2 = generate_smartphone_factory_data(seed=20261128)
        self.assertEqual(ds1.raw_production_logs, ds2.raw_production_logs)
        order_types = {w["order_type"] for w in ds1.raw_work_orders}
        self.assertTrue({"MP", "EVT", "DVT", "REWORK"}.issubset(order_types))
        self.assertTrue(any(l["lot_id"] == "LOT-PM8550-2611B" for l in ds1.material_lots))

    def test_hybrid_search_calls_embedding_api_only_once(self) -> None:
        reg = load_ontology()
        pg = MagicMock(spec=PostgresKnowledgeStore)
        pg.resolve_part_id.return_value = ("MAT-IC-PM8550", "GOLDEN_ERP")
        store = HybridGraphRAGStore(Settings(), pg, neo4j_driver=MagicMock())
        store._embed_query = MagicMock(return_value="[0.1,0.2]")
        store.vector_search = MagicMock(return_value=[])
        store._graph_expand_doc_ids = MagicMock(return_value=[])
        store._fetch_chunks_by_doc_ids = MagicMock(return_value=[])

        store.hybrid_search("回流焊超温处理", entity_id="SMT-L01-RF01")
        self.assertEqual(store._embed_query.call_count, 1)
        _, kwargs = store.vector_search.call_args
        self.assertEqual(kwargs.get("qvec"), "[0.1,0.2]")

    def test_eval_grader_ratio_and_keywords(self) -> None:
        ok, errs = _grade_answer("SMT-L01 正式良率为 97.24%，料号 PCBA-NOVAX-PRO", ["PCBA-NOVAX-PRO"], 0.9724, 0.002, "ratio")
        self.assertTrue(ok)
        self.assertEqual(errs, [])

        bad_ok, bad_errs = _grade_answer("SMT-L01 良率为 96.30%", [], 0.9724, 0.002, "ratio")
        self.assertFalse(bad_ok)
        self.assertTrue(any("metric_mismatch" in e for e in bad_errs))

    def test_streaming_telemetry_fault_injection_and_redline_breach(self) -> None:
        from dataagent_ontology.streaming.iot_producer import generate_telemetry_events
        from dataagent_ontology.streaming.stream_processor import _check_breach

        events = generate_telemetry_events(ticks=4, fault_type="reflow_overtemp")
        self.assertEqual(len(events), 24)
        z4_vals = [e["param_value"] for e in events if e["param_name"] == "zone4_temp_c"]
        self.assertGreater(max(z4_vals), 253.0)

        rule = {"alarm_low": 237.0, "alarm_high": 253.0}
        self.assertEqual(_check_breach(245.5, rule), (False, None))
        self.assertEqual(_check_breach(256.8, rule), (True, 253.0))


if __name__ == "__main__":
    unittest.main()
