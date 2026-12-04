"""Data Quality Contract Gate for PostgreSQL Silver/Gold layers (v2.0).

Blocks garbage-in-garbage-out decisions by verifying warehouse completeness,
SN/WorkOrder referential integrity, entity-resolution coverage, and mandatory
4M1E attribution columns before trusting governed metrics or statistical root cause.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings


def evaluate_quality_metrics(
    raw_metrics: dict[str, Any],
    scope: str = "all",
) -> dict[str, Any]:
    """Pure-Python deterministic Data Quality contract evaluator (offline-testable)."""
    checks: list[dict[str, Any]] = []

    def _add_check(
        rule_id: str,
        name: str,
        observed: Any,
        threshold: str,
        status: str,
        detail: str,
        rule_scope: str,
    ) -> None:
        if scope != "all" and rule_scope != scope:
            return
        checks.append(
            {
                "rule_id": rule_id,
                "name": name,
                "scope": rule_scope,
                "observed": observed,
                "threshold": threshold,
                "status": status,
                "detail": detail,
            }
        )

    unit_sn_count = int(raw_metrics.get("unit_sn_count", 0))
    _add_check(
        "DQ-01",
        "UnitSN 样本量充分性",
        unit_sn_count,
        ">= 1000",
        "PASS" if unit_sn_count >= 1000 else ("WARN" if unit_sn_count > 0 else "FAIL"),
        f"gold.dim_unit_sn 当前共 {unit_sn_count} 条单机记录",
        "unit_sn",
    )

    event_count = int(raw_metrics.get("unit_event_count", 0))
    _add_check(
        "DQ-02",
        "单机过站事件流完整性",
        event_count,
        ">= 2000",
        "PASS" if event_count >= 2000 else ("WARN" if event_count > 0 else "FAIL"),
        f"gold.fact_unit_process_events 当前共 {event_count} 条过站事件",
        "unit_sn",
    )

    orphan_wo_rate = float(raw_metrics.get("orphan_sn_wo_rate", 0.0))
    _add_check(
        "DQ-03",
        "UnitSN -> WorkOrder 外键孤儿率",
        round(orphan_wo_rate, 6),
        "== 0.0",
        "PASS" if orphan_wo_rate == 0.0 else ("WARN" if orphan_wo_rate <= 0.005 else "FAIL"),
        "校验所有单机 SN 均可关联到有效主工单",
        "lineage",
    )

    orphan_event_sn_rate = float(raw_metrics.get("orphan_event_sn_rate", 0.0))
    _add_check(
        "DQ-04",
        "过站事件 -> UnitSN 断链率",
        round(orphan_event_sn_rate, 6),
        "== 0.0",
        "PASS" if orphan_event_sn_rate == 0.0 else ("WARN" if orphan_event_sn_rate <= 0.005 else "FAIL"),
        "校验所有过站事件均存在对应单机基因主档",
        "lineage",
    )

    part_resolution_rate = float(raw_metrics.get("part_resolution_rate", 1.0))
    _add_check(
        "DQ-05",
        "主数据黄金料号消歧覆盖率",
        round(part_resolution_rate, 6),
        ">= 0.999",
        "PASS" if part_resolution_rate >= 0.999 else ("WARN" if part_resolution_rate >= 0.98 else "FAIL"),
        "校验 Silver 清洗层老 MES/ERP 料号已全部对齐至 gold.dim_part_master",
        "metrics",
    )

    fct_null_fixture_rate = float(raw_metrics.get("fct_null_fixture_rate", 0.0))
    _add_check(
        "DQ-06",
        "FCT 过站治具编号（fixture_id）空值率",
        round(fct_null_fixture_rate, 6),
        "== 0.0",
        "PASS" if fct_null_fixture_rate == 0.0 else ("WARN" if fct_null_fixture_rate <= 0.01 else "FAIL"),
        "4M1E 测量系统归因强制要求 FCT 过站记录携带有效治具槽位号",
        "unit_sn",
    )

    null_lot_rate = float(raw_metrics.get("null_lot_rate", 0.0))
    _add_check(
        "DQ-07",
        "过站记录来料批次（pmic_lot_id）空值率",
        round(null_lot_rate, 6),
        "== 0.0",
        "PASS" if null_lot_rate == 0.0 else ("WARN" if null_lot_rate <= 0.01 else "FAIL"),
        "4M1E 物料维度归因强制要求过站记录携带有效 PMIC 来料批次号",
        "unit_sn",
    )

    duplicate_wo_count = int(raw_metrics.get("duplicate_wo_count", 0))
    _add_check(
        "DQ-08",
        "工单主表主键唯一性（去重校验）",
        duplicate_wo_count,
        "== 0",
        "PASS" if duplicate_wo_count == 0 else "FAIL",
        "校验 Bronze 重复行已在 Silver/Gold 彻底去重，避免 FPY/交付汇总翻倍",
        "metrics",
    )

    prebaked_cause_count = int(raw_metrics.get("prebaked_cause_count", 0))
    _add_check(
        "DQ-09",
        "无静态预埋归因作弊校验",
        prebaked_cause_count,
        "== 0 (seed baseline)",
        "PASS" if prebaked_cause_count == 0 else "WARN",
        "确认当前未依赖初始化静态预埋的 SUSPECTED_CAUSE_OF 捷径边",
        "lineage",
    )

    statuses = [c["status"] for c in checks]
    if "FAIL" in statuses:
        overall = "FAIL"
    elif "WARN" in statuses:
        overall = "WARN"
    else:
        overall = "PASS"

    blocking_issues = [
        f"{c['rule_id']} {c['name']}: observed={c['observed']} (threshold {c['threshold']})"
        for c in checks
        if c["status"] == "FAIL"
    ]

    return {
        "overall_status": overall,
        "scope": scope,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["status"] == "PASS"),
        "warning_checks": sum(1 for c in checks if c["status"] == "WARN"),
        "failed_checks": sum(1 for c in checks if c["status"] == "FAIL"),
        "blocking_issues": blocking_issues,
        "checks": checks,
    }


def run_data_quality_checks(settings: Settings, scope: str = "all") -> dict[str, Any]:
    """Execute live PostgreSQL Data Quality Contract checks across Gold/Silver tables."""
    normalized_scope = (scope or "all").strip().lower()
    if normalized_scope not in {"all", "unit_sn", "metrics", "lineage"}:
        return {"error": f"Invalid scope '{scope}'. Allowed: all | unit_sn | metrics | lineage"}

    metrics: dict[str, Any] = {}
    with psycopg.connect(settings.postgres_dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*)::int AS cnt FROM gold.dim_unit_sn")
            metrics["unit_sn_count"] = cur.fetchone()["cnt"]

            cur.execute("SELECT COUNT(*)::int AS cnt FROM gold.fact_unit_process_events")
            metrics["unit_event_count"] = cur.fetchone()["cnt"]

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(CASE WHEN w.work_order_id IS NULL THEN 1 ELSE 0 END)::float
                    / NULLIF(COUNT(*), 0),
                    0.0
                ) AS rate
                FROM gold.dim_unit_sn u
                LEFT JOIN gold.dim_work_order w ON u.work_order_id = w.work_order_id
                """
            )
            metrics["orphan_sn_wo_rate"] = float(cur.fetchone()["rate"] or 0.0)

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(CASE WHEN u.unit_sn IS NULL THEN 1 ELSE 0 END)::float
                    / NULLIF(COUNT(*), 0),
                    0.0
                ) AS rate
                FROM gold.fact_unit_process_events e
                LEFT JOIN gold.dim_unit_sn u ON e.unit_sn = u.unit_sn
                """
            )
            metrics["orphan_event_sn_rate"] = float(cur.fetchone()["rate"] or 0.0)

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(CASE WHEN p.part_id IS NOT NULL THEN 1 ELSE 0 END)::float
                    / NULLIF(COUNT(*), 0),
                    1.0
                ) AS rate
                FROM gold.dim_unit_sn u
                LEFT JOIN gold.dim_part_master p ON u.product_part_id = p.part_id
                """
            )
            metrics["part_resolution_rate"] = float(cur.fetchone()["rate"] or 1.0)

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(CASE WHEN fixture_id IS NULL OR TRIM(fixture_id) = '' THEN 1 ELSE 0 END)::float
                    / NULLIF(COUNT(*), 0),
                    0.0
                ) AS rate
                FROM gold.fact_unit_process_events
                WHERE station_type = 'FCT'
                """
            )
            metrics["fct_null_fixture_rate"] = float(cur.fetchone()["rate"] or 0.0)

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(CASE WHEN pmic_lot_id IS NULL OR TRIM(pmic_lot_id) = '' THEN 1 ELSE 0 END)::float
                    / NULLIF(COUNT(*), 0),
                    0.0
                ) AS rate
                FROM gold.fact_unit_process_events
                """
            )
            metrics["null_lot_rate"] = float(cur.fetchone()["rate"] or 0.0)

            cur.execute(
                """
                SELECT COALESCE(COUNT(*) - COUNT(DISTINCT work_order_id), 0)::int AS dupes
                FROM gold.dim_work_order
                """
            )
            metrics["duplicate_wo_count"] = cur.fetchone()["dupes"]

            cur.execute("SELECT COUNT(*)::int AS cnt FROM gold.fact_suspected_lot_cause")
            metrics["prebaked_cause_count"] = cur.fetchone()["cnt"]

    return evaluate_quality_metrics(metrics, scope=normalized_scope)
