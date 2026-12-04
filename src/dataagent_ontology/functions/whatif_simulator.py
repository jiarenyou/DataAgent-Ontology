"""What-If Operational Decision Sandbox Simulator (v2.0 Ontology Function).

Quantitatively compares containment & recovery scenarios before committing Kinetic Actions
to PostgreSQL & Neo4j — inspired by Palantir Foundry Scenarios.

Evaluates real smartphone factory trade-offs across:
- Quality escape / RMA risk (CNY & 0-100 risk index)
- Production line downtime & opportunity cost (UPH × hourly line value)
- P0/P1 customer delivery SLA delay hours & penalty
- BOM 2nd-source kitting coverage (actual standby lot qty vs remaining WO BOM demand)
- Rework / retest / FAI verification costs
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings

# Authentic smartphone manufacturing economic assumptions (CNY, overridable)
DEFAULT_ECONOMICS: dict[str, float] = {
    "smt_downtime_cny_per_hr": 18000.0,
    "fatp_downtime_cny_per_hr": 25000.0,
    "p0_sla_penalty_cny_per_hr": 12000.0,
    "field_escape_rma_cny_per_unit": 1850.0,
    "fct_retest_cny_per_unit": 35.0,
    "smt_rework_cny_per_unit": 160.0,
    "xray_sample_cny_per_unit": 28.0,
    "ecn_changeover_hours": 1.5,  # 45m feeder swap + 45m 50-unit FAI per SOP-ECN-088
    "primary_restock_wait_hours": 18.0,
    "fixture_swap_hours": 0.5,
    "reflow_recal_hours": 1.2,
    "fai_trial_units": 50.0,
}


def simulate_mitigation_matrix(
    *,
    scenario_type: str,
    context: dict[str, Any],
    economics: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Pure-Python deterministic What-If decision matrix evaluator (offline-testable)."""
    econ = {**DEFAULT_ECONOMICS, **(economics or {})}
    stype = scenario_type.strip().upper()
    options: list[dict[str, Any]] = []

    if stype == "MATERIAL_KILLER":
        lot_id = context.get("lot_id", "LOT-PM8550-2611B")
        part_id = context.get("part_id", "MAT-IC-PM8550")
        alt_part_id = context.get("alt_part_id", "MAT-IC-PM8550-ALT")
        alt_lot_id = context.get("alt_lot_id", "LOT-PM8550ALT-2611A")
        ecn_no = context.get("ecn_no", "ECN-2026-088")
        standby_qty = int(context.get("standby_qty", 15000))
        required_qty = max(int(context.get("required_component_qty", 4800)), 1)
        kitting_pct = round(min(100.0, (standby_qty / required_qty) * 100.0), 1)
        exposed_sns = int(context.get("exposed_sn_count", 600))
        failed_sns = int(context.get("failed_sn_count", 95))
        defect_rate = float(context.get("defect_rate", 0.15))
        p0_wo_count = int(context.get("p0_work_order_count", 2))
        impacted_wos = list(context.get("impacted_work_order_ids", ["WO-202611-105", "WO-202611-106", "WO-202611-108"]))

        # Option A: Full Quarantine + Wait for Primary Supplier Replenishment
        wait_h = econ["primary_restock_wait_hours"]
        a_down = wait_h * econ["fatp_downtime_cny_per_hr"]
        a_sla = max(0.0, wait_h - 4.0) * econ["p0_sla_penalty_cny_per_hr"] * max(p0_wo_count, 1) * 0.5
        a_rework = exposed_sns * econ["smt_rework_cny_per_unit"] * 0.5
        a_escape = 0.0
        a_total = round(a_down + a_sla + a_rework + a_escape, 2)
        options.append(
            {
                "option_id": "OPT-A",
                "title": "全批隔离 + 停线等待原厂补料（最保守停线）",
                "downtime_hours": wait_h,
                "delivery_delay_hours": wait_h,
                "kitting_coverage_pct": 0.0,
                "exposed_sn_count": exposed_sns,
                "quality_escape_risk_score": 5,
                "sop_compliant": True,
                "estimated_cost_cny": a_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(a_down, 2),
                    "sla_penalty_cny": round(a_sla, 2),
                    "rework_retest_cost_cny": round(a_rework, 2),
                    "quality_escape_risk_cny": round(a_escape, 2),
                },
                "pros": ["彻底阻断问题批次继续流向客户，质量逃逸风险趋近于 0"],
                "cons": [f"停线等待长达 {wait_h:.1f} 小时，严重冲击 P0 旗舰机工单交付 SLA"],
                "linked_actions": [
                    {"action_name": "quarantine_material_lot", "params": {"lot_id": lot_id}},
                ],
            }
        )

        # Option B: Quarantine + ECN 2nd-Source Switch + Precise SN Hold
        sw_h = econ["ecn_changeover_hours"]
        shortage_delay = 0.0 if kitting_pct >= 100.0 else round((1.0 - kitting_pct / 100.0) * 10.0, 1)
        b_delay = sw_h + shortage_delay
        b_down = sw_h * econ["smt_downtime_cny_per_hr"] + shortage_delay * econ["fatp_downtime_cny_per_hr"]
        b_sla = max(0.0, b_delay - 4.0) * econ["p0_sla_penalty_cny_per_hr"]
        b_rework = (
            failed_sns * econ["smt_rework_cny_per_unit"]
            + (exposed_sns - failed_sns) * econ["fct_retest_cny_per_unit"]
            + econ["fai_trial_units"] * 40.0
        )
        b_escape = max(0.0, (exposed_sns - failed_sns) * defect_rate * 0.04) * econ["field_escape_rma_cny_per_unit"]
        b_total = round(b_down + b_sla + b_rework + b_escape, 2)
        options.append(
            {
                "option_id": "OPT-B",
                "title": f"隔离异常批 + 按 {ecn_no} 切换二供 {alt_part_id} + 精准 Hold 暴露 SN",
                "downtime_hours": sw_h,
                "delivery_delay_hours": b_delay,
                "kitting_coverage_pct": kitting_pct,
                "exposed_sn_count": exposed_sns,
                "quality_escape_risk_score": 12,
                "sop_compliant": True,
                "estimated_cost_cny": b_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(b_down, 2),
                    "sla_penalty_cny": round(b_sla, 2),
                    "rework_retest_cost_cny": round(b_rework, 2),
                    "quality_escape_risk_cny": round(b_escape, 2),
                },
                "pros": [
                    f"二供备料 {alt_lot_id} ({standby_qty:,} pcs) 齐套率达 {kitting_pct}%，仅需换线与 50 片 FAI 首件共 {sw_h}h",
                    f"仅精准锁定 {exposed_sns} 台已消费问题批次的 SN，避免错杀同工单中健康批次（LOT-A）成品",
                ],
                "cons": ["需严格执行 ECN-2026-088 的 50 片首件 AOI >= 98% 放行门禁"],
                "linked_actions": [
                    {
                        "action_name": "quarantine_material_lot",
                        "params": {"lot_id": lot_id, "impacted_work_order_ids": impacted_wos},
                    },
                    {
                        "action_name": "activate_second_source",
                        "params": {
                            "primary_part_id": part_id,
                            "alt_part_id": alt_part_id,
                            "standby_lot_id": alt_lot_id,
                            "ecn_no": ecn_no,
                        },
                    },
                    {"action_name": "hold_unit_sns", "params": {"scope_lot_id": lot_id}},
                ],
            }
        )

        # Option C: Run-at-Risk + 100% OQC Screen (SOP violation)
        remaining_units = int(context.get("remaining_wo_units", 2400))
        c_down = 0.0
        c_sla = 0.0
        c_rework = remaining_units * econ["fct_retest_cny_per_unit"] + remaining_units * defect_rate * econ["smt_rework_cny_per_unit"]
        # Latent oxidized PMIC pins pass factory FCT then fail in the field!
        c_escape = remaining_units * defect_rate * 0.35 * econ["field_escape_rma_cny_per_unit"]
        c_total = round(c_down + c_sla + c_rework + c_escape, 2)
        options.append(
            {
                "option_id": "OPT-C",
                "title": "暂不隔离带病续产 + OQC 100% 加严筛选（高风险违规）",
                "downtime_hours": 0.0,
                "delivery_delay_hours": 0.0,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": remaining_units,
                "quality_escape_risk_score": 88,
                "sop_compliant": False,
                "estimated_cost_cny": c_total,
                "cost_breakdown": {
                    "downtime_cost_cny": 0.0,
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(c_rework, 2),
                    "quality_escape_risk_cny": round(c_escape, 2),
                },
                "pros": ["短期无停线切换动作"],
                "cons": [
                    "违反 SOP-PMIC-001 引脚氧化强制隔离红线",
                    "隐性虚焊/氧化件极易逃逸至客户端引发批量 RMA 客诉与品牌损失",
                ],
                "linked_actions": [],
            }
        )

    elif stype == "FIXTURE_KILLER":
        fixture_id = context.get("fixture_id", "FIX-FCT01-S3")
        active_slots = max(int(context.get("total_fixture_slots", 8)), 2)
        exposed_sns = int(context.get("exposed_sn_count", 198))
        failed_sns = int(context.get("failed_sn_count", 50))
        swap_h = econ["fixture_swap_hours"]

        # Option A: Naive False-Kill Quarantine & Line Stop (catastrophic mistake!)
        a_down = 12.0 * econ["fatp_downtime_cny_per_hr"]
        a_sla = 8.0 * econ["p0_sla_penalty_cny_per_hr"]
        a_rework = 1600 * econ["fct_retest_cny_per_unit"]
        a_total = round(a_down + a_sla + a_rework, 2)
        options.append(
            {
                "option_id": "OPT-A",
                "title": "误判为来料问题：隔离正常批次并全线停产排查（典型误杀陷阱）",
                "downtime_hours": 12.0,
                "delivery_delay_hours": 12.0,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": 1600,
                "quality_escape_risk_score": 10,
                "sop_compliant": False,
                "estimated_cost_cny": a_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(a_down, 2),
                    "sla_penalty_cny": round(a_sla, 2),
                    "rework_retest_cost_cny": round(a_rework, 2),
                    "quality_escape_risk_cny": 0.0,
                },
                "pros": ["无实质收益（根因不在来料批次）"],
                "cons": [
                    "4M1E 统计学已证实同批来料在其余 7 个治具槽良率 > 99%",
                    "错杀健康物料并引发 12 小时不必要全线停产与巨额违约",
                ],
                "linked_actions": [],
            }
        )

        # Option B: Lock Defective Fixture Slot + De-rated 7/8 Run + Retest Only Exposed SNs
        cap_loss_ratio = 1.0 / active_slots
        b_down = round(swap_h * cap_loss_ratio, 3)  # Equivalent full-line downtime hours
        b_down_cost = b_down * econ["fatp_downtime_cny_per_hr"]
        b_rework = exposed_sns * econ["fct_retest_cny_per_unit"] + 600.0  # probe kit cost
        b_total = round(b_down_cost + b_rework, 2)
        options.append(
            {
                "option_id": "OPT-B",
                "title": f"立即锁定下线 {fixture_id} + 其余 {active_slots - 1} 槽续跑 + 复测该槽位暴露 SN",
                "downtime_hours": 0.0,
                "delivery_delay_hours": 0.1,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": exposed_sns,
                "quality_escape_risk_score": 6,
                "sop_compliant": True,
                "estimated_cost_cny": b_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(b_down_cost, 2),
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(b_rework, 2),
                    "quality_escape_risk_cny": 0.0,
                },
                "pros": [
                    f"零全线停机！其余 {active_slots - 1} 个治具槽保持 {(1 - cap_loss_ratio) * 100:.1f}% 产能持续产出",
                    f"仅需复测 {fixture_id} 槽位过站的 {failed_sns} 台误报 FAIL 及 {exposed_sns - failed_sns} 台关联 SN，完全不误杀健康来料",
                ],
                "cons": [f"30 分钟更换探针期间单台 FCT 吞吐暂时下降 {cap_loss_ratio * 100:.1f}%"],
                "linked_actions": [
                    {"action_name": "disable_test_fixture", "params": {"fixture_id": fixture_id}},
                    {"action_name": "hold_unit_sns", "params": {"scope_fixture_id": fixture_id}},
                ],
            }
        )

        # Option C: Ignore Fixture Drift
        c_rework = 450 * econ["fct_retest_cny_per_unit"]
        c_down_waste = 1.8 * econ["fatp_downtime_cny_per_hr"]
        c_escape = 15 * econ["field_escape_rma_cny_per_unit"]
        c_total = round(c_rework + c_down_waste + c_escape, 2)
        options.append(
            {
                "option_id": "OPT-C",
                "title": "暂不下线该治具继续带病测试",
                "downtime_hours": 0.0,
                "delivery_delay_hours": 1.5,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": 600,
                "quality_escape_risk_score": 62,
                "sop_compliant": False,
                "estimated_cost_cny": c_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(c_down_waste, 2),
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(c_rework, 2),
                    "quality_escape_risk_cny": round(c_escape, 2),
                },
                "pros": ["无需立即安排 ME 维修人员"],
                "cons": ["每班持续制造约 25% 误报返测浪费，且探针接触不良易导致真不良漏测逃逸"],
                "linked_actions": [],
            }
        )

    else:
        # CAVITY_PROCESS_KILLER (e.g., SMT-L01-RF01 SPC Drift + Cavity #2)
        machine_id = context.get("machine_id", "SMT-L01-RF01")
        cavity_label = context.get("cavity_label", "CAVITY-2")
        exposed_sns = int(context.get("exposed_sn_count", 400))
        failed_sns = int(context.get("failed_sn_count", 53))
        full_panel_sns = exposed_sns * 4
        recal_h = econ["reflow_recal_hours"]

        # Option A: Preventive Reflow Recalibration + Cavity-2 Precise Hold & X-Ray
        a_down = recal_h * econ["smt_downtime_cny_per_hr"]
        a_rework = failed_sns * econ["smt_rework_cny_per_unit"] + (exposed_sns - failed_sns) * econ["xray_sample_cny_per_unit"]
        a_escape = 2.0 * econ["field_escape_rma_cny_per_unit"]
        a_total = round(a_down + a_rework + a_escape, 2)
        options.append(
            {
                "option_id": "OPT-A",
                "title": f"预防性停机校准 {machine_id} 温区 4 + 精准 Hold {cavity_label} 在制 SN 做 X-Ray 抽检",
                "downtime_hours": recal_h,
                "delivery_delay_hours": recal_h,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": exposed_sns,
                "quality_escape_risk_score": 14,
                "sop_compliant": True,
                "estimated_cost_cny": a_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(a_down, 2),
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(a_rework, 2),
                    "quality_escape_risk_cny": round(a_escape, 2),
                },
                "pros": [
                    f"在触发硬红线批量报废前提前介入，仅停机 {recal_h}h 重测炉温 Profile 并放行 3 片首件",
                    f"仅精准锁定第 2 穴 {exposed_sns} 台 SN，放行其余 3 个健康穴位（省去 75% 无效拦截）",
                ],
                "cons": ["需占用约 72 分钟 SMT 产线校准窗口"],
                "linked_actions": [
                    {
                        "action_name": "create_maintenance_ticket",
                        "params": {
                            "machine_id": machine_id,
                            "alarm_code": "ALM-TEMP-05",
                            "suspected_failure_mode_id": "FM-BGA-COLD-SOLDER",
                            "priority": "P1",
                        },
                    },
                    {"action_name": "hold_unit_sns", "params": {"scope_cavity": cavity_label}},
                ],
            }
        )

        # Option B: Full 4-Cavity Panel Over-Containment
        b_down = recal_h * econ["smt_downtime_cny_per_hr"]
        b_rework = full_panel_sns * econ["smt_rework_cny_per_unit"] * 0.65
        b_total = round(b_down + b_rework, 2)
        options.append(
            {
                "option_id": "OPT-B",
                "title": "整批 4 个拼板穴位全量锁单返工（过度围堵）",
                "downtime_hours": recal_h,
                "delivery_delay_hours": 4.5,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": full_panel_sns,
                "quality_escape_risk_score": 6,
                "sop_compliant": True,
                "estimated_cost_cny": b_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(b_down, 2),
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(b_rework, 2),
                    "quality_escape_risk_cny": 0.0,
                },
                "pros": ["零遗漏"],
                "cons": [f"4 倍过度围堵（{full_panel_sns} vs {exposed_sns} 台），返工产能严重积压"],
                "linked_actions": [],
            }
        )

        # Option C: Wait for Hard Redline Alarm
        c_down = 3.5 * econ["smt_downtime_cny_per_hr"]
        c_rework = 320 * econ["smt_rework_cny_per_unit"]
        c_escape = 80 * econ["field_escape_rma_cny_per_unit"]
        c_total = round(c_down + c_rework + c_escape, 2)
        options.append(
            {
                "option_id": "OPT-C",
                "title": "暂不干预，等待炉温触及 253°C 硬红线后再停机",
                "downtime_hours": 3.5,
                "delivery_delay_hours": 5.0,
                "kitting_coverage_pct": 100.0,
                "exposed_sn_count": 1200,
                "quality_escape_risk_score": 82,
                "sop_compliant": False,
                "estimated_cost_cny": c_total,
                "cost_breakdown": {
                    "downtime_cost_cny": round(c_down, 2),
                    "sla_penalty_cny": 0.0,
                    "rework_retest_cost_cny": round(c_rework, 2),
                    "quality_escape_risk_cny": round(c_escape, 2),
                },
                "pros": ["当下不打断生产节拍"],
                "cons": ["BGA 枕头效应虚焊极易通过 AOI 并在用户摔落/发热后失效，引发大面积售后返修"],
                "linked_actions": [],
            }
        )

    # Pick optimal SOP-compliant option with lowest estimated total cost
    compliant = [o for o in options if o["sop_compliant"]]
    pool = compliant if compliant else options
    best = min(pool, key=lambda o: (o["estimated_cost_cny"], o["quality_escape_risk_score"]))
    worst = max(options, key=lambda o: o["estimated_cost_cny"])

    for o in options:
        o["recommended"] = o["option_id"] == best["option_id"]

    savings = round(worst["estimated_cost_cny"] - best["estimated_cost_cny"], 2)
    return {
        "scenario_type": stype,
        "context": context,
        "recommended_option_id": best["option_id"],
        "recommended_title": best["title"],
        "estimated_savings_vs_worst_cny": savings,
        "decision_rationale": (
            f"在所有满足 SOP 合规红线的方案中，{best['option_id']}（{best['title']}）综合代价最低"
            f"（预估 ¥{best['estimated_cost_cny']:,.0f}，交期延迟 {best['delivery_delay_hours']}h，"
            f"质量逃逸风险指数 {best['quality_escape_risk_score']}/100），较最差方案可挽回约 ¥{savings:,.0f}。"
        ),
        "scenarios": options,
    }


def simulate_mitigation_scenarios(
    settings: Settings,
    scenario_type: str,
    lot_id: str | None = None,
    fixture_id: str | None = None,
    machine_id: str | None = None,
    work_order_id: str | None = None,
    panel_cavity: int | None = None,
) -> dict[str, Any]:
    """Hydrate live operational context from PostgreSQL Gold tables and run What-If simulation."""
    stype = scenario_type.strip().upper()
    if stype not in {"MATERIAL_KILLER", "FIXTURE_KILLER", "CAVITY_PROCESS_KILLER"}:
        return {
            "error": (
                f"Unsupported scenario_type '{scenario_type}'. "
                "Allowed: MATERIAL_KILLER | FIXTURE_KILLER | CAVITY_PROCESS_KILLER"
            )
        }

    ctx: dict[str, Any] = {}
    with psycopg.connect(settings.postgres_dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            if stype == "MATERIAL_KILLER":
                target_lot = (lot_id or "LOT-PM8550-2611B").strip().upper()
                cur.execute(
                    "SELECT lot_id, part_id, supplier_name, iqc_status, qty_received FROM gold.dim_material_lot WHERE UPPER(lot_id) = %s",
                    (target_lot,),
                )
                lot_row = cur.fetchone()
                part_id = lot_row["part_id"] if lot_row else "MAT-IC-PM8550"

                # Active MP work orders consuming this lot or requiring this part
                cur.execute(
                    """
                    SELECT DISTINCT w.work_order_id, w.product_part_id, w.customer_priority,
                           (w.planned_qty - w.completed_qty) AS remaining_qty
                    FROM gold.fact_lot_usage u
                    JOIN gold.dim_work_order w ON u.work_order_id = w.work_order_id
                    WHERE UPPER(u.lot_id) = %s
                      AND w.order_type = 'MP'
                      AND w.status IN ('IN_PROGRESS', 'PLANNED')
                    """,
                    (target_lot,),
                )
                wos = cur.fetchall()
                remaining_units = sum(int(w["remaining_qty"]) for w in wos) or 2400
                p0_cnt = sum(1 for w in wos if w["customer_priority"] == "P0")

                # Compute BOM component demand for remaining units
                cur.execute(
                    """
                    SELECT parent_part_id, qty_per_parent
                    FROM gold.dim_bom
                    WHERE child_part_id = %s
                    """,
                    (part_id,),
                )
                bom_map = {r["parent_part_id"]: int(r["qty_per_parent"]) for r in cur.fetchall()}
                required_comp_qty = 0
                for w in wos:
                    rem = int(w["remaining_qty"])
                    qty_per = bom_map.get(w["product_part_id"], 2 if "PRO" in w["product_part_id"] else 1)
                    required_comp_qty += rem * qty_per

                # Approved 2nd source & standby lot inventory
                cur.execute(
                    """
                    SELECT s.alt_part_id, s.ecn_no, l.lot_id AS standby_lot_id, COALESCE(l.qty_received, 0) AS qty_received
                    FROM gold.dim_part_substitute s
                    LEFT JOIN gold.dim_material_lot l
                      ON l.part_id = s.alt_part_id AND l.iqc_status = 'PASS'
                    WHERE s.primary_part_id = %s AND s.qualification_status = 'APPROVED'
                    ORDER BY s.priority ASC
                    LIMIT 1
                    """,
                    (part_id,),
                )
                sub = cur.fetchone()

                # Live UnitSN exposure count
                cur.execute(
                    """
                    SELECT
                        COUNT(DISTINCT unit_sn)::int AS exposed_cnt,
                        COUNT(DISTINCT CASE WHEN test_result = 'FAIL' THEN unit_sn END)::int AS failed_cnt
                    FROM gold.fact_unit_process_events
                    WHERE UPPER(pmic_lot_id) = %s
                      AND station_type IN ('FCT', 'AOI')
                    """,
                    (target_lot,),
                )
                sn_stat = cur.fetchone()
                exposed = int(sn_stat["exposed_cnt"] or 0)
                failed = int(sn_stat["failed_cnt"] or 0)

                ctx = {
                    "lot_id": target_lot,
                    "part_id": part_id,
                    "alt_part_id": sub["alt_part_id"] if sub else "MAT-IC-PM8550-ALT",
                    "alt_lot_id": sub["standby_lot_id"] if sub else "LOT-PM8550ALT-2611A",
                    "ecn_no": sub["ecn_no"] if sub else "ECN-2026-088",
                    "standby_qty": int(sub["qty_received"]) if sub else 0,
                    "required_component_qty": max(required_comp_qty, 1),
                    "remaining_wo_units": remaining_units,
                    "p0_work_order_count": p0_cnt,
                    "impacted_work_order_ids": [w["work_order_id"] for w in wos],
                    "exposed_sn_count": exposed,
                    "failed_sn_count": failed,
                    "defect_rate": round(failed / max(exposed, 1), 4) if exposed else 0.15,
                }

            elif stype == "FIXTURE_KILLER":
                target_fix = (fixture_id or "FIX-FCT01-S3").strip().upper()
                cur.execute(
                    "SELECT machine_id, probe_cycle_count FROM gold.dim_fixture_slot WHERE UPPER(fixture_id) = %s",
                    (target_fix,),
                )
                frow = cur.fetchone()
                mach_id = frow["machine_id"] if frow else "FATP-L01-FCT01"
                cur.execute(
                    "SELECT COUNT(*)::int AS cnt FROM gold.dim_fixture_slot WHERE machine_id = %s AND status = 'ACTIVE'",
                    (mach_id,),
                )
                active_slots = int(cur.fetchone()["cnt"] or 8)

                wo_clause = "AND UPPER(work_order_id) = UPPER(%s)" if work_order_id else ""
                params: list[Any] = [target_fix] + ([work_order_id] if work_order_id else [])
                cur.execute(
                    f"""
                    SELECT
                        COUNT(DISTINCT unit_sn)::int AS exposed_cnt,
                        COUNT(DISTINCT CASE WHEN test_result = 'FAIL' THEN unit_sn END)::int AS failed_cnt
                    FROM gold.fact_unit_process_events
                    WHERE UPPER(fixture_id) = %s
                      AND prod_date = '2026-11-27'
                      {wo_clause}
                    """,
                    params,
                )
                sn_stat = cur.fetchone()
                ctx = {
                    "fixture_id": target_fix,
                    "machine_id": mach_id,
                    "probe_cycle_count": int(frow["probe_cycle_count"]) if frow else 94200,
                    "total_fixture_slots": active_slots,
                    "exposed_sn_count": int(sn_stat["exposed_cnt"] or 198),
                    "failed_sn_count": int(sn_stat["failed_cnt"] or 50),
                }

            else:
                target_mach = (machine_id or "SMT-L01-RF01").strip().upper()
                cav = int(panel_cavity or 2)
                cur.execute(
                    """
                    SELECT
                        COUNT(DISTINCT unit_sn)::int AS exposed_cnt,
                        COUNT(DISTINCT CASE WHEN test_result = 'FAIL' THEN unit_sn END)::int AS failed_cnt
                    FROM gold.fact_unit_process_events
                    WHERE prod_date = '2026-11-23'
                      AND station_type = 'AOI'
                      AND panel_cavity = %s
                    """,
                    (cav,),
                )
                sn_stat = cur.fetchone()
                ctx = {
                    "machine_id": target_mach,
                    "cavity_label": f"CAVITY-{cav}",
                    "exposed_sn_count": int(sn_stat["exposed_cnt"] or 400),
                    "failed_sn_count": int(sn_stat["failed_cnt"] or 53),
                }

    return simulate_mitigation_matrix(scenario_type=stype, context=ctx)
