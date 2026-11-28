"""PostgreSQL governed metric compiler, entity resolver, trace logger, and safe raw SQL runner."""

from __future__ import annotations

import json
import re
from typing import Any

import psycopg
import sqlglot
from psycopg.rows import dict_row
from sqlglot import exp

from dataagent_ontology.config import Settings
from dataagent_ontology.ontology_loader import OntologyRegistry

_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FORBIDDEN_SQL_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.TruncateTable,
    exp.Command,
    exp.Into,
)
_FORBIDDEN_PG_FUNCS = frozenset(
    {
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "lo_import",
        "lo_export",
        "dblink",
    }
)


def validate_readonly_select_sql(sql: str) -> str:
    """Validate SQL via sqlglot AST: strictly single read-only SELECT without dangerous PG functions."""
    parsed = sqlglot.parse(sql, read="postgres")
    if len(parsed) != 1 or parsed[0] is None:
        raise ValueError("Only a single SELECT statement is permitted.")
    tree = parsed[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise ValueError(f"Only read-only SELECT queries are allowed, got: {type(tree).__name__}")
    for forbidden in _FORBIDDEN_SQL_NODES:
        if tree.find(forbidden) is not None:
            raise ValueError(f"Forbidden SQL operation detected: {forbidden.__name__}")
    for fn in tree.find_all(exp.Anonymous):
        if fn.name.lower() in _FORBIDDEN_PG_FUNCS:
            raise ValueError(f"Forbidden PostgreSQL function detected: {fn.name}")
    for fn in tree.find_all(exp.Func):
        if fn.sql_name().lower() in _FORBIDDEN_PG_FUNCS:
            raise ValueError(f"Forbidden PostgreSQL function detected: {fn.sql_name()}")
    return tree.sql(dialect="postgres")


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {}
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                item[k] = v.isoformat()
            elif hasattr(v, "__float__") and not isinstance(v, (int, float, bool)):
                item[k] = float(v)
            else:
                item[k] = v
        out.append(item)
    return out


class PostgresKnowledgeStore:
    """Executes YAML-governed metrics and master-data resolution against PostgreSQL."""

    def __init__(self, settings: Settings, ontology: OntologyRegistry) -> None:
        self.settings = settings
        self.ontology = ontology

    def resolve_entity(self, query_text: str) -> dict[str, Any]:
        """Resolve legacy MES/ERP part codes, aliases, machine/line/lot/alarm IDs or names."""
        q = query_text.strip()
        q_upper = q.upper()
        q_like = f"%{q}%"

        matches: dict[str, list[dict[str, Any]]] = {
            "parts": [],
            "machines": [],
            "lines": [],
            "material_lots": [],
            "work_orders": [],
            "alarms": [],
            "failure_modes": [],
        }

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                # 1. Exact or fuzzy Part lookup including legacy_code alias resolution!
                cur.execute(
                    """
                    SELECT DISTINCT
                        p.part_id,
                        p.part_name,
                        p.part_level,
                        p.category,
                        p.legacy_codes,
                        p.is_critical,
                        m.raw_code AS matched_alias,
                        m.source_system
                    FROM gold.dim_part_master p
                    LEFT JOIN silver.part_code_mapping m
                      ON p.part_id = m.golden_part_id
                    WHERE UPPER(p.part_id) = %s
                       OR UPPER(m.raw_code) = %s
                       OR p.part_id ILIKE %s
                       OR p.part_name ILIKE %s
                       OR m.raw_code ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_upper, q_like, q_like, q_like),
                )
                matches["parts"] = _serialize_rows(cur.fetchall())

                # 2. Machines
                cur.execute(
                    """
                    SELECT machine_id, machine_name, machine_type, line_id, vendor, status
                    FROM gold.dim_machine
                    WHERE UPPER(machine_id) = %s OR machine_id ILIKE %s OR machine_name ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like, q_like),
                )
                matches["machines"] = _serialize_rows(cur.fetchall())

                # 3. Production lines
                cur.execute(
                    """
                    SELECT line_id, line_name, workshop, status
                    FROM gold.dim_production_line
                    WHERE UPPER(line_id) = %s OR line_id ILIKE %s OR line_name ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like, q_like),
                )
                matches["lines"] = _serialize_rows(cur.fetchall())

                # 4. Material lots
                cur.execute(
                    """
                    SELECT lot_id, part_id, supplier_id, supplier_name, received_date, iqc_status, qty_received
                    FROM gold.dim_material_lot
                    WHERE UPPER(lot_id) = %s OR lot_id ILIKE %s OR supplier_name ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like, q_like),
                )
                matches["material_lots"] = _serialize_rows(cur.fetchall())

                # 5. Work orders
                cur.execute(
                    """
                    SELECT work_order_id, product_part_id, order_type, planned_qty, completed_qty, status, line_id, due_date
                    FROM gold.dim_work_order
                    WHERE UPPER(work_order_id) = %s OR work_order_id ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like),
                )
                matches["work_orders"] = _serialize_rows(cur.fetchall())

                # 6. Alarms
                cur.execute(
                    """
                    SELECT alarm_code, alarm_name, severity, machine_type, description
                    FROM gold.dim_alarm_code
                    WHERE UPPER(alarm_code) = %s OR alarm_code ILIKE %s OR alarm_name ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like, q_like),
                )
                matches["alarms"] = _serialize_rows(cur.fetchall())

                # 7. Failure modes
                cur.execute(
                    """
                    SELECT failure_mode_id, failure_name, category, typical_root_cause
                    FROM gold.dim_failure_mode
                    WHERE UPPER(failure_mode_id) = %s OR failure_name ILIKE %s
                    LIMIT 10
                    """,
                    (q_upper, q_like),
                )
                matches["failure_modes"] = _serialize_rows(cur.fetchall())

        non_empty = {k: v for k, v in matches.items() if v}
        return {
            "query": query_text,
            "matched_entities": non_empty,
            "total_matches": sum(len(v) for v in non_empty.values()),
        }

    def resolve_part_id(self, raw_or_golden_code: str) -> tuple[str, str | None]:
        """Resolve a possibly legacy part code into its golden part_id."""
        code_upper = raw_or_golden_code.strip().upper()
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT golden_part_id, source_system
                    FROM silver.part_code_mapping
                    WHERE UPPER(raw_code) = %s
                    LIMIT 1
                    """,
                    (code_upper,),
                )
                row = cur.fetchone()
        if row:
            return row["golden_part_id"], row["source_system"]
        return code_upper, None

    def query_metric(
        self,
        metric_name: str,
        group_by: list[str] | None = None,
        filters: dict[str, Any] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Compile and run a YAML-governed metric SQL query with sqlglot AST verification."""
        if metric_name not in self.ontology.metrics:
            return {
                "error": f"Unknown metric '{metric_name}'. Allowed metrics: {list(self.ontology.metrics)}"
            }

        mdef = self.ontology.metrics[metric_name]
        allowed_dims = set(mdef.allowed_dimensions)
        group_cols = group_by or []

        for col in group_cols:
            if col not in allowed_dims or not _SAFE_IDENT_RE.match(col):
                return {
                    "error": f"Dimension '{col}' is not allowed for metric '{metric_name}'. "
                    f"Allowed: {sorted(allowed_dims)}"
                }

        where_clauses = list(mdef.mandatory_filters)
        params: list[Any] = []
        resolved_notes: list[str] = []

        if filters:
            for k, v in filters.items():
                if k not in allowed_dims or not _SAFE_IDENT_RE.match(k):
                    return {
                        "error": f"Filter field '{k}' is not allowed for metric '{metric_name}'. "
                        f"Allowed: {sorted(allowed_dims)}"
                    }
                val = v
                # Auto-resolve legacy part codes if filtering by product_part_id!
                if k == "product_part_id" and isinstance(v, str):
                    golden, src = self.resolve_part_id(v)
                    if golden != v.strip().upper():
                        resolved_notes.append(f"Auto-resolved legacy part code '{v}' -> '{golden}' ({src})")
                    val = golden
                where_clauses.append(f"{k} = %s")
                params.append(val)

        if date_from:
            if not _ISO_DATE_RE.match(date_from):
                return {"error": f"Invalid date_from '{date_from}'. Expected YYYY-MM-DD format."}
            where_clauses.append("prod_date >= %s")
            params.append(date_from)
        if date_to:
            if not _ISO_DATE_RE.match(date_to):
                return {"error": f"Invalid date_to '{date_to}'. Expected YYYY-MM-DD format."}
            where_clauses.append("prod_date <= %s")
            params.append(date_to)

        select_parts = list(group_cols) + [f"{mdef.sql_expression} AS {metric_name}"]
        if metric_name == "first_pass_yield":
            select_parts.extend(["SUM(input_qty)::int AS total_input_qty", "SUM(first_pass_qty)::int AS total_first_pass_qty"])
        elif metric_name == "unplanned_downtime_hours":
            select_parts.append("SUM(unplanned_fault_count)::int AS total_fault_count")
        elif metric_name == "mtbf":
            select_parts.extend(
                [
                    "ROUND(SUM(operating_hours)::numeric, 2) AS total_operating_hours",
                    "SUM(unplanned_fault_count)::int AS total_fault_count",
                ]
            )

        sql = f"SELECT {', '.join(select_parts)} FROM {mdef.source_table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        if group_cols:
            sql += " GROUP BY " + ", ".join(group_cols)
            sql += " ORDER BY " + ", ".join(group_cols)
        sql += f" LIMIT {min(max(limit, 1), 200)}"

        # Verify compiled SQL with sqlglot AST (substitute %s with dummy literal for parsing)
        ast_check_sql = sql.replace("%s", "'__PARAM__'")
        validate_readonly_select_sql(ast_check_sql)

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = _serialize_rows(cur.fetchall())

        return {
            "metric": metric_name,
            "display_name": mdef.display_name,
            "unit": mdef.unit,
            "mandatory_filters_applied": mdef.mandatory_filters,
            "pitfall_note": mdef.pitfall_note,
            "entity_resolution_notes": resolved_notes,
            "compiled_sql": sql,
            "rows": rows,
        }

    def get_lot_yield_comparison(self, part_id: str) -> list[dict[str, Any]]:
        """Compare governed MP FPY across MaterialLots of the same Part to spot bad lots."""
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        u.lot_id,
                        l.supplier_name,
                        l.iqc_status,
                        COUNT(DISTINCT u.work_order_id)::int AS work_order_count,
                        SUM(p.input_qty)::int                AS mp_input_qty,
                        SUM(p.first_pass_qty)::int           AS mp_first_pass_qty,
                        ROUND(SUM(p.first_pass_qty)::numeric / NULLIF(SUM(p.input_qty), 0), 4) AS mp_fpy
                    FROM gold.fact_lot_usage u
                    JOIN gold.dim_material_lot l ON u.lot_id = l.lot_id
                    JOIN gold.fact_production_daily p
                      ON u.work_order_id = p.work_order_id
                     AND p.order_type = 'MP'
                     AND p.is_rework = FALSE
                    WHERE u.part_id = %s
                    GROUP BY u.lot_id, l.supplier_name, l.iqc_status
                    ORDER BY mp_fpy ASC NULLS LAST
                    """,
                    (part_id,),
                )
                return _serialize_rows(cur.fetchall())

    def query_equipment_spec(
        self,
        machine_id: str | None = None,
        param_name: str | None = None,
        alarm_code: str | None = None,
    ) -> dict[str, Any]:
        """Query structured OEM equipment operating ranges, alarm thresholds, and spare parts."""
        clauses: list[str] = []
        params: list[Any] = []
        if machine_id:
            clauses.append("UPPER(machine_id) = UPPER(%s)")
            params.append(machine_id.strip())
        if param_name:
            clauses.append("LOWER(param_name) = LOWER(%s)")
            params.append(param_name.strip())
        if alarm_code:
            clauses.append("UPPER(alarm_code) = UPPER(%s)")
            params.append(alarm_code.strip())
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT spec_id, machine_id, param_name, display_name, unit,
                           normal_min, normal_max, alarm_low, alarm_high,
                           alarm_code, spare_part_code, spare_part_name, source_doc_id
                    FROM gold.dim_equipment_spec
                    {where_sql}
                    ORDER BY machine_id, param_name
                    """,
                    params,
                )
                rows = _serialize_rows(cur.fetchall())
        return {
            "filter": {"machine_id": machine_id, "param_name": param_name, "alarm_code": alarm_code},
            "count": len(rows),
            "specs": rows,
        }

    def list_knowledge_documents(self, doc_type: str | None = None) -> list[dict[str, Any]]:
        """List ingested multi-format knowledge documents (SOP, manuals, datasheets, shift logs)."""
        where_sql = "WHERE doc_type = %s" if doc_type else ""
        params = [doc_type.strip().upper()] if doc_type else []
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT doc_id, title, doc_type, version, source_format, summary,
                           linked_machines, linked_parts, linked_alarms, linked_failure_modes
                    FROM gold.dim_sop_document
                    {where_sql}
                    ORDER BY doc_type, doc_id
                    """,
                    params,
                )
                return _serialize_rows(cur.fetchall())

    def query_realtime_telemetry(
        self,
        machine_id: str | None = None,
        param_name: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Query latest 1-minute streaming telemetry windows and real-time threshold alerts."""
        w_clauses: list[str] = []
        w_params: list[Any] = []
        a_clauses: list[str] = []
        a_params: list[Any] = []

        if machine_id:
            w_clauses.append("UPPER(machine_id) = UPPER(%s)")
            w_params.append(machine_id.strip())
            a_clauses.append("UPPER(machine_id) = UPPER(%s)")
            a_params.append(machine_id.strip())
        if param_name:
            w_clauses.append("LOWER(param_name) = LOWER(%s)")
            w_params.append(param_name.strip())
            a_clauses.append("LOWER(param_name) = LOWER(%s)")
            a_params.append(param_name.strip())

        w_where = ("WHERE " + " AND ".join(w_clauses)) if w_clauses else ""
        a_where = ("WHERE " + " AND ".join(a_clauses)) if a_clauses else ""
        w_params.append(limit)
        a_params.append(limit)

        try:
            with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        SELECT window_start, window_end, machine_id, param_name, unit,
                               sample_count, avg_val, min_val, max_val, breach_count, updated_at
                        FROM gold.fact_iot_window_1m
                        {w_where}
                        ORDER BY window_start DESC, machine_id ASC, param_name ASC
                        LIMIT %s
                        """,
                        w_params,
                    )
                    windows = _serialize_rows(cur.fetchall())

                    cur.execute(
                        f"""
                        SELECT alert_id, event_time, machine_id, line_id, param_name,
                               observed_value, threshold_value, unit, alarm_code,
                               severity, spare_part_code, source_doc_id, status
                        FROM gold.fact_realtime_alerts
                        {a_where}
                        ORDER BY event_time DESC
                        LIMIT %s
                        """,
                        a_params,
                    )
                    alerts = _serialize_rows(cur.fetchall())
        except psycopg.errors.UndefinedTable:
            return {
                "filter": {"machine_id": machine_id, "param_name": param_name},
                "windows": [],
                "alerts": [],
                "note": "尚未运行实时遥测流写入，请先执行 `dao stream-sim` 或在工作台触发实时流仿真。",
            }

        return {
            "filter": {"machine_id": machine_id, "param_name": param_name},
            "window_count": len(windows),
            "alert_count": len(alerts),
            "windows": windows,
            "alerts": alerts,
        }

    def execute_readonly_raw_sql(self, sql: str) -> dict[str, Any]:
        """Execute a strictly read-only SELECT query with 5s timeout (Baseline Text2SQL eval only)."""
        safe_sql = validate_readonly_select_sql(sql)
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '5000ms'")
                cur.execute(safe_sql)
                rows = _serialize_rows(cur.fetchmany(100))
        return {"sql": safe_sql, "row_count": len(rows), "rows": rows}

    def log_trace(
        self,
        session_id: str,
        question: str,
        agent_mode: str,
        tool_calls: list[dict[str, Any]],
        final_answer: str,
        latency_ms: int,
    ) -> None:
        """Persist interaction trace into audit.interaction_trace."""
        with psycopg.connect(self.settings.postgres_dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit.interaction_trace
                        (session_id, question, agent_mode, tool_calls_json, final_answer, latency_ms)
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    """,
                    (
                        session_id,
                        question,
                        agent_mode,
                        json.dumps(tool_calls, ensure_ascii=False, default=str),
                        final_answer,
                        latency_ms,
                    ),
                )
