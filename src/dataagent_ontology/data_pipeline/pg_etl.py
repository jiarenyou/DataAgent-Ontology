"""PostgreSQL Medallion ETL (Bronze -> Silver Entity Resolution -> Gold Ontology Layer)."""

from __future__ import annotations

import psycopg

from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.generator import SyntheticDataset

BRONZE_DDL = """
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

DROP TABLE IF EXISTS bronze.raw_mes_lines CASCADE;
CREATE TABLE bronze.raw_mes_lines (
    line_id   TEXT NOT NULL,
    line_name TEXT NOT NULL,
    workshop  TEXT NOT NULL,
    status    TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_machines CASCADE;
CREATE TABLE bronze.raw_mes_machines (
    machine_id   TEXT NOT NULL,
    machine_name TEXT NOT NULL,
    machine_type TEXT NOT NULL,
    line_id      TEXT NOT NULL,
    station_seq  INTEGER NOT NULL,
    vendor       TEXT NOT NULL,
    status       TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_machine_parts CASCADE;
CREATE TABLE bronze.raw_mes_machine_parts (
    machine_id   TEXT NOT NULL,
    part_id      TEXT NOT NULL,
    process_step TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_fixture_slots CASCADE;
CREATE TABLE bronze.raw_mes_fixture_slots (
    fixture_id        TEXT NOT NULL,
    fixture_name      TEXT NOT NULL,
    machine_id        TEXT NOT NULL,
    slot_no           INTEGER NOT NULL,
    fixture_type      TEXT NOT NULL,
    probe_cycle_count INTEGER NOT NULL,
    status            TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_placement_heads CASCADE;
CREATE TABLE bronze.raw_mes_placement_heads (
    head_id      TEXT NOT NULL,
    machine_id   TEXT NOT NULL,
    nozzle_model TEXT NOT NULL,
    feeder_slot  TEXT NOT NULL,
    head_seq     INTEGER NOT NULL,
    status       TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_scada_alarm_codes CASCADE;
CREATE TABLE bronze.raw_scada_alarm_codes (
    alarm_code   TEXT NOT NULL,
    alarm_name   TEXT NOT NULL,
    severity     TEXT NOT NULL,
    machine_type TEXT NOT NULL,
    description  TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_qms_failure_modes CASCADE;
CREATE TABLE bronze.raw_qms_failure_modes (
    failure_mode_id    TEXT NOT NULL,
    failure_name       TEXT NOT NULL,
    category           TEXT NOT NULL,
    typical_root_cause TEXT NOT NULL,
    recommended_check  TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_qms_alarm_failure_map CASCADE;
CREATE TABLE bronze.raw_qms_alarm_failure_map (
    alarm_code      TEXT NOT NULL,
    failure_mode_id TEXT NOT NULL,
    confidence      DOUBLE PRECISION NOT NULL,
    evidence_source TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_erp_parts CASCADE;
CREATE TABLE bronze.raw_erp_parts (
    part_id     TEXT NOT NULL,
    part_name   TEXT NOT NULL,
    part_level  TEXT NOT NULL,
    category    TEXT NOT NULL,
    is_critical BOOLEAN NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_part_aliases CASCADE;
CREATE TABLE bronze.raw_mes_part_aliases (
    legacy_code    TEXT NOT NULL,
    golden_part_id TEXT NOT NULL,
    source_system  TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_erp_bom CASCADE;
CREATE TABLE bronze.raw_erp_bom (
    parent_part_id TEXT NOT NULL,
    child_part_id  TEXT NOT NULL,
    qty_per_parent INTEGER NOT NULL,
    bom_level      INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_erp_substitutes CASCADE;
CREATE TABLE bronze.raw_erp_substitutes (
    alt_part_id          TEXT NOT NULL,
    primary_part_id      TEXT NOT NULL,
    ecn_no               TEXT NOT NULL,
    qualification_status TEXT NOT NULL,
    priority             INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_wms_material_lots CASCADE;
CREATE TABLE bronze.raw_wms_material_lots (
    lot_id        TEXT NOT NULL,
    part_id       TEXT NOT NULL,
    supplier_id   TEXT NOT NULL,
    supplier_name TEXT NOT NULL,
    received_date DATE NOT NULL,
    iqc_status    TEXT NOT NULL,
    qty_received  INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_qms_suspected_lot_causes CASCADE;
CREATE TABLE bronze.raw_qms_suspected_lot_causes (
    lot_id            TEXT NOT NULL,
    failure_mode_id   TEXT NOT NULL,
    defect_rate_delta DOUBLE PRECISION NOT NULL,
    status            TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_work_orders CASCADE;
CREATE TABLE bronze.raw_mes_work_orders (
    work_order_id    TEXT NOT NULL,
    raw_product_code TEXT NOT NULL,
    order_type       TEXT NOT NULL,
    planned_qty      INTEGER NOT NULL,
    completed_qty    INTEGER NOT NULL,
    status           TEXT NOT NULL,
    line_id          TEXT NOT NULL,
    due_date         DATE NOT NULL,
    customer_priority TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_lot_consumption CASCADE;
CREATE TABLE bronze.raw_mes_lot_consumption (
    lot_id        TEXT NOT NULL,
    raw_part_code TEXT NOT NULL,
    machine_id    TEXT NOT NULL,
    work_order_id TEXT NOT NULL,
    shift         TEXT NOT NULL,
    start_time    TIMESTAMP NOT NULL,
    end_time      TIMESTAMP NOT NULL,
    usage_date    DATE NOT NULL,
    qty_loaded    INTEGER NOT NULL,
    qty_used      INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_production_logs CASCADE;
CREATE TABLE bronze.raw_mes_production_logs (
    log_id           TEXT NOT NULL,
    prod_date        DATE NOT NULL,
    line_id          TEXT NOT NULL,
    machine_id       TEXT NOT NULL,
    raw_product_code TEXT NOT NULL,
    work_order_id    TEXT NOT NULL,
    order_type       TEXT NOT NULL,
    is_rework        BOOLEAN NOT NULL,
    shift            TEXT NOT NULL,
    input_qty        INTEGER NOT NULL,
    first_pass_qty   INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_scada_equipment_events CASCADE;
CREATE TABLE bronze.raw_scada_equipment_events (
    event_id                     TEXT NOT NULL,
    prod_date                    DATE NOT NULL,
    line_id                      TEXT NOT NULL,
    machine_id                   TEXT NOT NULL,
    machine_type                 TEXT NOT NULL,
    shift                        TEXT NOT NULL,
    downtime_category            TEXT NOT NULL,
    alarm_code                   TEXT,
    scheduled_production_minutes INTEGER NOT NULL,
    effective_good_minutes       DOUBLE PRECISION NOT NULL,
    planned_downtime_minutes     INTEGER NOT NULL,
    downtime_minutes             INTEGER NOT NULL,
    operating_hours              DOUBLE PRECISION NOT NULL,
    unplanned_fault_count        INTEGER NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_unit_sn CASCADE;
CREATE TABLE bronze.raw_mes_unit_sn (
    unit_sn          TEXT NOT NULL,
    work_order_id    TEXT NOT NULL,
    raw_product_code TEXT NOT NULL,
    line_id          TEXT NOT NULL,
    panel_id         TEXT NOT NULL,
    panel_cavity     INTEGER NOT NULL,
    pmic_lot_id      TEXT NOT NULL,
    current_stage    TEXT NOT NULL,
    quality_status   TEXT NOT NULL
);

DROP TABLE IF EXISTS bronze.raw_mes_unit_process_events CASCADE;
CREATE TABLE bronze.raw_mes_unit_process_events (
    event_id         TEXT NOT NULL,
    unit_sn          TEXT NOT NULL,
    work_order_id    TEXT NOT NULL,
    raw_product_code TEXT NOT NULL,
    line_id          TEXT NOT NULL,
    machine_id       TEXT NOT NULL,
    station_type     TEXT NOT NULL,
    prod_date        DATE NOT NULL,
    shift            TEXT NOT NULL,
    event_time       TIMESTAMP NOT NULL,
    panel_id         TEXT NOT NULL,
    panel_cavity     INTEGER NOT NULL,
    pmic_lot_id      TEXT NOT NULL,
    nozzle_id        TEXT NOT NULL,
    feeder_slot      TEXT NOT NULL,
    fixture_id       TEXT,
    measured_param   TEXT NOT NULL,
    measured_value   DOUBLE PRECISION NOT NULL,
    test_result      TEXT NOT NULL,
    defect_code      TEXT
);
"""

SILVER_AND_GOLD_SQL = """
-- =====================================================================
-- SILVER LAYER: Deduplication + Master Data Entity Resolution
-- =====================================================================

DROP TABLE IF EXISTS silver.part_code_mapping CASCADE;
CREATE TABLE silver.part_code_mapping AS
SELECT DISTINCT
    UPPER(TRIM(legacy_code))    AS raw_code,
    UPPER(TRIM(golden_part_id)) AS golden_part_id,
    source_system
FROM bronze.raw_mes_part_aliases
UNION
SELECT DISTINCT
    UPPER(TRIM(part_id)) AS raw_code,
    UPPER(TRIM(part_id)) AS golden_part_id,
    'GOLDEN_ERP'         AS source_system
FROM bronze.raw_erp_parts;

DROP TABLE IF EXISTS silver.work_orders_clean CASCADE;
CREATE TABLE silver.work_orders_clean AS
SELECT DISTINCT
    w.work_order_id,
    COALESCE(m.golden_part_id, w.raw_product_code) AS product_part_id,
    w.raw_product_code,
    w.order_type,
    w.planned_qty,
    w.completed_qty,
    w.status,
    w.line_id,
    w.due_date,
    w.customer_priority
FROM bronze.raw_mes_work_orders w
LEFT JOIN silver.part_code_mapping m
  ON UPPER(TRIM(w.raw_product_code)) = m.raw_code;

DROP TABLE IF EXISTS silver.lot_consumption_clean CASCADE;
CREATE TABLE silver.lot_consumption_clean AS
SELECT DISTINCT
    c.lot_id,
    COALESCE(m.golden_part_id, c.raw_part_code) AS part_id,
    c.raw_part_code,
    c.machine_id,
    c.work_order_id,
    c.shift,
    c.start_time,
    c.end_time,
    c.usage_date,
    c.qty_loaded,
    c.qty_used
FROM bronze.raw_mes_lot_consumption c
LEFT JOIN silver.part_code_mapping m
  ON UPPER(TRIM(c.raw_part_code)) = m.raw_code;

DROP TABLE IF EXISTS silver.production_logs_clean CASCADE;
CREATE TABLE silver.production_logs_clean AS
SELECT DISTINCT
    p.log_id,
    p.prod_date,
    p.line_id,
    p.machine_id,
    COALESCE(m.golden_part_id, p.raw_product_code) AS product_part_id,
    p.work_order_id,
    p.order_type,
    p.is_rework,
    p.shift,
    p.input_qty,
    p.first_pass_qty,
    GREATEST(p.input_qty - p.first_pass_qty, 0) AS defect_qty
FROM bronze.raw_mes_production_logs p
LEFT JOIN silver.part_code_mapping m
  ON UPPER(TRIM(p.raw_product_code)) = m.raw_code;

DROP TABLE IF EXISTS silver.equipment_events_clean CASCADE;
CREATE TABLE silver.equipment_events_clean AS
SELECT DISTINCT
    event_id,
    prod_date,
    line_id,
    machine_id,
    machine_type,
    shift,
    downtime_category,
    alarm_code,
    scheduled_production_minutes,
    effective_good_minutes,
    planned_downtime_minutes,
    downtime_minutes,
    operating_hours,
    unplanned_fault_count
FROM bronze.raw_scada_equipment_events;

-- =====================================================================
-- GOLD LAYER: Governed Ontology Dimensions & Semantic Metric Fact Tables
-- =====================================================================

DROP TABLE IF EXISTS gold.dim_production_line CASCADE;
CREATE TABLE gold.dim_production_line AS
SELECT DISTINCT line_id, line_name, workshop, status
FROM bronze.raw_mes_lines;

DROP TABLE IF EXISTS gold.dim_machine CASCADE;
CREATE TABLE gold.dim_machine AS
SELECT DISTINCT machine_id, machine_name, machine_type, line_id, station_seq, vendor, status
FROM bronze.raw_mes_machines;

DROP TABLE IF EXISTS gold.dim_fixture_slot CASCADE;
CREATE TABLE gold.dim_fixture_slot AS
SELECT DISTINCT fixture_id, fixture_name, machine_id, slot_no, fixture_type, probe_cycle_count, status
FROM bronze.raw_mes_fixture_slots;

DROP TABLE IF EXISTS gold.dim_placement_head CASCADE;
CREATE TABLE gold.dim_placement_head AS
SELECT DISTINCT head_id, machine_id, nozzle_model, feeder_slot, head_seq, status
FROM bronze.raw_mes_placement_heads;

DROP TABLE IF EXISTS gold.dim_alarm_code CASCADE;
CREATE TABLE gold.dim_alarm_code AS
SELECT DISTINCT alarm_code, alarm_name, severity, machine_type, description
FROM bronze.raw_scada_alarm_codes;

DROP TABLE IF EXISTS gold.dim_failure_mode CASCADE;
CREATE TABLE gold.dim_failure_mode AS
SELECT DISTINCT failure_mode_id, failure_name, category, typical_root_cause, recommended_check
FROM bronze.raw_qms_failure_modes;

DROP TABLE IF EXISTS gold.dim_part_master CASCADE;
CREATE TABLE gold.dim_part_master AS
SELECT
    p.part_id,
    p.part_name,
    p.part_level,
    p.category,
    p.is_critical,
    COALESCE(
        ARRAY_AGG(DISTINCT a.legacy_code) FILTER (WHERE a.legacy_code IS NOT NULL),
        ARRAY[]::TEXT[]
    ) AS legacy_codes
FROM bronze.raw_erp_parts p
LEFT JOIN bronze.raw_mes_part_aliases a
  ON p.part_id = a.golden_part_id
GROUP BY p.part_id, p.part_name, p.part_level, p.category, p.is_critical;

DROP TABLE IF EXISTS gold.dim_material_lot CASCADE;
CREATE TABLE gold.dim_material_lot AS
SELECT DISTINCT lot_id, part_id, supplier_id, supplier_name, received_date, iqc_status, qty_received
FROM bronze.raw_wms_material_lots;

DROP TABLE IF EXISTS gold.dim_work_order CASCADE;
CREATE TABLE gold.dim_work_order AS
SELECT
    work_order_id,
    product_part_id,
    order_type,
    planned_qty,
    completed_qty,
    status,
    line_id,
    due_date,
    customer_priority
FROM silver.work_orders_clean;

DROP TABLE IF EXISTS gold.dim_bom CASCADE;
CREATE TABLE gold.dim_bom AS
SELECT DISTINCT parent_part_id, child_part_id, qty_per_parent, bom_level
FROM bronze.raw_erp_bom;

DROP TABLE IF EXISTS gold.dim_part_substitute CASCADE;
CREATE TABLE gold.dim_part_substitute AS
SELECT DISTINCT alt_part_id, primary_part_id, ecn_no, qualification_status, priority
FROM bronze.raw_erp_substitutes;

DROP TABLE IF EXISTS gold.dim_machine_part_map CASCADE;
CREATE TABLE gold.dim_machine_part_map AS
SELECT DISTINCT machine_id, part_id, process_step
FROM bronze.raw_mes_machine_parts;

DROP TABLE IF EXISTS gold.dim_alarm_failure_map CASCADE;
CREATE TABLE gold.dim_alarm_failure_map AS
SELECT DISTINCT alarm_code, failure_mode_id, confidence, evidence_source
FROM bronze.raw_qms_alarm_failure_map;

DROP TABLE IF EXISTS gold.fact_lot_usage CASCADE;
CREATE TABLE gold.fact_lot_usage AS
SELECT
    lot_id,
    part_id,
    machine_id,
    work_order_id,
    shift,
    start_time,
    end_time,
    usage_date,
    qty_loaded,
    qty_used
FROM silver.lot_consumption_clean;

DROP TABLE IF EXISTS gold.fact_suspected_lot_cause CASCADE;
CREATE TABLE gold.fact_suspected_lot_cause AS
SELECT DISTINCT lot_id, failure_mode_id, defect_rate_delta, status
FROM bronze.raw_qms_suspected_lot_causes;

-- Semantic Metric Fact Table 1: first_pass_yield
DROP TABLE IF EXISTS gold.fact_production_daily CASCADE;
CREATE TABLE gold.fact_production_daily AS
SELECT
    prod_date,
    line_id,
    machine_id,
    product_part_id,
    work_order_id,
    order_type,
    is_rework,
    shift,
    SUM(input_qty)      AS input_qty,
    SUM(first_pass_qty) AS first_pass_qty,
    SUM(defect_qty)     AS defect_qty
FROM silver.production_logs_clean
GROUP BY prod_date, line_id, machine_id, product_part_id, work_order_id, order_type, is_rework, shift;

-- Semantic Metric Fact Table 2: oee
DROP TABLE IF EXISTS gold.fact_equipment_oee_daily CASCADE;
CREATE TABLE gold.fact_equipment_oee_daily AS
SELECT
    prod_date,
    line_id,
    machine_id,
    machine_type,
    shift,
    scheduled_production_minutes,
    effective_good_minutes,
    planned_downtime_minutes,
    downtime_minutes AS unplanned_downtime_minutes,
    TRUE             AS exclude_planned_downtime
FROM silver.equipment_events_clean
WHERE downtime_category IN ('RUNNING', 'UNPLANNED_FAULT');

-- Semantic Metric Fact Table 3: mtbf & unplanned_downtime_hours
DROP TABLE IF EXISTS gold.fact_equipment_downtime_daily CASCADE;
CREATE TABLE gold.fact_equipment_downtime_daily AS
SELECT
    prod_date,
    line_id,
    machine_id,
    machine_type,
    alarm_code,
    downtime_category,
    operating_hours,
    downtime_minutes,
    unplanned_fault_count
FROM silver.equipment_events_clean;

-- v2.0 Unit/SN Master & Temporal Station Event Layer (10k+ units for 4M1E statistics)
DROP TABLE IF EXISTS silver.unit_sn_clean CASCADE;
CREATE TABLE silver.unit_sn_clean AS
SELECT DISTINCT
    u.unit_sn,
    u.work_order_id,
    COALESCE(m.golden_part_id, u.raw_product_code) AS product_part_id,
    u.line_id,
    u.panel_id,
    u.panel_cavity,
    u.pmic_lot_id,
    u.current_stage,
    u.quality_status
FROM bronze.raw_mes_unit_sn u
LEFT JOIN silver.part_code_mapping m
  ON UPPER(TRIM(u.raw_product_code)) = m.raw_code;

DROP TABLE IF EXISTS gold.dim_unit_sn CASCADE;
CREATE TABLE gold.dim_unit_sn AS
SELECT * FROM silver.unit_sn_clean;

CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_unit_sn_pk ON gold.dim_unit_sn (unit_sn);
CREATE INDEX IF NOT EXISTS idx_dim_unit_sn_wo ON gold.dim_unit_sn (work_order_id);
CREATE INDEX IF NOT EXISTS idx_dim_unit_sn_lot ON gold.dim_unit_sn (pmic_lot_id);
CREATE INDEX IF NOT EXISTS idx_dim_unit_sn_panel ON gold.dim_unit_sn (panel_id);

DROP TABLE IF EXISTS silver.unit_process_events_clean CASCADE;
CREATE TABLE silver.unit_process_events_clean AS
SELECT DISTINCT
    e.event_id,
    e.unit_sn,
    e.work_order_id,
    COALESCE(m.golden_part_id, e.raw_product_code) AS product_part_id,
    e.line_id,
    e.machine_id,
    e.station_type,
    e.prod_date,
    e.shift,
    e.event_time,
    e.panel_id,
    e.panel_cavity,
    e.pmic_lot_id,
    e.nozzle_id,
    e.feeder_slot,
    e.fixture_id,
    e.measured_param,
    e.measured_value,
    e.test_result,
    e.defect_code
FROM bronze.raw_mes_unit_process_events e
LEFT JOIN silver.part_code_mapping m
  ON UPPER(TRIM(e.raw_product_code)) = m.raw_code;

DROP TABLE IF EXISTS gold.fact_unit_process_events CASCADE;
CREATE TABLE gold.fact_unit_process_events AS
SELECT * FROM silver.unit_process_events_clean;

CREATE INDEX IF NOT EXISTS idx_fact_unit_evt_sn ON gold.fact_unit_process_events (unit_sn);
CREATE INDEX IF NOT EXISTS idx_fact_unit_evt_slice ON gold.fact_unit_process_events (line_id, station_type, prod_date, shift);
CREATE INDEX IF NOT EXISTS idx_fact_unit_evt_wo ON gold.fact_unit_process_events (work_order_id, station_type);
CREATE INDEX IF NOT EXISTS idx_fact_unit_evt_fixture ON gold.fact_unit_process_events (fixture_id);
CREATE INDEX IF NOT EXISTS idx_fact_unit_evt_lot ON gold.fact_unit_process_events (pmic_lot_id);
"""


def _insert_rows(cur: psycopg.Cursor, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    col_sql = ", ".join(cols)
    placeholders = ", ".join(f"%({c})s" for c in cols)
    sql = f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})"
    cur.executemany(sql, rows)


def _copy_rows(cur: psycopg.Cursor, table: str, rows: list[dict]) -> None:
    """High-throughput PostgreSQL COPY bulk loader for 10k+ UnitSN / event tables."""
    if not rows:
        return
    cols = list(rows[0].keys())
    col_sql = ", ".join(cols)
    with cur.copy(f"COPY {table} ({col_sql}) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(tuple(row[c] for c in cols))


def run_pg_etl(ds: SyntheticDataset, settings: Settings) -> dict:
    """Load Bronze raw data, run Silver deduplication/Entity Resolution, build Gold tables."""
    with psycopg.connect(settings.postgres_dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(BRONZE_DDL)

            _insert_rows(cur, "bronze.raw_mes_lines", ds.production_lines)
            _insert_rows(cur, "bronze.raw_mes_machines", ds.machines)
            _insert_rows(cur, "bronze.raw_mes_machine_parts", ds.machine_part_maps)
            _insert_rows(cur, "bronze.raw_mes_fixture_slots", ds.fixture_slots)
            _insert_rows(cur, "bronze.raw_mes_placement_heads", ds.placement_heads)
            _insert_rows(cur, "bronze.raw_scada_alarm_codes", ds.alarm_codes)
            _insert_rows(cur, "bronze.raw_qms_failure_modes", ds.failure_modes)
            _insert_rows(cur, "bronze.raw_qms_alarm_failure_map", ds.alarm_failure_maps)
            _insert_rows(cur, "bronze.raw_erp_parts", ds.parts)
            _insert_rows(cur, "bronze.raw_mes_part_aliases", ds.part_aliases)
            _insert_rows(cur, "bronze.raw_erp_bom", ds.bom_edges)
            _insert_rows(cur, "bronze.raw_erp_substitutes", ds.part_substitutes)
            _insert_rows(cur, "bronze.raw_wms_material_lots", ds.material_lots)
            _insert_rows(cur, "bronze.raw_qms_suspected_lot_causes", ds.suspected_lot_causes)
            _insert_rows(cur, "bronze.raw_mes_work_orders", ds.raw_work_orders)
            _insert_rows(cur, "bronze.raw_mes_lot_consumption", ds.raw_lot_consumption)
            _insert_rows(cur, "bronze.raw_mes_production_logs", ds.raw_production_logs)
            _insert_rows(cur, "bronze.raw_scada_equipment_events", ds.raw_equipment_events)
            _copy_rows(cur, "bronze.raw_mes_unit_sn", ds.raw_unit_sns)
            _copy_rows(cur, "bronze.raw_mes_unit_process_events", ds.raw_unit_process_events)

            cur.execute(SILVER_AND_GOLD_SQL)

            # Collect ETL & governance verification stats
            stats: dict = {}
            cur.execute("SELECT COUNT(*) FROM bronze.raw_mes_work_orders")
            stats["bronze_work_orders"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM gold.dim_work_order")
            stats["gold_work_orders"] = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM silver.work_orders_clean "
                "WHERE raw_product_code <> product_part_id"
            )
            stats["resolved_wo_legacy_codes"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM bronze.raw_scada_equipment_events")
            stats["bronze_equipment_events"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM silver.equipment_events_clean")
            stats["silver_equipment_events"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM gold.dim_unit_sn")
            stats["gold_unit_sns"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM gold.fact_unit_process_events")
            stats["gold_unit_process_events"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM gold.dim_fixture_slot")
            stats["gold_fixture_slots"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM gold.dim_placement_head")
            stats["gold_placement_heads"] = cur.fetchone()[0]

            # Metric pitfall proof: Naive FPY vs Governed MP FPY on SMT-L01
            cur.execute(
                "SELECT ROUND(SUM(first_pass_qty)::numeric / NULLIF(SUM(input_qty), 0), 4) "
                "FROM gold.fact_production_daily WHERE line_id = 'SMT-L01'"
            )
            stats["smt_fpy_naive_unfiltered"] = float(cur.fetchone()[0])
            cur.execute(
                "SELECT ROUND(SUM(first_pass_qty)::numeric / NULLIF(SUM(input_qty), 0), 4) "
                "FROM gold.fact_production_daily "
                "WHERE line_id = 'SMT-L01' AND order_type = 'MP' AND is_rework = FALSE"
            )
            stats["smt_fpy_governed_mp"] = float(cur.fetchone()[0])

        conn.commit()
    return stats
