"""Offline unit tests for v2.0 Milestone 2:
- Hybrid OSDK Dynamic Object Set SQL & Bounded-Hop Cypher Compiler (zero-code extensibility proof!)
- Derived composite metric AST evaluator (RTY = SMT_FPY * FATP_FPY) & security checks
- What-If Operational Decision Sandbox across Material, Fixture, and Cavity scenarios
- Declarative actions.yaml v2 contract validation
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dataagent_ontology.config import Settings
from dataagent_ontology.functions.whatif_simulator import simulate_mitigation_matrix
from dataagent_ontology.knowledge_store.pg_store import eval_derived_metric_expression
from dataagent_ontology.ontology_loader import (
    ObjectDef,
    OntologyRegistry,
    PropertyDef,
    RelationDef,
    load_ontology,
)
from dataagent_ontology.osdk.query_compiler import OntologyQueryCompiler


class TestMilestone2OSDKWhatIfActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reg = load_ontology()
        cls.settings = Settings()

    def test_osdk_zero_code_extensibility_for_dynamic_object_and_relation(self) -> None:
        """Adding a brand-new ObjectDef & RelationDef at runtime works immediately in OSDK."""
        custom_objects = copy.deepcopy(self.reg.objects)
        custom_relations = copy.deepcopy(self.reg.relations)

        custom_objects["SupplierContract"] = ObjectDef(
            name="SupplierContract",
            display_name="供应商质量协议",
            primary_key="contract_id",
            gold_table="gold.dim_supplier_contract",
            neo4j_label="SupplierContract",
            description="动态注册的测试对象",
            properties=[
                PropertyDef(name="contract_id", type="string", description="合同ID"),
                PropertyDef(name="supplier_id", type="string", description="供应商ID"),
                PropertyDef(name="penalty_rate", type="float", description="违约赔付系数"),
            ],
        )
        custom_relations["GOVERNS_LOT"] = RelationDef(
            name="GOVERNS_LOT",
            from_object="SupplierContract",
            to_object="MaterialLot",
            description="合同约束批次",
        )
        dynamic_reg = OntologyRegistry(
            domain=self.reg.domain,
            version="2.1-test",
            max_traversal_hops=self.reg.max_traversal_hops,
            objects=custom_objects,
            relations=custom_relations,
            metrics=self.reg.metrics,
            actions=self.reg.actions,
            functions=self.reg.functions,
        )

        compiler = OntologyQueryCompiler(self.settings, dynamic_reg)

        compiled_sql = compiler.compile_object_query(
            object_type="SupplierContract",
            filters=[{"field": "penalty_rate", "op": "gte", "value": 0.15}],
            order_by=[{"field": "penalty_rate", "direction": "desc"}],
            limit=10,
        )
        self.assertIn("FROM gold.dim_supplier_contract", compiled_sql.sql)
        self.assertIn("WHERE penalty_rate >= %s", compiled_sql.sql)
        self.assertEqual(compiled_sql.params, [0.15])

        compiled_cypher = compiler.compile_link_traversal(
            start_object="SupplierContract",
            start_id="CTR-001",
            relation_path=["GOVERNS_LOT", "IS_LOT_OF"],
        )
        self.assertEqual(compiled_cypher.target_object, "Part")
        self.assertIn("-[r0:GOVERNS_LOT]->(n1:MaterialLot)-[r1:IS_LOT_OF]->(n2:Part)", compiled_cypher.cypher)

    def test_osdk_security_guardrails_reject_unknown_fields_and_hop_overflow(self) -> None:
        compiler = OntologyQueryCompiler(self.settings, self.reg)

        # Reject unknown object
        with self.assertRaises(ValueError):
            compiler.compile_object_query(object_type="RawSecrets")

        # Reject unknown column (SQL injection attempt)
        with self.assertRaises(ValueError):
            compiler.compile_object_query(
                object_type="FixtureSlot",
                filters=[{"field": "status; DROP TABLE gold.dim_fixture_slot", "op": "eq", "value": "ACTIVE"}],
            )

        # Reject hop count > max_traversal_hops (3)
        with self.assertRaises(ValueError):
            compiler.compile_link_traversal(
                start_object="FixtureSlot",
                start_id="FIX-FCT01-S3",
                relation_path=["MOUNTED_ON", "HAS_MACHINE", "EXECUTED_ON", "FOR_PRODUCT"],
            )

        # Valid 2-hop reverse+forward link chain compiles cleanly
        trav = compiler.compile_link_traversal(
            start_object="FixtureSlot",
            start_id="FIX-FCT01-S3",
            relation_path=["MOUNTED_ON", "HAS_MACHINE"],
        )
        self.assertEqual(trav.target_object, "ProductionLine")
        self.assertIn("<-[r1:HAS_MACHINE]-(n2:ProductionLine)", trav.cypher)

    def test_derived_metric_ast_evaluator_and_safety(self) -> None:
        rty = eval_derived_metric_expression("smt_fpy * fatp_fpy", {"smt_fpy": 0.9724, "fatp_fpy": 0.9747})
        self.assertAlmostEqual(rty, 0.9478, places=4)

        # Must block unsafe function calls / code injection
        with self.assertRaises(ValueError):
            eval_derived_metric_expression("__import__('os').system('echo pwned')", {})

    def test_whatif_simulator_all_three_scenarios_pick_optimal_compliant_strategy(self) -> None:
        # Case 1: Material killer -> OPT-B (Quarantine + ECN 2nd source + Precise SN Hold)
        m1 = simulate_mitigation_matrix(
            scenario_type="MATERIAL_KILLER",
            context={
                "lot_id": "LOT-PM8550-2611B",
                "standby_qty": 15000,
                "required_component_qty": 7400,
                "exposed_sn_count": 1440,
                "failed_sn_count": 215,
                "p0_work_order_count": 2,
            },
        )
        self.assertEqual(m1["recommended_option_id"], "OPT-B")
        self.assertGreater(m1["estimated_savings_vs_worst_cny"], 200000.0)

        # Case 2: Fixture false-kill trap -> OPT-B (Lock slot + Retest), massive savings vs false line stop!
        m2 = simulate_mitigation_matrix(
            scenario_type="FIXTURE_KILLER",
            context={"fixture_id": "FIX-FCT01-S3", "total_fixture_slots": 8, "exposed_sn_count": 198, "failed_sn_count": 50},
        )
        self.assertEqual(m2["recommended_option_id"], "OPT-B")
        self.assertGreater(m2["estimated_savings_vs_worst_cny"], 350000.0)

        # Case 3: Cavity drift -> OPT-A (Preventive recalibration + Cavity-2 SN Hold)
        m3 = simulate_mitigation_matrix(
            scenario_type="CAVITY_PROCESS_KILLER",
            context={"machine_id": "SMT-L01-RF01", "cavity_label": "CAVITY-2", "exposed_sn_count": 400, "failed_sn_count": 53},
        )
        self.assertEqual(m3["recommended_option_id"], "OPT-A")
        self.assertGreater(m3["estimated_savings_vs_worst_cny"], 100000.0)

    def test_actions_v2_declarative_metadata(self) -> None:
        for name in (
            "create_maintenance_ticket",
            "quarantine_material_lot",
            "hold_unit_sns",
            "disable_test_fixture",
            "activate_second_source",
        ):
            self.assertIn(name, self.reg.actions)
            act = self.reg.actions[name]
            self.assertTrue(act.requires_human_confirmation)
            self.assertTrue(act.rollback_supported)
            self.assertGreaterEqual(len(act.preconditions), 1)
            self.assertGreaterEqual(len(act.side_effects), 1)


if __name__ == "__main__":
    unittest.main()
