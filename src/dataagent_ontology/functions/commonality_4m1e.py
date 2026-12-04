"""4M1E Unit-Level Statistical Commonality Attribution & SN Genealogy Engine (v2.0).

Zero external scientific-computing dependencies (pure Python stdlib `math`):
- Exact one-sided right-tailed Fisher's exact test via log-hypergeometric PMF + log-sum-exp
- Yates-corrected Pearson Chi-Square statistic (df=1)
- Relative Risk (Lift), Defect Rate Delta, Attributable Defect Share
- Anti-false-kill classifier distinguishing:
    * MATERIAL_KILLER         (e.g., oxidized PMIC MaterialLot across all fixtures)
    * FIXTURE_KILLER          (e.g., worn FCT probe slot causing false-fail while same lot passes elsewhere)
    * CAVITY_PROCESS_KILLER   (e.g., reflow thermal drift hitting 4-up panel edge Cavity #2)
    * PLACEMENT_HEAD_KILLER   (e.g., specific SMT nozzle/feeder head defect concentration)
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

import psycopg
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.data_quality import run_data_quality_checks

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 4M1E attribution dimensions mapped to gold.fact_unit_process_events columns
DIMENSIONS_4M1E: tuple[tuple[str, str, str], ...] = (
    ("Material", "pmic_lot_id", "来料批次 (MaterialLot)"),
    ("Measurement", "fixture_id", "测试治具槽位 (FixtureSlot)"),
    ("Method", "panel_cavity", "SMT 拼板穴位 (PanelCavity)"),
    ("Machine_Nozzle", "nozzle_id", "贴片吸嘴头 (PlacementHead)"),
    ("Machine_Feeder", "feeder_slot", "供料器站位 (FeederSlot)"),
    ("Man_Shift", "shift", "作业班次 (Shift)"),
)


def _log_comb(n: int, k: int) -> float:
    if k < 0 or k > n:
        return float("-inf")
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact_greater_pvalue(a: int, b: int, c: int, d: int) -> float:
    """Exact right-tailed Fisher's exact test p-value for a 2x2 contingency table.

    Tests H1: defect rate in group 1 (a / (a + b)) > defect rate in group 2 (c / (c + d)).
    Uses log-hypergeometric probabilities with log-sum-exp for overflow-free precision.
    """
    r1 = a + b
    r2 = c + d
    c1 = a + c
    n = r1 + r2
    if r1 <= 0 or r2 <= 0 or c1 <= 0 or (b + d) <= 0:
        return 1.0

    k_max = min(r1, c1)
    denom = _log_comb(n, c1)
    log_probs: list[float] = []
    for k in range(a, k_max + 1):
        lp = _log_comb(r1, k) + _log_comb(r2, c1 - k) - denom
        log_probs.append(lp)

    if not log_probs:
        return 1.0

    max_lp = max(log_probs)
    total = sum(math.exp(lp - max_lp) for lp in log_probs)
    log_p = max_lp + math.log(total)
    if log_p >= 0.0:
        return 1.0
    if log_p < -700.0:
        return 1e-300
    return min(1.0, math.exp(log_p))


def yates_chi2_stat(a: int, b: int, c: int, d: int) -> float:
    """Yates-corrected Pearson Chi-Square statistic (1 degree of freedom)."""
    n = a + b + c + d
    denom = (a + b) * (c + d) * (a + c) * (b + d)
    if n <= 0 or denom <= 0:
        return 0.0
    num = abs(a * d - b * c) - 0.5 * n
    if num <= 0.0:
        return 0.0
    return (n * num * num) / denom


def evaluate_4m1e_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure-Python 4M1E commonality attribution kernel over UnitSN station events.

    Accepts a list of event dicts containing:
      unit_sn, test_result ('PASS'|'FAIL'), pmic_lot_id, fixture_id, panel_cavity,
      nozzle_id, feeder_slot, shift, defect_code (optional), machine_id (optional).
    """
    total_events = len(events)
    if total_events == 0:
        return {
            "total_events": 0,
            "total_failed": 0,
            "overall_defect_rate": 0.0,
            "verdict_code": "NO_DATA",
            "verdict_summary": "当前过滤条件下无过站事件记录，无法执行 4M1E 归因分析。",
            "top_suspect": None,
            "dimension_summary": [],
            "ranked_factors": [],
            "anti_false_kill_check": {},
        }

    total_failed = sum(1 for e in events if str(e.get("test_result", "")).upper() == "FAIL")
    overall_defect_rate = total_failed / total_events

    if total_failed == 0:
        return {
            "total_events": total_events,
            "total_failed": 0,
            "overall_defect_rate": 0.0,
            "verdict_code": "HEALTHY_ZERO_DEFECT",
            "verdict_summary": f"当前切片共 {total_events} 条过站记录，不良数为 0，产线状态健康。",
            "top_suspect": None,
            "dimension_summary": [],
            "ranked_factors": [],
            "anti_false_kill_check": {},
        }

    ranked_factors: list[dict[str, Any]] = []
    dimension_summary: list[dict[str, Any]] = []

    for m4_axis, col_name, axis_label in DIMENSIONS_4M1E:
        grouped: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "fail": 0})
        valid_total = 0
        valid_fail = 0

        for ev in events:
            raw_val = ev.get(col_name)
            if raw_val is None or str(raw_val).strip() == "":
                continue
            val_str = f"CAVITY-{raw_val}" if col_name == "panel_cavity" else str(raw_val)
            is_fail = 1 if str(ev.get("test_result", "")).upper() == "FAIL" else 0
            grouped[val_str]["total"] += 1
            grouped[val_str]["fail"] += is_fail
            valid_total += 1
            valid_fail += is_fail

        distinct_levels = len(grouped)
        if distinct_levels < 2:
            only_val = next(iter(grouped.keys()), None)
            dimension_summary.append(
                {
                    "axis": m4_axis,
                    "column": col_name,
                    "label": axis_label,
                    "status": "SINGLE_LEVEL_CONSTANT" if distinct_levels == 1 else "NO_DATA",
                    "distinct_levels": distinct_levels,
                    "constant_value": only_val,
                    "top_factor": None,
                }
            )
            continue

        axis_candidates: list[dict[str, Any]] = []
        for val_str, cnt in grouped.items():
            a = cnt["fail"]
            b = cnt["total"] - a
            c = valid_fail - a
            d = (valid_total - cnt["total"]) - c
            if (a + b) <= 0 or (c + d) <= 0:
                continue

            rate_in = a / (a + b)
            rate_out = c / (c + d)
            delta = rate_in - rate_out
            rel_risk = rate_in / max(rate_out, 0.0005)
            p_val = fisher_exact_greater_pvalue(a, b, c, d)
            chi2 = yates_chi2_stat(a, b, c, d)
            excess_fails = max(0.0, a - (a + b) * rate_out)
            attrib_share = excess_fails / max(valid_fail, 1)
            neg_log10_p = min(300.0, -math.log10(max(p_val, 1e-300)))

            is_significant = (
                p_val < 0.01
                and delta >= 0.03
                and rel_risk >= 2.5
                and a >= 5
            )
            candidate = {
                "axis": m4_axis,
                "column": col_name,
                "axis_label": axis_label,
                "value": val_str,
                "total_qty": a + b,
                "fail_qty": a,
                "defect_rate": round(rate_in, 4),
                "rest_total_qty": c + d,
                "rest_fail_qty": c,
                "rest_defect_rate": round(rate_out, 4),
                "defect_rate_delta": round(delta, 4),
                "relative_risk": round(rel_risk, 2),
                "attributable_share": round(attrib_share, 4),
                "chi2_yates": round(chi2, 2),
                "p_value": float(f"{p_val:.3e}") if p_val < 1e-4 else round(p_val, 6),
                "neg_log10_p": round(neg_log10_p, 2),
                "is_significant": is_significant,
            }
            axis_candidates.append(candidate)

        axis_candidates.sort(
            key=lambda x: (x["is_significant"], x["neg_log10_p"], x["attributable_share"]),
            reverse=True,
        )
        top_for_axis = axis_candidates[0] if axis_candidates else None
        dimension_summary.append(
            {
                "axis": m4_axis,
                "column": col_name,
                "label": axis_label,
                "status": "SIGNIFICANT" if (top_for_axis and top_for_axis["is_significant"]) else "NOT_SIGNIFICANT",
                "distinct_levels": distinct_levels,
                "top_factor": top_for_axis,
                "all_levels": [
                    {
                        "value": x["value"],
                        "total_qty": x["total_qty"],
                        "fail_qty": x["fail_qty"],
                        "defect_rate": x["defect_rate"],
                        "p_value": x["p_value"],
                    }
                    for x in axis_candidates
                ],
            }
        )
        ranked_factors.extend(axis_candidates)

    ranked_factors.sort(
        key=lambda x: (x["is_significant"], x["neg_log10_p"], x["attributable_share"]),
        reverse=True,
    )
    significant_factors = [f for f in ranked_factors if f["is_significant"]]
    top_suspect = significant_factors[0] if significant_factors else None

    # Build anti-false-kill cross check between Material (lot) and Measurement (fixture)
    dim_by_axis = {d["axis"]: d for d in dimension_summary}
    mat_dim = dim_by_axis.get("Material")
    fix_dim = dim_by_axis.get("Measurement")

    material_sig = bool(mat_dim and mat_dim["status"] == "SIGNIFICANT")
    fixture_sig = bool(fix_dim and fix_dim["status"] == "SIGNIFICANT")

    verdict_code = "INCONCLUSIVE_OR_BASELINE"
    mapped_failure_mode: str | None = None
    recommended_action_type: str | None = None
    verdict_summary = "未在 4M1E 各维度发现统计学显著的单一聚集异常（p < 0.01 且风险倍数 >= 2.5）。"
    anti_false_kill_check = {
        "material_significant": material_sig,
        "fixture_significant": fixture_sig,
        "false_kill_trap_detected": False,
        "explanation": "未触发治具误杀告警。",
    }

    if top_suspect is not None:
        axis = top_suspect["axis"]
        val = top_suspect["value"]
        rate_pct = f"{top_suspect['defect_rate'] * 100:.2f}%"
        rest_pct = f"{top_suspect['rest_defect_rate'] * 100:.2f}%"

        if axis == "Measurement" and not material_sig:
            verdict_code = "FIXTURE_KILLER"
            mapped_failure_mode = "FM-FIXTURE-PROBE-WEAR"
            recommended_action_type = "disable_test_fixture"
            anti_false_kill_check = {
                "material_significant": False,
                "fixture_significant": True,
                "false_kill_trap_detected": True,
                "explanation": (
                    f"检测到典型测试治具误杀陷阱！异常高度集中于 {val}（不良率 {rate_pct} vs 其余槽位 {rest_pct}，"
                    f"p={top_suspect['p_value']}，风险倍数 {top_suspect['relative_risk']}x），"
                    "而同一批来料在其他治具槽位良率完全正常。严禁盲目隔离来料批次或全线停产！"
                ),
            }
            verdict_summary = (
                f"【测量系统/治具杀手】锁定异常治具槽位 {val}（不良率 {rate_pct} vs 其余槽位 {rest_pct}，"
                f"相对风险 {top_suspect['relative_risk']}x，Fisher p={top_suspect['p_value']}）。"
                "来料批次维度无统计学差异，避免错杀来料与停线；建议立即锁定下线该治具并复测该槽位不良 SN。"
            )
        elif axis == "Material":
            verdict_code = "MATERIAL_KILLER"
            mapped_failure_mode = "FM-PMIC-DEFECT"
            recommended_action_type = "quarantine_material_lot"
            anti_false_kill_check = {
                "material_significant": True,
                "fixture_significant": fixture_sig,
                "false_kill_trap_detected": False,
                "explanation": (
                    f"确认真来料批次异常：{val} 跨多个治具/穴位均呈现高不良率（{rate_pct} vs 其余批次 {rest_pct}，"
                    f"p={top_suspect['p_value']}），排除单治具误报干扰。"
                ),
            }
            verdict_summary = (
                f"【来料批次杀手】统计学锁定异常批次 {val}（不良率 {rate_pct} vs 对照批次 {rest_pct}，"
                f"相对风险 {top_suspect['relative_risk']}x，Fisher p={top_suspect['p_value']}，"
                f"解释 {top_suspect['attributable_share'] * 100:.1f}% 超额不良）。建议启动批次隔离、精准 SN 拦截并评估二供切料。"
            )
        elif axis == "Method":
            verdict_code = "CAVITY_PROCESS_KILLER"
            mapped_failure_mode = "FM-BGA-COLD-SOLDER"
            recommended_action_type = "create_maintenance_ticket"
            verdict_summary = (
                f"【工艺/拼板穴位杀手】异常高度聚集于四连拼板 {val}（不良率 {rate_pct} vs 其余穴位 {rest_pct}，"
                f"相对风险 {top_suspect['relative_risk']}x，Fisher p={top_suspect['p_value']}）。"
                "指向回流焊横向温场不均或钢网局部印刷偏移，建议核查炉温曲线与钢网并对该穴位在制 SN 执行 X-Ray 抽检。"
            )
        elif axis in ("Machine_Nozzle", "Machine_Feeder"):
            verdict_code = "PLACEMENT_HEAD_KILLER"
            mapped_failure_mode = "FM-PICK-THROW"
            recommended_action_type = "create_maintenance_ticket"
            verdict_summary = (
                f"【贴片吸嘴/供料头杀手】锁定异常贴片单元 {val}（不良率 {rate_pct} vs 其余单元 {rest_pct}，"
                f"相对风险 {top_suspect['relative_risk']}x，Fisher p={top_suspect['p_value']}）。建议停机清洗更换对应吸嘴/供料器。"
            )
        else:
            verdict_code = "SHIFT_OPERATION_ANOMALY"
            verdict_summary = (
                f"【班次/作业异常】锁定异常班次 {val}（不良率 {rate_pct} vs 其余班次 {rest_pct}，"
                f"p={top_suspect['p_value']}），建议核查换班交接记录与参数设定。"
            )

    return {
        "total_events": total_events,
        "total_failed": total_failed,
        "overall_defect_rate": round(overall_defect_rate, 4),
        "verdict_code": verdict_code,
        "mapped_failure_mode_id": mapped_failure_mode,
        "recommended_action_type": recommended_action_type,
        "verdict_summary": verdict_summary,
        "top_suspect": top_suspect,
        "anti_false_kill_check": anti_false_kill_check,
        "dimension_summary": dimension_summary,
        "ranked_factors": ranked_factors[:10],
    }


def run_4m1e_commonality(
    settings: Settings,
    line_id: str | None = None,
    work_order_id: str | None = None,
    station_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    shift: str | None = None,
    defect_code: str | None = None,
    sn_sample_limit: int = 25,
    include_dq_gate: bool = True,
) -> dict[str, Any]:
    """Query gold.fact_unit_process_events, verify Data Quality, and run 4M1E statistical attribution."""
    clauses: list[str] = []
    params: list[Any] = []

    if line_id:
        clauses.append("UPPER(line_id) = UPPER(%s)")
        params.append(line_id.strip())
    if work_order_id:
        clauses.append("UPPER(work_order_id) = UPPER(%s)")
        params.append(work_order_id.strip())
    if station_type:
        clauses.append("UPPER(station_type) = UPPER(%s)")
        params.append(station_type.strip())
    if shift:
        clauses.append("UPPER(shift) = UPPER(%s)")
        params.append(shift.strip())
    if defect_code:
        # Keep PASS control events in the slice while isolating target defect_code among FAILs
        clauses.append("(test_result = 'PASS' OR UPPER(defect_code) = UPPER(%s))")
        params.append(defect_code.strip())
    if date_from:
        if not _ISO_DATE_RE.match(date_from):
            return {"error": f"Invalid date_from '{date_from}'. Expected YYYY-MM-DD."}
        clauses.append("prod_date >= %s")
        params.append(date_from)
    if date_to:
        if not _ISO_DATE_RE.match(date_to):
            return {"error": f"Invalid date_to '{date_to}'. Expected YYYY-MM-DD."}
        clauses.append("prod_date <= %s")
        params.append(date_to)

    # Default to inspection stations (FCT/AOI) when station_type not explicitly provided
    if not station_type:
        clauses.append("station_type IN ('FCT', 'AOI')")

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    dq_report = run_data_quality_checks(settings, scope="unit_sn") if include_dq_gate else None

    with psycopg.connect(settings.postgres_dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    event_id, unit_sn, work_order_id, product_part_id, line_id, machine_id,
                    station_type, prod_date, shift, panel_id, panel_cavity,
                    pmic_lot_id, nozzle_id, feeder_slot, fixture_id,
                    measured_param, measured_value, test_result, defect_code
                FROM gold.fact_unit_process_events
                {where_sql}
                """,
                params,
            )
            events = [dict(r) for r in cur.fetchall()]

            result = evaluate_4m1e_events(events)

            # Enrich with precise SN containment list & equipment context for the top suspect
            top = result.get("top_suspect")
            containment: dict[str, Any] = {
                "culprit_dimension": None,
                "culprit_value": None,
                "failed_sn_count": 0,
                "at_risk_passed_sn_count": 0,
                "total_exposed_sn_count": 0,
                "sample_failed_sns": [],
                "sample_at_risk_passed_sns": [],
            }
            if top:
                col = top["column"]
                raw_val = top["value"]
                match_val: Any = int(raw_val.replace("CAVITY-", "")) if col == "panel_cavity" else raw_val
                failed_sns = sorted(
                    {
                        e["unit_sn"]
                        for e in events
                        if e.get(col) == match_val and e.get("test_result") == "FAIL"
                    }
                )
                at_risk_passed = sorted(
                    {
                        e["unit_sn"]
                        for e in events
                        if e.get(col) == match_val and e.get("test_result") == "PASS"
                    }
                )
                containment = {
                    "culprit_dimension": top["axis"],
                    "culprit_value": raw_val,
                    "failed_sn_count": len(failed_sns),
                    "at_risk_passed_sn_count": len(at_risk_passed),
                    "total_exposed_sn_count": len(failed_sns) + len(at_risk_passed),
                    "sample_failed_sns": failed_sns[:sn_sample_limit],
                    "sample_at_risk_passed_sns": at_risk_passed[:sn_sample_limit],
                }

                # Enrich fixture probe wear metadata if Measurement killer
                if col == "fixture_id":
                    cur.execute(
                        """
                        SELECT fixture_id, fixture_name, machine_id, slot_no, probe_cycle_count, status
                        FROM gold.dim_fixture_slot
                        WHERE fixture_id = %s
                        """,
                        (raw_val,),
                    )
                    fmeta = cur.fetchone()
                    if fmeta:
                        result["fixture_diagnostics"] = dict(fmeta)

                # Enrich MaterialLot supplier metadata if Material killer
                if col == "pmic_lot_id":
                    cur.execute(
                        """
                        SELECT lot_id, part_id, supplier_id, supplier_name, received_date, iqc_status, qty_received
                        FROM gold.dim_material_lot
                        WHERE lot_id = %s
                        """,
                        (raw_val,),
                    )
                    lmeta = cur.fetchone()
                    if lmeta:
                        lmeta_dict = dict(lmeta)
                        if hasattr(lmeta_dict.get("received_date"), "isoformat"):
                            lmeta_dict["received_date"] = lmeta_dict["received_date"].isoformat()
                        result["material_lot_diagnostics"] = lmeta_dict

    result["filter"] = {
        "line_id": line_id,
        "work_order_id": work_order_id,
        "station_type": station_type or "FCT+AOI",
        "date_from": date_from,
        "date_to": date_to,
        "shift": shift,
        "defect_code": defect_code,
    }
    result["sn_containment"] = containment
    if dq_report is not None:
        result["data_quality_gate"] = {
            "overall_status": dq_report["overall_status"],
            "passed_checks": dq_report["passed_checks"],
            "total_checks": dq_report["total_checks"],
            "blocking_issues": dq_report["blocking_issues"],
        }
    return result


def trace_unit_sn_genealogy(
    settings: Settings,
    unit_sn: str | None = None,
    panel_id: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    """Trace complete temporal station genealogy of a single UnitSN or 4-up Panel."""
    if not unit_sn and not panel_id:
        return {"error": "Provide either unit_sn or panel_id."}

    capped_limit = min(max(int(limit), 1), 200)
    with psycopg.connect(settings.postgres_dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            if unit_sn:
                cur.execute(
                    "SELECT * FROM gold.dim_unit_sn WHERE UPPER(unit_sn) = UPPER(%s)",
                    (unit_sn.strip(),),
                )
                units = [dict(r) for r in cur.fetchall()]
                cur.execute(
                    """
                    SELECT event_id, unit_sn, work_order_id, product_part_id, line_id, machine_id,
                           station_type, prod_date, shift, event_time, panel_id, panel_cavity,
                           pmic_lot_id, nozzle_id, feeder_slot, fixture_id,
                           measured_param, measured_value, test_result, defect_code
                    FROM gold.fact_unit_process_events
                    WHERE UPPER(unit_sn) = UPPER(%s)
                    ORDER BY event_time ASC
                    LIMIT %s
                    """,
                    (unit_sn.strip(), capped_limit),
                )
            else:
                cur.execute(
                    "SELECT * FROM gold.dim_unit_sn WHERE UPPER(panel_id) = UPPER(%s) ORDER BY panel_cavity ASC",
                    (panel_id.strip(),),
                )
                units = [dict(r) for r in cur.fetchall()]
                cur.execute(
                    """
                    SELECT event_id, unit_sn, work_order_id, product_part_id, line_id, machine_id,
                           station_type, prod_date, shift, event_time, panel_id, panel_cavity,
                           pmic_lot_id, nozzle_id, feeder_slot, fixture_id,
                           measured_param, measured_value, test_result, defect_code
                    FROM gold.fact_unit_process_events
                    WHERE UPPER(panel_id) = UPPER(%s)
                    ORDER BY panel_cavity ASC, event_time ASC
                    LIMIT %s
                    """,
                    (panel_id.strip(), capped_limit),
                )

            events = []
            for r in cur.fetchall():
                item = dict(r)
                for k in ("prod_date", "event_time"):
                    if hasattr(item.get(k), "isoformat"):
                        item[k] = item[k].isoformat()
                events.append(item)

    if not units:
        return {"error": f"No UnitSN found for unit_sn={unit_sn!r}, panel_id={panel_id!r}."}

    return {
        "query": {"unit_sn": unit_sn, "panel_id": panel_id},
        "unit_count": len(units),
        "units": units,
        "station_events_count": len(events),
        "station_events": events,
    }
