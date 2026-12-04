"""Palantir-style Kinetic Action Engine: Two-Phase Draft -> Human Approval -> PG + Neo4j Write-back.

Also manages audit.interaction_trace inspection and human feedback export for Ontology evolution.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
import yaml
from neo4j import GraphDatabase
from psycopg.rows import dict_row

from dataagent_ontology.config import PROJECT_ROOT, Settings
from dataagent_ontology.ontology_loader import OntologyRegistry

ACTION_TABLES_DDL = """
CREATE SCHEMA IF NOT EXISTS audit;
CREATE SCHEMA IF NOT EXISTS gold;

CREATE TABLE IF NOT EXISTS audit.action_proposals (
    proposal_id       TEXT PRIMARY KEY,
    action_name       TEXT NOT NULL,
    target_object     TEXT NOT NULL,
    target_id         TEXT NOT NULL,
    status            TEXT NOT NULL,
    payload_json      JSONB NOT NULL,
    impact_summary    JSONB DEFAULT '{}'::jsonb,
    requested_by      TEXT NOT NULL DEFAULT 'ontology_agent',
    reviewed_by       TEXT,
    review_note       TEXT,
    execution_result  JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS gold.ops_maintenance_tickets (
    ticket_id                 TEXT PRIMARY KEY,
    proposal_id               TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    machine_id                TEXT NOT NULL,
    alarm_code                TEXT NOT NULL,
    suspected_failure_mode_id TEXT NOT NULL,
    priority                  TEXT NOT NULL,
    suggested_steps           JSONB NOT NULL,
    status                    TEXT NOT NULL DEFAULT 'OPEN',
    approved_by               TEXT NOT NULL,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.ops_lot_quarantines (
    quarantine_id           TEXT PRIMARY KEY,
    proposal_id             TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    lot_id                  TEXT NOT NULL,
    previous_iqc_status     TEXT NOT NULL,
    reason                  TEXT NOT NULL,
    impacted_work_order_ids TEXT[] DEFAULT ARRAY[]::TEXT[],
    approved_by             TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.ops_sn_holds (
    hold_id              TEXT PRIMARY KEY,
    proposal_id          TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    target_scope         TEXT NOT NULL,
    reason               TEXT NOT NULL,
    held_count           INTEGER NOT NULL,
    unit_sns_json        JSONB NOT NULL,
    previous_states_json JSONB NOT NULL,
    status               TEXT NOT NULL DEFAULT 'ACTIVE',
    approved_by          TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.ops_fixture_locks (
    lock_id         TEXT PRIMARY KEY,
    proposal_id     TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    fixture_id      TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    reason          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'ACTIVE',
    approved_by     TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.ops_ecn_switches (
    switch_id       TEXT PRIMARY KEY,
    proposal_id     TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    primary_part_id TEXT NOT NULL,
    alt_part_id     TEXT NOT NULL,
    standby_lot_id  TEXT NOT NULL,
    ecn_no          TEXT NOT NULL,
    reason          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'ACTIVE',
    approved_by     TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def _serialize(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_serialize(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    return obj


class ActionStore:
    """Governed two-phase action write-back engine + interaction trace feedback manager."""

    def __init__(
        self,
        settings: Settings,
        ontology: OntologyRegistry,
        neo4j_driver: Any | None = None,
        init_tables: bool = True,
    ) -> None:
        self.settings = settings
        self.ontology = ontology
        self._neo4j_driver = neo4j_driver
        if init_tables:
            self.ensure_tables()

    def ensure_tables(self) -> None:
        with psycopg.connect(self.settings.postgres_dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(ACTION_TABLES_DDL)

    # ------------------------------------------------------------------
    # Phase 1 of Action: Propose Draft (PENDING_CONFIRMATION)
    # ------------------------------------------------------------------
    def propose_maintenance_ticket(
        self,
        machine_id: str,
        alarm_code: str,
        suspected_failure_mode_id: str,
        priority: str,
        suggested_steps: list[str],
        requested_by: str = "ontology_agent",
    ) -> dict[str, Any]:
        """Validate against Ontology & Gold tables, then create a PENDING maintenance ticket proposal."""
        act_def = self.ontology.actions["create_maintenance_ticket"]
        pri = priority.strip().upper()
        if pri not in ("P0", "P1", "P2"):
            return {"error": f"Invalid priority '{priority}'. Allowed: ['P0', 'P1', 'P2']"}
        if not suggested_steps:
            return {"error": "suggested_steps must contain at least one actionable inspection step."}

        mid = machine_id.strip().upper()
        acode = alarm_code.strip().upper()
        fmid = suspected_failure_mode_id.strip().upper()

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT machine_id, machine_name, line_id, status FROM gold.dim_machine WHERE UPPER(machine_id) = %s", (mid,))
                machine = cur.fetchone()
                if not machine:
                    return {"error": f"Machine '{machine_id}' not found in gold.dim_machine."}

                cur.execute("SELECT alarm_code, alarm_name, severity FROM gold.dim_alarm_code WHERE UPPER(alarm_code) = %s", (acode,))
                alarm = cur.fetchone()
                if not alarm:
                    return {"error": f"AlarmCode '{alarm_code}' not found in gold.dim_alarm_code."}

                cur.execute("SELECT failure_mode_id, failure_name FROM gold.dim_failure_mode WHERE UPPER(failure_mode_id) = %s", (fmid,))
                fm = cur.fetchone()
                if not fm:
                    return {"error": f"FailureMode '{suspected_failure_mode_id}' not found in gold.dim_failure_mode."}

                # Idempotency guard: prevent duplicate PENDING proposals for same machine + alarm
                cur.execute(
                    """
                    SELECT proposal_id FROM audit.action_proposals
                    WHERE action_name = 'create_maintenance_ticket'
                      AND target_id = %s
                      AND payload_json->>'alarm_code' = %s
                      AND status = 'PENDING_CONFIRMATION'
                    LIMIT 1
                    """,
                    (machine["machine_id"], alarm["alarm_code"]),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "proposal_id": existing["proposal_id"],
                        "status": "PENDING_CONFIRMATION",
                        "duplicate_prevented": True,
                        "next_step_command": f"uv run --offline dao approve-action {existing['proposal_id']}",
                        "note": f"设备 {machine['machine_id']} 的报警 {alarm['alarm_code']} 已有待审维修提案 {existing['proposal_id']}，已自动拦截重复起草。",
                    }

                proposal_id = f"ACT-MT-{uuid.uuid4().hex[:8].upper()}"
                payload = {
                    "machine_id": machine["machine_id"],
                    "alarm_code": alarm["alarm_code"],
                    "suspected_failure_mode_id": fm["failure_mode_id"],
                    "priority": pri,
                    "suggested_steps": suggested_steps,
                }
                impact = {
                    "machine_name": machine["machine_name"],
                    "line_id": machine["line_id"],
                    "alarm_name": alarm["alarm_name"],
                    "failure_name": fm["failure_name"],
                }
                cur.execute(
                    """
                    INSERT INTO audit.action_proposals
                        (proposal_id, action_name, target_object, target_id, status,
                         payload_json, impact_summary, requested_by)
                    VALUES (%s, %s, %s, %s, 'PENDING_CONFIRMATION', %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        proposal_id,
                        act_def.name,
                        act_def.target_object,
                        machine["machine_id"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(impact, ensure_ascii=False),
                        requested_by,
                    ),
                )
            conn.commit()

        return {
            "proposal_id": proposal_id,
            "action_name": act_def.name,
            "display_name": act_def.display_name,
            "status": "PENDING_CONFIRMATION",
            "requires_human_confirmation": act_def.requires_human_confirmation,
            "payload": payload,
            "impact_summary": impact,
            "next_step_command": f"uv run --offline dao approve-action {proposal_id}",
            "note": "提案已入待审队列，尚未正式写入设备维修单表；需工程师确认后执行。",
        }

    def propose_lot_quarantine(
        self,
        lot_id: str,
        reason: str,
        impacted_work_order_ids: list[str] | None = None,
        requested_by: str = "ontology_agent",
    ) -> dict[str, Any]:
        """Validate MaterialLot, auto-enrich active impacted WorkOrders, and create PENDING quarantine proposal."""
        act_def = self.ontology.actions["quarantine_material_lot"]
        lid = lot_id.strip().upper()

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT l.lot_id, l.part_id, p.part_name, l.supplier_name, l.iqc_status, l.qty_received
                    FROM gold.dim_material_lot l
                    JOIN gold.dim_part_master p ON l.part_id = p.part_id
                    WHERE UPPER(l.lot_id) = %s
                    """,
                    (lid,),
                )
                lot = cur.fetchone()
                if not lot:
                    return {"error": f"MaterialLot '{lot_id}' not found in gold.dim_material_lot."}

                # Idempotency guard 1: already quarantined
                if lot["iqc_status"] == "QUARANTINE":
                    return {
                        "lot_id": lot["lot_id"],
                        "status": "ALREADY_QUARANTINED",
                        "duplicate_prevented": True,
                        "note": f"批次 {lot['lot_id']} 当前已处于 QUARANTINE 隔离状态，无需重复起草隔离提案。",
                    }

                # Idempotency guard 2: existing PENDING proposal for the same lot
                cur.execute(
                    """
                    SELECT proposal_id FROM audit.action_proposals
                    WHERE action_name = 'quarantine_material_lot'
                      AND target_id = %s
                      AND status = 'PENDING_CONFIRMATION'
                    LIMIT 1
                    """,
                    (lot["lot_id"],),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "proposal_id": existing["proposal_id"],
                        "status": "PENDING_CONFIRMATION",
                        "duplicate_prevented": True,
                        "next_step_command": f"uv run --offline dao approve-action {existing['proposal_id']}",
                        "note": f"批次 {lot['lot_id']} 已有待审隔离提案 {existing['proposal_id']}，已自动拦截重复起草。",
                    }

                # Auto-verify all work orders that consumed this lot
                cur.execute(
                    """
                    SELECT DISTINCT w.work_order_id, w.status, w.order_type, w.customer_priority, w.product_part_id
                    FROM gold.fact_lot_usage u
                    JOIN gold.dim_work_order w ON u.work_order_id = w.work_order_id
                    WHERE UPPER(u.lot_id) = %s
                    ORDER BY w.customer_priority ASC, w.work_order_id ASC
                    """,
                    (lid,),
                )
                db_wos = cur.fetchall()
                db_wo_ids = [w["work_order_id"] for w in db_wos]
                merged_wos = sorted(set((impacted_work_order_ids or []) + db_wo_ids))

                # Lookup approved 2nd-source substitute & standby lots
                cur.execute(
                    """
                    SELECT s.alt_part_id, s.ecn_no, l2.lot_id AS standby_lot_id, l2.qty_received
                    FROM gold.dim_part_substitute s
                    LEFT JOIN gold.dim_material_lot l2 ON l2.part_id = s.alt_part_id AND l2.iqc_status = 'PASS'
                    WHERE s.primary_part_id = %s AND s.qualification_status = 'APPROVED'
                    """,
                    (lot["part_id"],),
                )
                subs = cur.fetchall()

                proposal_id = f"ACT-LQ-{uuid.uuid4().hex[:8].upper()}"
                payload = {
                    "lot_id": lot["lot_id"],
                    "reason": reason,
                    "impacted_work_order_ids": merged_wos,
                }
                impact = {
                    "part_id": lot["part_id"],
                    "part_name": lot["part_name"],
                    "supplier_name": lot["supplier_name"],
                    "current_iqc_status": lot["iqc_status"],
                    "target_iqc_status": "QUARANTINE",
                    "impacted_work_orders": _serialize(db_wos),
                    "approved_substitutes": _serialize(subs),
                }
                cur.execute(
                    """
                    INSERT INTO audit.action_proposals
                        (proposal_id, action_name, target_object, target_id, status,
                         payload_json, impact_summary, requested_by)
                    VALUES (%s, %s, %s, %s, 'PENDING_CONFIRMATION', %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        proposal_id,
                        act_def.name,
                        act_def.target_object,
                        lot["lot_id"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(impact, ensure_ascii=False),
                        requested_by,
                    ),
                )
            conn.commit()

        return {
            "proposal_id": proposal_id,
            "action_name": act_def.name,
            "display_name": act_def.display_name,
            "status": "PENDING_CONFIRMATION",
            "requires_human_confirmation": act_def.requires_human_confirmation,
            "payload": payload,
            "impact_summary": impact,
            "next_step_command": f"uv run --offline dao approve-action {proposal_id}",
            "note": "批次隔离提案已生成，尚未变更 WMS/本体库存状态；需质量工程师确认后执行双库写回。",
        }

    def propose_hold_unit_sns(
        self,
        reason: str,
        unit_sns: list[str] | None = None,
        scope_lot_id: str | None = None,
        scope_fixture_id: str | None = None,
        scope_work_order_id: str | None = None,
        scope_cavity: int | None = None,
        requested_by: str = "ontology_agent",
    ) -> dict[str, Any]:
        """v2.0 Action: Draft a precise UnitSN containment Hold proposal."""
        act_def = self.ontology.actions["hold_unit_sns"]

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                matched_sns: list[str] = []
                scope_label = "EXPLICIT_SN_LIST"

                if unit_sns:
                    clean_sns = sorted({s.strip().upper() for s in unit_sns if s and s.strip()})
                    cur.execute(
                        "SELECT unit_sn FROM gold.dim_unit_sn WHERE UPPER(unit_sn) = ANY(%s) ORDER BY unit_sn",
                        (clean_sns,),
                    )
                    matched_sns = [r["unit_sn"] for r in cur.fetchall()]
                else:
                    clauses: list[str] = []
                    params: list[Any] = []
                    scope_parts: list[str] = []
                    if scope_lot_id:
                        clauses.append("UPPER(e.pmic_lot_id) = UPPER(%s)")
                        params.append(scope_lot_id.strip())
                        scope_parts.append(f"LOT={scope_lot_id.strip().upper()}")
                    if scope_fixture_id:
                        clauses.append("UPPER(e.fixture_id) = UPPER(%s)")
                        params.append(scope_fixture_id.strip())
                        scope_parts.append(f"FIXTURE={scope_fixture_id.strip().upper()}")
                        # Scope to the anomalous shift when filtering by fixture without WO
                        if not scope_work_order_id:
                            clauses.append("e.prod_date = '2026-11-27'")
                    if scope_work_order_id:
                        clauses.append("UPPER(e.work_order_id) = UPPER(%s)")
                        params.append(scope_work_order_id.strip())
                        scope_parts.append(f"WO={scope_work_order_id.strip().upper()}")
                    if scope_cavity is not None:
                        clauses.append("e.panel_cavity = %s")
                        params.append(int(scope_cavity))
                        scope_parts.append(f"CAVITY={int(scope_cavity)}")

                    if not clauses:
                        return {
                            "error": (
                                "Provide either unit_sns list or at least one scope filter "
                                "(scope_lot_id / scope_fixture_id / scope_work_order_id / scope_cavity)."
                            )
                        }
                    scope_label = "&".join(scope_parts)
                    cur.execute(
                        f"""
                        SELECT DISTINCT u.unit_sn
                        FROM gold.fact_unit_process_events e
                        JOIN gold.dim_unit_sn u ON e.unit_sn = u.unit_sn
                        WHERE {' AND '.join(clauses)}
                          AND u.quality_status <> 'HOLD'
                        ORDER BY u.unit_sn
                        """,
                        params,
                    )
                    matched_sns = [r["unit_sn"] for r in cur.fetchall()]

                if not matched_sns:
                    return {
                        "error": f"No eligible non-HOLD UnitSNs matched scope '{scope_label}'.",
                    }

                # Idempotency guard for identical scope
                cur.execute(
                    """
                    SELECT proposal_id FROM audit.action_proposals
                    WHERE action_name = 'hold_unit_sns'
                      AND target_id = %s
                      AND status = 'PENDING_CONFIRMATION'
                    LIMIT 1
                    """,
                    (scope_label,),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "proposal_id": existing["proposal_id"],
                        "status": "PENDING_CONFIRMATION",
                        "duplicate_prevented": True,
                        "next_step_command": f"uv run --offline dao approve-action {existing['proposal_id']}",
                        "note": f"范围 {scope_label} 已有待审 SN 拦截提案 {existing['proposal_id']}。",
                    }

                proposal_id = f"ACT-SN-{uuid.uuid4().hex[:8].upper()}"
                payload = {
                    "target_scope": scope_label,
                    "reason": reason,
                    "unit_sns": matched_sns,
                    "held_count": len(matched_sns),
                }
                impact = {
                    "target_scope": scope_label,
                    "matched_sn_count": len(matched_sns),
                    "sample_sns": matched_sns[:15],
                    "target_quality_status": "HOLD",
                }
                cur.execute(
                    """
                    INSERT INTO audit.action_proposals
                        (proposal_id, action_name, target_object, target_id, status,
                         payload_json, impact_summary, requested_by)
                    VALUES (%s, %s, %s, %s, 'PENDING_CONFIRMATION', %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        proposal_id,
                        act_def.name,
                        act_def.target_object,
                        scope_label,
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(impact, ensure_ascii=False),
                        requested_by,
                    ),
                )
            conn.commit()

        return {
            "proposal_id": proposal_id,
            "action_name": act_def.name,
            "display_name": act_def.display_name,
            "status": "PENDING_CONFIRMATION",
            "requires_human_confirmation": act_def.requires_human_confirmation,
            "impact_summary": impact,
            "next_step_command": f"uv run --offline dao approve-action {proposal_id}",
            "note": f"已起草精准拦截 {len(matched_sns)} 台单机 SN 的待审提案，审批后执行原子写回并支持一键回滚。",
        }

    def propose_disable_test_fixture(
        self,
        fixture_id: str,
        reason: str,
        requested_by: str = "ontology_agent",
    ) -> dict[str, Any]:
        """v2.0 Action: Draft a proposal to lock an anomalous FCT/AOI FixtureSlot offline."""
        act_def = self.ontology.actions["disable_test_fixture"]
        fid = fixture_id.strip().upper()

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT fixture_id, fixture_name, machine_id, slot_no, probe_cycle_count, status
                    FROM gold.dim_fixture_slot
                    WHERE UPPER(fixture_id) = %s
                    """,
                    (fid,),
                )
                frow = cur.fetchone()
                if not frow:
                    return {"error": f"FixtureSlot '{fixture_id}' not found in gold.dim_fixture_slot."}
                if frow["status"] == "LOCKED":
                    return {
                        "fixture_id": frow["fixture_id"],
                        "status": "ALREADY_LOCKED",
                        "duplicate_prevented": True,
                        "note": f"治具槽位 {frow['fixture_id']} 已处于 LOCKED 下线状态，无需重复提案。",
                    }

                cur.execute(
                    """
                    SELECT proposal_id FROM audit.action_proposals
                    WHERE action_name = 'disable_test_fixture'
                      AND target_id = %s
                      AND status = 'PENDING_CONFIRMATION'
                    LIMIT 1
                    """,
                    (frow["fixture_id"],),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "proposal_id": existing["proposal_id"],
                        "status": "PENDING_CONFIRMATION",
                        "duplicate_prevented": True,
                        "next_step_command": f"uv run --offline dao approve-action {existing['proposal_id']}",
                        "note": f"治具 {frow['fixture_id']} 已有待审锁定提案 {existing['proposal_id']}。",
                    }

                cur.execute(
                    "SELECT COUNT(*)::int AS cnt FROM gold.dim_fixture_slot WHERE machine_id = %s AND status = 'ACTIVE'",
                    (frow["machine_id"],),
                )
                active_cnt = int(cur.fetchone()["cnt"] or 1)

                proposal_id = f"ACT-FX-{uuid.uuid4().hex[:8].upper()}"
                payload = {"fixture_id": frow["fixture_id"], "reason": reason}
                impact = {
                    "fixture_name": frow["fixture_name"],
                    "machine_id": frow["machine_id"],
                    "probe_cycle_count": frow["probe_cycle_count"],
                    "current_status": frow["status"],
                    "target_status": "LOCKED",
                    "remaining_active_slots_on_machine": max(active_cnt - 1, 0),
                }
                cur.execute(
                    """
                    INSERT INTO audit.action_proposals
                        (proposal_id, action_name, target_object, target_id, status,
                         payload_json, impact_summary, requested_by)
                    VALUES (%s, %s, %s, %s, 'PENDING_CONFIRMATION', %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        proposal_id,
                        act_def.name,
                        act_def.target_object,
                        frow["fixture_id"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(impact, ensure_ascii=False),
                        requested_by,
                    ),
                )
            conn.commit()

        return {
            "proposal_id": proposal_id,
            "action_name": act_def.name,
            "display_name": act_def.display_name,
            "status": "PENDING_CONFIRMATION",
            "requires_human_confirmation": act_def.requires_human_confirmation,
            "payload": payload,
            "impact_summary": impact,
            "next_step_command": f"uv run --offline dao approve-action {proposal_id}",
            "note": f"已起草锁定下线治具 {frow['fixture_id']} 的待审提案，其余 {max(active_cnt - 1, 0)} 个槽位保持运行。",
        }

    def propose_activate_second_source(
        self,
        primary_part_id: str,
        alt_part_id: str,
        standby_lot_id: str,
        ecn_no: str,
        reason: str,
        requested_by: str = "ontology_agent",
    ) -> dict[str, Any]:
        """v2.0 Action: Draft an ECN-governed 2nd-source substitute switch proposal."""
        act_def = self.ontology.actions["activate_second_source"]
        pri = primary_part_id.strip().upper()
        alt = alt_part_id.strip().upper()
        slot = standby_lot_id.strip().upper()
        ecn = ecn_no.strip().upper()

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                # Precondition 1: Approved ECN substitute link must exist
                cur.execute(
                    """
                    SELECT primary_part_id, alt_part_id, ecn_no, qualification_status
                    FROM gold.dim_part_substitute
                    WHERE UPPER(primary_part_id) = %s
                      AND UPPER(alt_part_id) = %s
                      AND UPPER(ecn_no) = %s
                    """,
                    (pri, alt, ecn),
                )
                sub = cur.fetchone()
                if not sub:
                    return {
                        "error": (
                            f"Precondition failed: No substitute mapping found for {alt} -> {pri} under {ecn}."
                        )
                    }
                if sub["qualification_status"] != "APPROVED":
                    return {
                        "error": (
                            f"Precondition failed: Substitute {alt} under {ecn} has status "
                            f"'{sub['qualification_status']}' (must be APPROVED)."
                        )
                    }

                # Precondition 2: Standby MaterialLot must exist and be IQC PASS
                cur.execute(
                    """
                    SELECT lot_id, part_id, supplier_name, iqc_status, qty_received
                    FROM gold.dim_material_lot
                    WHERE UPPER(lot_id) = %s
                    """,
                    (slot,),
                )
                lot = cur.fetchone()
                if not lot or lot["part_id"].upper() != alt:
                    return {"error": f"Precondition failed: Standby lot '{standby_lot_id}' does not belong to {alt}."}
                if lot["iqc_status"] != "PASS":
                    return {
                        "error": (
                            f"Precondition failed: Standby lot '{lot['lot_id']}' has iqc_status="
                            f"'{lot['iqc_status']}' (must be PASS)."
                        )
                    }

                cur.execute(
                    """
                    SELECT proposal_id FROM audit.action_proposals
                    WHERE action_name = 'activate_second_source'
                      AND target_id = %s
                      AND payload_json->>'ecn_no' = %s
                      AND status = 'PENDING_CONFIRMATION'
                    LIMIT 1
                    """,
                    (pri, ecn),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "proposal_id": existing["proposal_id"],
                        "status": "PENDING_CONFIRMATION",
                        "duplicate_prevented": True,
                        "next_step_command": f"uv run --offline dao approve-action {existing['proposal_id']}",
                        "note": f"物料 {pri} 的 {ecn} 二供切料已有待审提案 {existing['proposal_id']}。",
                    }

                proposal_id = f"ACT-ECN-{uuid.uuid4().hex[:8].upper()}"
                payload = {
                    "primary_part_id": sub["primary_part_id"],
                    "alt_part_id": sub["alt_part_id"],
                    "standby_lot_id": lot["lot_id"],
                    "ecn_no": sub["ecn_no"],
                    "reason": reason,
                }
                impact = {
                    "primary_part_id": sub["primary_part_id"],
                    "alt_part_id": sub["alt_part_id"],
                    "standby_lot_id": lot["lot_id"],
                    "standby_supplier": lot["supplier_name"],
                    "standby_qty": lot["qty_received"],
                    "ecn_no": sub["ecn_no"],
                    "fai_requirement": "按 SOP-ECN-088 执行 50 片首件试跑且 AOI 良率 >= 98%",
                }
                cur.execute(
                    """
                    INSERT INTO audit.action_proposals
                        (proposal_id, action_name, target_object, target_id, status,
                         payload_json, impact_summary, requested_by)
                    VALUES (%s, %s, %s, %s, 'PENDING_CONFIRMATION', %s::jsonb, %s::jsonb, %s)
                    """,
                    (
                        proposal_id,
                        act_def.name,
                        act_def.target_object,
                        sub["primary_part_id"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(impact, ensure_ascii=False),
                        requested_by,
                    ),
                )
            conn.commit()

        return {
            "proposal_id": proposal_id,
            "action_name": act_def.name,
            "display_name": act_def.display_name,
            "status": "PENDING_CONFIRMATION",
            "requires_human_confirmation": act_def.requires_human_confirmation,
            "payload": payload,
            "impact_summary": impact,
            "next_step_command": f"uv run --offline dao approve-action {proposal_id}",
            "note": f"已通过全部前置校验并起草 {ecn} 二供切料提案，待工艺/质量工程师审批放行。",
        }

    # ------------------------------------------------------------------
    # Phase 2 of Action: Human Approval / Rejection & Dual-DB Write-back
    # ------------------------------------------------------------------
    def list_proposals(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                if status:
                    cur.execute(
                        """
                        SELECT proposal_id, action_name, target_object, target_id, status,
                               payload_json, impact_summary, requested_by, reviewed_by, review_note,
                               execution_result, created_at, reviewed_at
                        FROM audit.action_proposals
                        WHERE UPPER(status) = UPPER(%s)
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (status, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT proposal_id, action_name, target_object, target_id, status,
                               payload_json, impact_summary, requested_by, reviewed_by, review_note,
                               execution_result, created_at, reviewed_at
                        FROM audit.action_proposals
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                return _serialize(cur.fetchall())

    def approve_proposal(
        self,
        proposal_id: str,
        approver: str = "engineer",
        note: str = "Approved via CLI",
    ) -> dict[str, Any]:
        """Atomically execute an approved proposal into PostgreSQL Gold ops tables AND Neo4j Ontology."""
        pid = proposal_id.strip().upper()
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row, autocommit=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM audit.action_proposals WHERE UPPER(proposal_id) = %s FOR UPDATE",
                    (pid,),
                )
                prop = cur.fetchone()
                if not prop:
                    return {"error": f"Proposal '{proposal_id}' not found."}
                if prop["status"] != "PENDING_CONFIRMATION":
                    return {
                        "error": f"Proposal '{prop['proposal_id']}' cannot be approved (current status: {prop['status']})."
                    }

                action_name = prop["action_name"]
                payload = prop["payload_json"]
                exec_result: dict[str, Any] = {}

                if action_name == "create_maintenance_ticket":
                    ticket_id = f"TKT-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
                    cur.execute(
                        """
                        INSERT INTO gold.ops_maintenance_tickets
                            (ticket_id, proposal_id, machine_id, alarm_code,
                             suspected_failure_mode_id, priority, suggested_steps, status, approved_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'OPEN', %s)
                        """,
                        (
                            ticket_id,
                            prop["proposal_id"],
                            payload["machine_id"],
                            payload["alarm_code"],
                            payload["suspected_failure_mode_id"],
                            payload["priority"],
                            json.dumps(payload["suggested_steps"], ensure_ascii=False),
                            approver,
                        ),
                    )
                    self._sync_ticket_to_neo4j(ticket_id, payload, approver)
                    exec_result = {
                        "ticket_id": ticket_id,
                        "machine_id": payload["machine_id"],
                        "pg_table": "gold.ops_maintenance_tickets",
                        "neo4j_synced": True,
                    }

                elif action_name == "quarantine_material_lot":
                    lot_id = payload["lot_id"]
                    cur.execute(
                        "SELECT iqc_status FROM gold.dim_material_lot WHERE lot_id = %s FOR UPDATE",
                        (lot_id,),
                    )
                    lot_row = cur.fetchone()
                    prev_status = lot_row["iqc_status"] if lot_row else "UNKNOWN"

                    quarantine_id = f"QRN-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
                    cur.execute(
                        "UPDATE gold.dim_material_lot SET iqc_status = 'QUARANTINE' WHERE lot_id = %s",
                        (lot_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO gold.ops_lot_quarantines
                            (quarantine_id, proposal_id, lot_id, previous_iqc_status,
                             reason, impacted_work_order_ids, approved_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            quarantine_id,
                            prop["proposal_id"],
                            lot_id,
                            prev_status,
                            payload["reason"],
                            payload.get("impacted_work_order_ids", []),
                            approver,
                        ),
                    )
                    self._sync_quarantine_to_neo4j(lot_id, quarantine_id, payload["reason"])
                    exec_result = {
                        "quarantine_id": quarantine_id,
                        "lot_id": lot_id,
                        "previous_iqc_status": prev_status,
                        "new_iqc_status": "QUARANTINE",
                        "pg_tables_updated": ["gold.dim_material_lot", "gold.ops_lot_quarantines"],
                        "neo4j_synced": True,
                    }

                elif action_name == "hold_unit_sns":
                    unit_sns = list(payload.get("unit_sns") or [])
                    cur.execute(
                        """
                        SELECT unit_sn, quality_status, current_stage
                        FROM gold.dim_unit_sn
                        WHERE unit_sn = ANY(%s)
                        FOR UPDATE
                        """,
                        (unit_sns,),
                    )
                    prev_rows = cur.fetchall()
                    prev_states = {
                        r["unit_sn"]: {
                            "quality_status": r["quality_status"],
                            "current_stage": r["current_stage"],
                        }
                        for r in prev_rows
                    }
                    hold_id = f"HLD-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
                    cur.execute(
                        """
                        UPDATE gold.dim_unit_sn
                        SET quality_status = 'HOLD', current_stage = 'HOLD_QUARANTINE'
                        WHERE unit_sn = ANY(%s)
                        """,
                        (unit_sns,),
                    )
                    cur.execute(
                        """
                        INSERT INTO gold.ops_sn_holds
                            (hold_id, proposal_id, target_scope, reason, held_count,
                             unit_sns_json, previous_states_json, status, approved_by)
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, 'ACTIVE', %s)
                        """,
                        (
                            hold_id,
                            prop["proposal_id"],
                            payload["target_scope"],
                            payload["reason"],
                            len(prev_states),
                            json.dumps(list(prev_states.keys()), ensure_ascii=False),
                            json.dumps(prev_states, ensure_ascii=False),
                            approver,
                        ),
                    )
                    exec_result = {
                        "hold_id": hold_id,
                        "target_scope": payload["target_scope"],
                        "held_count": len(prev_states),
                        "pg_tables_updated": ["gold.dim_unit_sn", "gold.ops_sn_holds"],
                        "rollback_supported": True,
                    }

                elif action_name == "disable_test_fixture":
                    fid = payload["fixture_id"]
                    cur.execute(
                        "SELECT status FROM gold.dim_fixture_slot WHERE fixture_id = %s FOR UPDATE",
                        (fid,),
                    )
                    frow = cur.fetchone()
                    prev_status = frow["status"] if frow else "ACTIVE"
                    lock_id = f"FLK-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
                    cur.execute(
                        "UPDATE gold.dim_fixture_slot SET status = 'LOCKED' WHERE fixture_id = %s",
                        (fid,),
                    )
                    cur.execute(
                        """
                        INSERT INTO gold.ops_fixture_locks
                            (lock_id, proposal_id, fixture_id, previous_status, reason, status, approved_by)
                        VALUES (%s, %s, %s, %s, %s, 'ACTIVE', %s)
                        """,
                        (lock_id, prop["proposal_id"], fid, prev_status, payload["reason"], approver),
                    )
                    self._sync_fixture_lock_to_neo4j(fid, "LOCKED", lock_id, payload["reason"])
                    exec_result = {
                        "lock_id": lock_id,
                        "fixture_id": fid,
                        "previous_status": prev_status,
                        "new_status": "LOCKED",
                        "pg_tables_updated": ["gold.dim_fixture_slot", "gold.ops_fixture_locks"],
                        "neo4j_synced": True,
                    }

                elif action_name == "activate_second_source":
                    switch_id = f"ECN-SW-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
                    cur.execute(
                        """
                        INSERT INTO gold.ops_ecn_switches
                            (switch_id, proposal_id, primary_part_id, alt_part_id,
                             standby_lot_id, ecn_no, reason, status, approved_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'ACTIVE', %s)
                        """,
                        (
                            switch_id,
                            prop["proposal_id"],
                            payload["primary_part_id"],
                            payload["alt_part_id"],
                            payload["standby_lot_id"],
                            payload["ecn_no"],
                            payload["reason"],
                            approver,
                        ),
                    )
                    self._sync_ecn_switch_to_neo4j(
                        payload["primary_part_id"],
                        payload["alt_part_id"],
                        payload["standby_lot_id"],
                        payload["ecn_no"],
                        active=True,
                    )
                    exec_result = {
                        "switch_id": switch_id,
                        "primary_part_id": payload["primary_part_id"],
                        "alt_part_id": payload["alt_part_id"],
                        "standby_lot_id": payload["standby_lot_id"],
                        "ecn_no": payload["ecn_no"],
                        "pg_tables_updated": ["gold.ops_ecn_switches"],
                        "neo4j_synced": True,
                    }
                else:
                    return {"error": f"Unsupported action_name: {action_name}"}

                cur.execute(
                    """
                    UPDATE audit.action_proposals
                    SET status = 'EXECUTED',
                        reviewed_by = %s,
                        review_note = %s,
                        execution_result = %s::jsonb,
                        reviewed_at = NOW()
                    WHERE proposal_id = %s
                    """,
                    (approver, note, json.dumps(exec_result, ensure_ascii=False), prop["proposal_id"]),
                )
            conn.commit()

        return {
            "proposal_id": prop["proposal_id"],
            "action_name": action_name,
            "status": "EXECUTED",
            "approved_by": approver,
            "execution_result": exec_result,
        }

    def reject_proposal(
        self,
        proposal_id: str,
        reason: str,
        reviewer: str = "engineer",
    ) -> dict[str, Any]:
        pid = proposal_id.strip().upper()
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row, autocommit=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT proposal_id, status FROM audit.action_proposals WHERE UPPER(proposal_id) = %s FOR UPDATE",
                    (pid,),
                )
                prop = cur.fetchone()
                if not prop:
                    return {"error": f"Proposal '{proposal_id}' not found."}
                if prop["status"] != "PENDING_CONFIRMATION":
                    return {"error": f"Proposal '{prop['proposal_id']}' is already {prop['status']}."}
                cur.execute(
                    """
                    UPDATE audit.action_proposals
                    SET status = 'REJECTED', reviewed_by = %s, review_note = %s, reviewed_at = NOW()
                    WHERE proposal_id = %s
                    """,
                    (reviewer, reason, prop["proposal_id"]),
                )
            conn.commit()
        return {
            "proposal_id": prop["proposal_id"],
            "status": "REJECTED",
            "reviewed_by": reviewer,
            "reason": reason,
        }

    def rollback_proposal(
        self,
        proposal_id: str,
        operator: str = "engineer",
        reason: str = "Manual compensating rollback",
    ) -> dict[str, Any]:
        """v2.0 Compensating Rollback: Revert an EXECUTED action across PostgreSQL & Neo4j."""
        pid = proposal_id.strip().upper()
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row, autocommit=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM audit.action_proposals WHERE UPPER(proposal_id) = %s FOR UPDATE",
                    (pid,),
                )
                prop = cur.fetchone()
                if not prop:
                    return {"error": f"Proposal '{proposal_id}' not found."}
                if prop["status"] != "EXECUTED":
                    return {
                        "error": f"Proposal '{prop['proposal_id']}' cannot be rolled back (status={prop['status']})."
                    }

                action_name = prop["action_name"]
                payload = prop["payload_json"]
                exec_res = dict(prop["execution_result"] or {})
                rollback_detail: dict[str, Any] = {}

                if action_name == "create_maintenance_ticket":
                    tid = exec_res.get("ticket_id")
                    cur.execute(
                        "UPDATE gold.ops_maintenance_tickets SET status = 'CLOSED' WHERE ticket_id = %s",
                        (tid,),
                    )
                    self._run_neo4j_write(
                        "MATCH (t:MaintenanceTicket {ticket_id: $tid}) SET t.status = 'CLOSED'",
                        tid=tid,
                    )
                    rollback_detail = {"ticket_id": tid, "reverted_status": "CLOSED"}

                elif action_name == "quarantine_material_lot":
                    lot_id = payload["lot_id"]
                    prev_st = exec_res.get("previous_iqc_status", "PASS")
                    cur.execute(
                        "UPDATE gold.dim_material_lot SET iqc_status = %s WHERE lot_id = %s",
                        (prev_st, lot_id),
                    )
                    self._run_neo4j_write(
                        """
                        MATCH (lot:MaterialLot {lot_id: $lot_id})
                        SET lot.iqc_status = $prev_st
                        REMOVE lot.quarantine_id, lot.quarantine_reason
                        """,
                        lot_id=lot_id,
                        prev_st=prev_st,
                    )
                    rollback_detail = {"lot_id": lot_id, "restored_iqc_status": prev_st}

                elif action_name == "hold_unit_sns":
                    hold_id = exec_res.get("hold_id")
                    cur.execute(
                        "SELECT previous_states_json FROM gold.ops_sn_holds WHERE hold_id = %s",
                        (hold_id,),
                    )
                    hrow = cur.fetchone()
                    prev_states = (hrow["previous_states_json"] if hrow else {}) or {}
                    for sn, st in prev_states.items():
                        cur.execute(
                            """
                            UPDATE gold.dim_unit_sn
                            SET quality_status = %s, current_stage = %s
                            WHERE unit_sn = %s
                            """,
                            (st["quality_status"], st["current_stage"], sn),
                        )
                    cur.execute(
                        "UPDATE gold.ops_sn_holds SET status = 'ROLLED_BACK' WHERE hold_id = %s",
                        (hold_id,),
                    )
                    rollback_detail = {"hold_id": hold_id, "restored_sn_count": len(prev_states)}

                elif action_name == "disable_test_fixture":
                    fid = payload["fixture_id"]
                    prev_st = exec_res.get("previous_status", "ACTIVE")
                    lock_id = exec_res.get("lock_id")
                    cur.execute(
                        "UPDATE gold.dim_fixture_slot SET status = %s WHERE fixture_id = %s",
                        (prev_st, fid),
                    )
                    cur.execute(
                        "UPDATE gold.ops_fixture_locks SET status = 'ROLLED_BACK' WHERE lock_id = %s",
                        (lock_id,),
                    )
                    self._sync_fixture_lock_to_neo4j(fid, prev_st, lock_id or "", reason)
                    rollback_detail = {"fixture_id": fid, "restored_status": prev_st}

                elif action_name == "activate_second_source":
                    switch_id = exec_res.get("switch_id")
                    cur.execute(
                        "UPDATE gold.ops_ecn_switches SET status = 'ROLLED_BACK' WHERE switch_id = %s",
                        (switch_id,),
                    )
                    self._sync_ecn_switch_to_neo4j(
                        payload["primary_part_id"],
                        payload["alt_part_id"],
                        payload["standby_lot_id"],
                        payload["ecn_no"],
                        active=False,
                    )
                    rollback_detail = {"switch_id": switch_id, "reverted_active_on_line": False}

                exec_res["rollback"] = {
                    "operator": operator,
                    "reason": reason,
                    "rolled_back_at": datetime.now().isoformat(timespec="seconds"),
                    **rollback_detail,
                }
                cur.execute(
                    """
                    UPDATE audit.action_proposals
                    SET status = 'ROLLED_BACK',
                        review_note = %s,
                        execution_result = %s::jsonb,
                        reviewed_at = NOW()
                    WHERE proposal_id = %s
                    """,
                    (
                        f"ROLLED_BACK by {operator}: {reason}",
                        json.dumps(exec_res, ensure_ascii=False),
                        prop["proposal_id"],
                    ),
                )
            conn.commit()

        return {
            "proposal_id": prop["proposal_id"],
            "action_name": action_name,
            "status": "ROLLED_BACK",
            "operator": operator,
            "rollback_detail": rollback_detail,
        }

    def _run_neo4j_write(self, cypher: str, **params: Any) -> bool:
        owns = self._neo4j_driver is None
        driver = self._neo4j_driver or GraphDatabase.driver(
            self.settings.neo4j_uri,
            auth=(self.settings.neo4j_user, self.settings.neo4j_password),
        )
        try:
            with driver.session() as session:
                session.run(cypher, **params)
            return True
        finally:
            if owns:
                driver.close()

    def _sync_ticket_to_neo4j(self, ticket_id: str, payload: dict[str, Any], approver: str) -> None:
        self._run_neo4j_write(
            """
            MATCH (m:Machine {machine_id: $machine_id})
            MATCH (f:FailureMode {failure_mode_id: $failure_mode_id})
            MERGE (t:MaintenanceTicket {ticket_id: $ticket_id})
            SET t.alarm_code  = $alarm_code,
                t.priority    = $priority,
                t.status      = 'OPEN',
                t.approved_by = $approver,
                t.created_at  = datetime()
            MERGE (t)-[:FOR_MACHINE]->(m)
            MERGE (t)-[:TARGETS_FAILURE]->(f)
            """,
            ticket_id=ticket_id,
            machine_id=payload["machine_id"],
            failure_mode_id=payload["suspected_failure_mode_id"],
            alarm_code=payload["alarm_code"],
            priority=payload["priority"],
            approver=approver,
        )

    def _sync_quarantine_to_neo4j(self, lot_id: str, quarantine_id: str, reason: str) -> None:
        self._run_neo4j_write(
            """
            MATCH (lot:MaterialLot {lot_id: $lot_id})
            SET lot.iqc_status        = 'QUARANTINE',
                lot.quarantine_id     = $quarantine_id,
                lot.quarantine_reason = $reason
            WITH lot
            OPTIONAL MATCH (f:FailureMode {failure_mode_id: 'FM-PMIC-DEFECT'})
            FOREACH (_ IN CASE WHEN f IS NOT NULL AND lot.part_id = 'MAT-IC-PM8550' THEN [1] ELSE [] END |
                MERGE (lot)-[sc:SUSPECTED_CAUSE_OF]->(f)
                SET sc.status = 'CONFIRMED'
            )
            """,
            lot_id=lot_id,
            quarantine_id=quarantine_id,
            reason=reason,
        )

    def _sync_fixture_lock_to_neo4j(
        self, fixture_id: str, status: str, lock_id: str, reason: str
    ) -> None:
        self._run_neo4j_write(
            """
            MATCH (f:FixtureSlot {fixture_id: $fixture_id})
            SET f.status      = $status,
                f.lock_id     = $lock_id,
                f.lock_reason = $reason
            """,
            fixture_id=fixture_id,
            status=status,
            lock_id=lock_id,
            reason=reason,
        )

    def _sync_ecn_switch_to_neo4j(
        self,
        primary_part_id: str,
        alt_part_id: str,
        standby_lot_id: str,
        ecn_no: str,
        active: bool,
    ) -> None:
        self._run_neo4j_write(
            """
            MATCH (alt:Part {part_id: $alt_part_id})-[r:SUBSTITUTE_FOR]->(pri:Part {part_id: $primary_part_id})
            WHERE r.ecn_no = $ecn_no
            SET r.active_on_line     = $active,
                r.active_standby_lot = CASE WHEN $active THEN $standby_lot_id ELSE NULL END
            """,
            primary_part_id=primary_part_id,
            alt_part_id=alt_part_id,
            standby_lot_id=standby_lot_id,
            ecn_no=ecn_no,
            active=active,
        )

    # ------------------------------------------------------------------
    # Interaction Trace Inspection & Human Feedback Evolution Loop
    # ------------------------------------------------------------------
    def list_traces(
        self,
        limit: int = 15,
        mode: str | None = None,
        only_annotated: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if mode:
            clauses.append("agent_mode = %s")
            params.append(mode)
        if only_annotated:
            clauses.append("human_feedback IS NOT NULL AND human_feedback <> ''")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT trace_id, session_id, agent_mode, question,
                           jsonb_array_length(tool_calls_json) AS tool_call_count,
                           latency_ms, human_feedback, created_at
                    FROM audit.interaction_trace
                    {where_sql}
                    ORDER BY trace_id DESC
                    LIMIT %s
                    """,
                    params,
                )
                return _serialize(cur.fetchall())

    def add_trace_feedback(self, trace_id: int, feedback: str) -> dict[str, Any]:
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE audit.interaction_trace
                    SET human_feedback = %s
                    WHERE trace_id = %s
                    RETURNING trace_id, question, agent_mode, human_feedback
                    """,
                    (feedback.strip(), trace_id),
                )
                row = cur.fetchone()
        if not row:
            return {"error": f"Trace ID {trace_id} not found."}
        return _serialize(dict(row))

    def export_feedback_backlog(self, output_path: Path | None = None) -> dict[str, Any]:
        """Export human-annotated traces into YAML candidates for updating ontology/*.yaml & evals/."""
        out = output_path or (PROJECT_ROOT / "evals" / "results" / "feedback_backlog.yaml")
        out.parent.mkdir(parents=True, exist_ok=True)
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT trace_id, session_id, agent_mode, question,
                           tool_calls_json, final_answer, human_feedback, created_at
                    FROM audit.interaction_trace
                    WHERE human_feedback IS NOT NULL AND human_feedback <> ''
                    ORDER BY trace_id DESC
                    """
                )
                rows = _serialize(cur.fetchall())

        doc = {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "total_annotated_traces": len(rows),
            "purpose": "用于定期审阅工程师纠偏记录，反哺更新 ontology/metrics.yaml、objects.yaml 及 evals 评测题集",
            "items": rows,
        }
        out.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return {"exported_count": len(rows), "output_path": str(out)}

    def synthesize_feedback_draft_patches(self, limit: int = 30) -> dict[str, Any]:
        """v2.0 Self-Evolving Loop: Convert human-annotated Traces into Studio DRAFT patch candidates."""
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT trace_id, session_id, agent_mode, question, human_feedback, created_at
                    FROM audit.interaction_trace
                    WHERE human_feedback IS NOT NULL AND human_feedback <> ''
                    ORDER BY trace_id DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                rows = _serialize(cur.fetchall())

        patches: list[dict[str, Any]] = []
        for row in rows:
            fb = str(row.get("human_feedback") or "")
            fb_upper = fb.upper()
            if any(k in fb_upper for k in ("FPY", "OEE", "RTY", "MTBF", "指标", "口径", "过滤", "剔除")):
                target_file = "ontology/metrics.yaml"
                patch_type = "METRIC_GOVERNANCE_PATCH"
                suggested_action = "在 Ontology Studio 指标抽屉补充 mandatory_filters 或 pitfall_note 口径说明"
            elif any(k in fb_upper for k in ("别名", "料号", "治具", "对象", "关系", "FIX", "NOZZLE", "SN")):
                target_file = "ontology/objects.yaml"
                patch_type = "OBJECT_OR_ALIAS_PATCH"
                suggested_action = "在 Ontology Studio 元模型画布新增/完善对象属性、主数据别名或关系映射"
            elif any(k in fb_upper for k in ("SOP", "ECN", "阈值", "手册", "8D", "报警")):
                target_file = "data/sops/"
                patch_type = "KNOWLEDGE_CORPUS_PATCH"
                suggested_action = "补充对应 SOP/OEM 手册切片并执行 dao ingest-sops 增量重建三路索引"
            else:
                target_file = "ontology/functions.yaml"
                patch_type = "REASONING_RULE_PATCH"
                suggested_action = "沉淀为本体计算函数规则或追加至 evals/v2_benchmark.yaml 回归评测题"

            patches.append(
                {
                    "patch_id": f"DRAFT-FB-{row['trace_id']}",
                    "status": "DRAFT",
                    "source_trace_id": row["trace_id"],
                    "patch_type": patch_type,
                    "target_file": target_file,
                    "question": row["question"],
                    "human_feedback": fb,
                    "suggested_studio_action": suggested_action,
                    "created_at": row["created_at"],
                }
            )

        return {
            "total_draft_patches": len(patches),
            "status": "DRAFT_INBOX",
            "patches": patches,
        }
