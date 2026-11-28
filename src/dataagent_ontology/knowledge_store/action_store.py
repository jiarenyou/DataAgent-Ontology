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
            SET lot.iqc_status    = 'QUARANTINE',
                lot.quarantine_id = $quarantine_id,
                lot.quarantine_reason = $reason
            WITH lot
            OPTIONAL MATCH (lot)-[sc:SUSPECTED_CAUSE_OF]->(:FailureMode)
            SET sc.status = 'CONFIRMED'
            """,
            lot_id=lot_id,
            quarantine_id=quarantine_id,
            reason=reason,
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
