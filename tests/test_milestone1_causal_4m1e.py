"""Offline unit tests for v2.0 Milestone 1:
- 10k-scale UnitSN generation with 3 confounding failure cases & zero pre-baked answer cheat
- Exact Fisher's exact test & Yates Chi-Square math kernel
- 4M1E statistical attribution across Case 1 (Material), Case 2 (Fixture False-Kill Trap), Case 3 (Cavity Drift)
- Data Quality contract gate PASS / WARN / FAIL transitions
- ontology/functions.yaml loading & cross-reference validation
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dataagent_ontology.data_pipeline.data_quality import evaluate_quality_metrics
from dataagent_ontology.data_pipeline.generator import generate_smartphone_factory_data
from dataagent_ontology.functions.commonality_4m1e import (
    evaluate_4m1e_events,
    fisher_exact_greater_pvalue,
    yates_chi2_stat,
)
from dataagent_ontology.ontology_loader import FunctionDef, OntologyRegistry, load_ontology


class TestMilestone1Causal4M1E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ds = generate_smartphone_factory_data(seed=20261128)

    def test_no_prebaked_suspected_lot_causes_and_10k_scale(self) -> None:
        self.assertEqual(self.ds.suspected_lot_causes, [])
        self.assertEqual(len(self.ds.raw_unit_sns), 10400)
        self.assertGreaterEqual(len(self.ds.raw_unit_process_events), 24000)
        self.assertEqual(len(self.ds.fixture_slots), 10)
        self.assertEqual(len(self.ds.placement_heads), 4)
        slot3 = next(f for f in self.ds.fixture_slots if f["fixture_id"] == "FIX-FCT01-S3")
        self.assertGreater(slot3["probe_cycle_count"], 80000)

    def test_fisher_exact_and_yates_chi2_accuracy(self) -> None:
        # Equal defect rates (10/100 vs 10/100) must not be significant
        p_equal = fisher_exact_greater_pvalue(10, 90, 10, 90)
        self.assertGreater(p_equal, 0.4)
        self.assertEqual(yates_chi2_stat(10, 90, 10, 90), 0.0)

        # Extreme concentration (64/200 vs 12/1400) must be astronomically significant
        p_extreme = fisher_exact_greater_pvalue(64, 136, 12, 1388)
        self.assertLess(p_extreme, 1e-20)
        self.assertGreater(yates_chi2_stat(64, 136, 12, 1388), 250.0)

    def test_case1_true_material_killer_wo108_fct(self) -> None:
        events = [
            e
            for e in self.ds.raw_unit_process_events
            if e["work_order_id"] == "WO-202611-108" and e["station_type"] == "FCT"
        ]
        res = evaluate_4m1e_events(events)
        self.assertEqual(res["verdict_code"], "MATERIAL_KILLER")
        self.assertEqual(res["mapped_failure_mode_id"], "FM-PMIC-DEFECT")
        self.assertIsNotNone(res["top_suspect"])
        self.assertEqual(res["top_suspect"]["axis"], "Material")
        self.assertEqual(res["top_suspect"]["value"], "LOT-PM8550-2611B")
        self.assertLess(res["top_suspect"]["p_value"], 1e-10)
        self.assertGreater(res["top_suspect"]["relative_risk"], 8.0)
        self.assertFalse(res["anti_false_kill_check"]["false_kill_trap_detected"])

    def test_case2_fixture_false_kill_trap_prevents_lot_quarantine(self) -> None:
        events = [
            e
            for e in self.ds.raw_unit_process_events
            if e["work_order_id"] == "WO-202611-107" and e["station_type"] == "FCT"
        ]
        res = evaluate_4m1e_events(events)
        self.assertEqual(res["verdict_code"], "FIXTURE_KILLER")
        self.assertEqual(res["recommended_action_type"], "disable_test_fixture")
        self.assertIsNotNone(res["top_suspect"])
        self.assertEqual(res["top_suspect"]["axis"], "Measurement")
        self.assertEqual(res["top_suspect"]["value"], "FIX-FCT01-S3")
        self.assertLess(res["top_suspect"]["p_value"], 1e-20)
        # Critical anti-false-kill & zero-collinearity assertions:
        self.assertTrue(res["anti_false_kill_check"]["false_kill_trap_detected"])
        self.assertFalse(res["anti_false_kill_check"]["material_significant"])
        sig_axes = [d["axis"] for d in res["dimension_summary"] if d["status"] == "SIGNIFICANT"]
        self.assertEqual(sig_axes, ["Measurement"])

    def test_case3_spc_drift_panel_cavity2_killer(self) -> None:
        events = [
            e
            for e in self.ds.raw_unit_process_events
            if e["work_order_id"] == "WO-202611-103"
            and e["prod_date"] == "2026-11-23"
            and e["station_type"] == "AOI"
        ]
        res = evaluate_4m1e_events(events)
        self.assertEqual(res["verdict_code"], "CAVITY_PROCESS_KILLER")
        self.assertEqual(res["mapped_failure_mode_id"], "FM-BGA-COLD-SOLDER")
        self.assertIsNotNone(res["top_suspect"])
        self.assertEqual(res["top_suspect"]["axis"], "Method")
        self.assertEqual(res["top_suspect"]["value"], "CAVITY-2")
        self.assertLess(res["top_suspect"]["p_value"], 1e-10)
        sig_axes = [d["axis"] for d in res["dimension_summary"] if d["status"] == "SIGNIFICANT"]
        self.assertEqual(sig_axes, ["Method"])

    def test_healthy_baseline_returns_inconclusive_or_baseline(self) -> None:
        events = [
            e
            for e in self.ds.raw_unit_process_events
            if e["work_order_id"] == "WO-202611-104" and e["station_type"] == "FCT"
        ]
        res = evaluate_4m1e_events(events)
        self.assertEqual(res["verdict_code"], "INCONCLUSIVE_OR_BASELINE")
        self.assertIsNone(res["top_suspect"])

    def test_data_quality_contracts_pass_warn_fail(self) -> None:
        clean = evaluate_quality_metrics(
            {
                "unit_sn_count": 10400,
                "unit_event_count": 25000,
                "orphan_sn_wo_rate": 0.0,
                "orphan_event_sn_rate": 0.0,
                "part_resolution_rate": 1.0,
                "fct_null_fixture_rate": 0.0,
                "null_lot_rate": 0.0,
                "duplicate_wo_count": 0,
                "prebaked_cause_count": 0,
            }
        )
        self.assertEqual(clean["overall_status"], "PASS")
        self.assertEqual(clean["blocking_issues"], [])

        warn = evaluate_quality_metrics(
            {
                "unit_sn_count": 10400,
                "unit_event_count": 25000,
                "orphan_sn_wo_rate": 0.002,
                "orphan_event_sn_rate": 0.0,
                "part_resolution_rate": 1.0,
                "fct_null_fixture_rate": 0.0,
                "null_lot_rate": 0.0,
                "duplicate_wo_count": 0,
                "prebaked_cause_count": 0,
            }
        )
        self.assertEqual(warn["overall_status"], "WARN")

        broken = evaluate_quality_metrics(
            {
                "unit_sn_count": 10400,
                "unit_event_count": 25000,
                "orphan_sn_wo_rate": 0.0,
                "orphan_event_sn_rate": 0.0,
                "part_resolution_rate": 1.0,
                "fct_null_fixture_rate": 0.15,
                "null_lot_rate": 0.0,
                "duplicate_wo_count": 2,
                "prebaked_cause_count": 0,
            }
        )
        self.assertEqual(broken["overall_status"], "FAIL")
        self.assertEqual(len(broken["blocking_issues"]), 2)

    def test_functions_yaml_cross_reference_validation(self) -> None:
        reg = load_ontology()
        self.assertIn("run_4m1e_commonality", reg.functions)
        self.assertIn("check_data_quality_contracts", reg.functions)
        self.assertIn("trace_unit_sn_genealogy", reg.functions)

        # Invalid target_object must fail Pydantic cross-reference validation
        bad_fn = FunctionDef(
            name="bad_fn",
            display_name="Bad Fn",
            category="TEST",
            entrypoint="foo:bar",
            description="Should fail",
            target_objects=["NonExistentObject"],
        )
        with self.assertRaises(ValidationError):
            OntologyRegistry(
                domain=reg.domain,
                version=reg.version,
                max_traversal_hops=reg.max_traversal_hops,
                objects=reg.objects,
                relations=reg.relations,
                metrics=reg.metrics,
                actions=reg.actions,
                functions={"bad_fn": bad_fn},
            )


if __name__ == "__main__":
    unittest.main()
