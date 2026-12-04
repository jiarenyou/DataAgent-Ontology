"""Synchronize PostgreSQL Gold Ontology layer into Neo4j 5 Community property graph."""

from __future__ import annotations

from pathlib import Path

import psycopg
from neo4j import GraphDatabase
from psycopg.rows import dict_row

from dataagent_ontology.config import PROJECT_ROOT, Settings

CONSTRAINTS_PATH = PROJECT_ROOT / "infra" / "neo4j" / "constraints.cypher"


def _load_cypher_statements(path: Path) -> list[str]:
    lines = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("//")
    ]
    joined = "\n".join(lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def _fetch_gold(conn: psycopg.Connection, query: str) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query)
        rows = cur.fetchall()
    # Convert date/datetime objects to ISO strings for Neo4j compatibility
    cleaned: list[dict] = []
    for row in rows:
        item = {}
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                item[k] = v.isoformat()
            else:
                item[k] = v
        cleaned.append(item)
    return cleaned


def run_neo4j_sync(settings: Settings) -> dict:
    """Read Gold tables from PostgreSQL and populate Neo4j 7 node types + 12 edge types."""
    with psycopg.connect(settings.postgres_dsn) as pg_conn:
        lines = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_production_line")
        machines = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_machine")
        fixture_slots = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_fixture_slot")
        placement_heads = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_placement_head")
        alarms = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_alarm_code")
        failures = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_failure_mode")
        parts = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_part_master")
        lots = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_material_lot")
        work_orders = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_work_order")

        machine_parts = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_machine_part_map")
        alarm_failures = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_alarm_failure_map")
        bom_edges = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_bom")
        substitutes = _fetch_gold(pg_conn, "SELECT * FROM gold.dim_part_substitute")
        lot_usage = _fetch_gold(pg_conn, "SELECT * FROM gold.fact_lot_usage")
        suspected_lots = _fetch_gold(pg_conn, "SELECT * FROM gold.fact_suspected_lot_cause")
        machine_alarms = _fetch_gold(
            pg_conn,
            """
            SELECT
                machine_id,
                alarm_code,
                SUM(unplanned_fault_count)::int AS occurrence_count,
                MAX(prod_date)                  AS last_occurred_at
            FROM gold.fact_equipment_downtime_daily
            WHERE alarm_code IS NOT NULL AND unplanned_fault_count > 0
            GROUP BY machine_id, alarm_code
            """,
        )

    driver = GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    try:
        with driver.session() as session:
            # 1. Apply schema constraints & indexes
            for stmt in _load_cypher_statements(CONSTRAINTS_PATH):
                session.run(stmt)

            # 2. Reset dev graph for deterministic idempotent rebuild
            session.run("MATCH (n) DETACH DELETE n")

            # 3. Upsert 7 Ontology Object Node Labels
            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:ProductionLine {line_id: row.line_id})
                SET n.line_name = row.line_name,
                    n.workshop  = row.workshop,
                    n.status    = row.status
                """,
                rows=lines,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:Machine {machine_id: row.machine_id})
                SET n.machine_name = row.machine_name,
                    n.machine_type = row.machine_type,
                    n.line_id      = row.line_id,
                    n.vendor       = row.vendor,
                    n.status       = row.status
                """,
                rows=machines,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:AlarmCode {alarm_code: row.alarm_code})
                SET n.alarm_name   = row.alarm_name,
                    n.severity     = row.severity,
                    n.machine_type = row.machine_type,
                    n.description  = row.description
                """,
                rows=alarms,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:FailureMode {failure_mode_id: row.failure_mode_id})
                SET n.failure_name       = row.failure_name,
                    n.category           = row.category,
                    n.typical_root_cause = row.typical_root_cause,
                    n.recommended_check  = row.recommended_check
                """,
                rows=failures,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:Part {part_id: row.part_id})
                SET n.part_name    = row.part_name,
                    n.part_level   = row.part_level,
                    n.category     = row.category,
                    n.legacy_codes = row.legacy_codes,
                    n.is_critical  = row.is_critical
                """,
                rows=parts,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:MaterialLot {lot_id: row.lot_id})
                SET n.part_id       = row.part_id,
                    n.supplier_id   = row.supplier_id,
                    n.supplier_name = row.supplier_name,
                    n.received_date = row.received_date,
                    n.iqc_status    = row.iqc_status,
                    n.qty_received  = row.qty_received
                """,
                rows=lots,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:WorkOrder {work_order_id: row.work_order_id})
                SET n.product_part_id   = row.product_part_id,
                    n.order_type        = row.order_type,
                    n.planned_qty       = row.planned_qty,
                    n.completed_qty     = row.completed_qty,
                    n.status            = row.status,
                    n.line_id           = row.line_id,
                    n.due_date          = row.due_date,
                    n.customer_priority = row.customer_priority
                """,
                rows=work_orders,
            )

            # v2.0 4M1E Equipment Sub-Components (Polyglot Persistence: 10k+ UnitSN stay in PG Gold)
            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:FixtureSlot {fixture_id: row.fixture_id})
                SET n.fixture_name      = row.fixture_name,
                    n.machine_id        = row.machine_id,
                    n.slot_no           = row.slot_no,
                    n.fixture_type      = row.fixture_type,
                    n.probe_cycle_count = row.probe_cycle_count,
                    n.status            = row.status
                """,
                rows=fixture_slots,
            )

            session.run(
                """
                UNWIND $rows AS row
                MERGE (n:PlacementHead {head_id: row.head_id})
                SET n.machine_id   = row.machine_id,
                    n.nozzle_model = row.nozzle_model,
                    n.feeder_slot  = row.feeder_slot,
                    n.head_seq     = row.head_seq,
                    n.status       = row.status
                """,
                rows=placement_heads,
            )

            # 4. Upsert 12 Ontology Relationship Types
            # (1) HAS_MACHINE
            session.run(
                """
                UNWIND $rows AS row
                MATCH (l:ProductionLine {line_id: row.line_id})
                MATCH (m:Machine {machine_id: row.machine_id})
                MERGE (l)-[r:HAS_MACHINE]->(m)
                SET r.station_seq = row.station_seq
                """,
                rows=machines,
            )

            # (2) PRODUCES_PART
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Machine {machine_id: row.machine_id})
                MATCH (p:Part {part_id: row.part_id})
                MERGE (m)-[r:PRODUCES_PART]->(p)
                SET r.process_step = row.process_step
                """,
                rows=machine_parts,
            )

            # (3) EMITS_ALARM
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Machine {machine_id: row.machine_id})
                MATCH (a:AlarmCode {alarm_code: row.alarm_code})
                MERGE (m)-[r:EMITS_ALARM]->(a)
                SET r.occurrence_count = row.occurrence_count,
                    r.last_occurred_at = row.last_occurred_at
                """,
                rows=machine_alarms,
            )

            # (4) INDICATES
            session.run(
                """
                UNWIND $rows AS row
                MATCH (a:AlarmCode {alarm_code: row.alarm_code})
                MATCH (f:FailureMode {failure_mode_id: row.failure_mode_id})
                MERGE (a)-[r:INDICATES]->(f)
                SET r.confidence      = row.confidence,
                    r.evidence_source = row.evidence_source
                """,
                rows=alarm_failures,
            )

            # (5) BOM_CHILD
            session.run(
                """
                UNWIND $rows AS row
                MATCH (parent:Part {part_id: row.parent_part_id})
                MATCH (child:Part {part_id: row.child_part_id})
                MERGE (parent)-[r:BOM_CHILD]->(child)
                SET r.qty_per_parent = row.qty_per_parent,
                    r.bom_level      = row.bom_level
                """,
                rows=bom_edges,
            )

            # (6) SUBSTITUTE_FOR
            session.run(
                """
                UNWIND $rows AS row
                MATCH (alt:Part {part_id: row.alt_part_id})
                MATCH (pri:Part {part_id: row.primary_part_id})
                MERGE (alt)-[r:SUBSTITUTE_FOR]->(pri)
                SET r.ecn_no               = row.ecn_no,
                    r.qualification_status = row.qualification_status,
                    r.priority             = row.priority
                """,
                rows=substitutes,
            )

            # (7) IS_LOT_OF
            session.run(
                """
                UNWIND $rows AS row
                MATCH (lot:MaterialLot {lot_id: row.lot_id})
                MATCH (p:Part {part_id: row.part_id})
                MERGE (lot)-[:IS_LOT_OF]->(p)
                """,
                rows=lots,
            )

            # (8) CONSUMED_ON (MaterialLot -> Machine)
            session.run(
                """
                UNWIND $rows AS row
                MATCH (lot:MaterialLot {lot_id: row.lot_id})
                MATCH (m:Machine {machine_id: row.machine_id})
                MERGE (lot)-[r:CONSUMED_ON {start_time: row.start_time, shift: row.shift}]->(m)
                SET r.end_time   = row.end_time,
                    r.qty_loaded = row.qty_loaded
                """,
                rows=lot_usage,
            )

            # (9) CONSUMED_LOT (WorkOrder -> MaterialLot)
            session.run(
                """
                UNWIND $rows AS row
                MATCH (w:WorkOrder {work_order_id: row.work_order_id})
                MATCH (lot:MaterialLot {lot_id: row.lot_id})
                MERGE (w)-[r:CONSUMED_LOT]->(lot)
                SET r.qty_used   = row.qty_used,
                    r.usage_date = row.usage_date
                """,
                rows=lot_usage,
            )

            # (10) FOR_PRODUCT & (11) EXECUTED_ON
            session.run(
                """
                UNWIND $rows AS row
                MATCH (w:WorkOrder {work_order_id: row.work_order_id})
                MATCH (p:Part {part_id: row.product_part_id})
                MATCH (l:ProductionLine {line_id: row.line_id})
                MERGE (w)-[:FOR_PRODUCT]->(p)
                MERGE (w)-[:EXECUTED_ON]->(l)
                """,
                rows=work_orders,
            )

            # (12) SUSPECTED_CAUSE_OF (empty on seed in v2.0 — written only dynamically after 4M1E attribution)
            if suspected_lots:
                session.run(
                    """
                    UNWIND $rows AS row
                    MATCH (lot:MaterialLot {lot_id: row.lot_id})
                    MATCH (f:FailureMode {failure_mode_id: row.failure_mode_id})
                    MERGE (lot)-[r:SUSPECTED_CAUSE_OF]->(f)
                    SET r.defect_rate_delta = row.defect_rate_delta,
                        r.status            = row.status
                    """,
                    rows=suspected_lots,
                )

            # (13) MOUNTED_ON (FixtureSlot -> Machine)
            session.run(
                """
                UNWIND $rows AS row
                MATCH (f:FixtureSlot {fixture_id: row.fixture_id})
                MATCH (m:Machine {machine_id: row.machine_id})
                MERGE (f)-[r:MOUNTED_ON]->(m)
                SET r.slot_no = row.slot_no
                """,
                rows=fixture_slots,
            )

            # (14) EQUIPPED_WITH (Machine -> PlacementHead)
            session.run(
                """
                UNWIND $rows AS row
                MATCH (m:Machine {machine_id: row.machine_id})
                MATCH (h:PlacementHead {head_id: row.head_id})
                MERGE (m)-[r:EQUIPPED_WITH]->(h)
                SET r.head_seq = row.head_seq
                """,
                rows=placement_heads,
            )

            # Collect graph stats
            node_counts = {
                rec["label"]: rec["cnt"]
                for rec in session.run(
                    "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS cnt ORDER BY label"
                )
            }
            rel_counts = {
                rec["rel_type"]: rec["cnt"]
                for rec in session.run(
                    "MATCH ()-[r]->() RETURN type(r) AS rel_type, count(*) AS cnt ORDER BY rel_type"
                )
            }
    finally:
        driver.close()

    return {"nodes": node_counts, "relations": rel_counts}
