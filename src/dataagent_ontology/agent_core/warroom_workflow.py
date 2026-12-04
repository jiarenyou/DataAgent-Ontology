"""Event-Driven Proactive War-Room Investigation State Machine (v2.0).

Deterministic 6-stage industrial triage pipeline (Palantir AIP Automate + Anthropic Workflow):
  Stage 1: DATA_QUALITY_GATE  -> verifies Gold/Silver contracts before trusting metrics/4M1E
  Stage 2: CAUSAL_4M1E        -> runs exact Fisher/Chi2 statistical attribution over 10k+ UnitSNs
  Stage 3: HYBRID_GRAPHRAG    -> retrieves grounded SOP / OEM Manual / ECN / 8D citations
  Stage 4: WHATIF_SANDBOX     -> quantifies 3 containment scenarios (cost / delay / kitting / risk)
  Stage 5: REPORT_8D_VERIFIER -> compiles structured 8D War-Room brief + deterministic Fact Verifier
  Stage 6: AUTO_DRAFT_ACTIONS -> drafts PENDING_CONFIRMATION Kinetic Actions (never auto-executes!)
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from dataagent_ontology.agent_core.verifier import verify_grounded_response
from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.data_quality import run_data_quality_checks
from dataagent_ontology.functions.commonality_4m1e import run_4m1e_commonality
from dataagent_ontology.functions.whatif_simulator import simulate_mitigation_scenarios
from dataagent_ontology.knowledge_store.action_store import ActionStore
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import OntologyRegistry
from dataagent_ontology.streaming.iot_producer import generate_telemetry_events
from dataagent_ontology.streaming.spc_engine import evaluate_spc_window

WARROOM_CASES_DDL = """
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS audit.investigation_cases (
    case_id                TEXT PRIMARY KEY,
    preset_id              TEXT,
    trigger_type           TEXT NOT NULL,
    trigger_title          TEXT NOT NULL,
    trigger_summary        TEXT NOT NULL,
    status                 TEXT NOT NULL DEFAULT 'OPEN',
    verdict_code           TEXT,
    dq_gate_json           JSONB NOT NULL,
    spc_snapshot_json      JSONB DEFAULT '{}'::jsonb,
    attribution_json       JSONB NOT NULL,
    whatif_json            JSONB NOT NULL,
    rag_evidence_json      JSONB NOT NULL,
    report_8d_md           TEXT NOT NULL,
    verification_json      JSONB NOT NULL,
    drafted_proposals_json JSONB NOT NULL,
    stage_trace_json       JSONB NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

WARROOM_PRESETS: dict[str, dict[str, Any]] = {
    "case1_material_killer": {
        "preset_id": "case1_material_killer",
        "trigger_type": "YIELD_ZSCORE_DROP",
        "trigger_title": "FATP-L01 良率骤降战情（真来料杀手 Case 1）",
        "trigger_summary": "FATP-L01 2026-11-26 白班一次良率 Z-Score 跌破 -3.0（WO-202611-108 上电过流集中爆发）",
        "line_id": "FATP-L01",
        "work_order_id": "WO-202611-108",
        "station_type": "FCT",
        "date_from": "2026-11-26",
        "date_to": "2026-11-26",
        "rag_query": "PMIC 过流 850mA 引脚氧化 QUARANTINE ECN-2026-088 首件 50片 SOP-FCT-001 SOP-PMIC-001 SOP-ECN-088",
        "rag_entity": "MAT-IC-PM8550",
    },
    "case2_fixture_false_kill": {
        "preset_id": "case2_fixture_false_kill",
        "trigger_type": "FCT_OVERCURRENT_SPIKE",
        "trigger_title": "FATP-L01 FCT 过流预警战情（治具误杀陷阱 Case 2）",
        "trigger_summary": "FATP-L01 2026-11-27 白班 WO-202611-107 出现 FCT 过流误报波峰，需紧急判别是来料缺陷还是治具探针磨损",
        "line_id": "FATP-L01",
        "work_order_id": "WO-202611-107",
        "station_type": "FCT",
        "date_from": "2026-11-27",
        "date_to": "2026-11-27",
        "rag_query": "FCT 上电过流 850mA 治具探针 MAN-FCT-KEYSIGHT SOP-FCT-001",
        "rag_entity": "FATP-L01-FCT01",
    },
    "case3_spc_cavity_drift": {
        "preset_id": "case3_spc_cavity_drift",
        "trigger_type": "SPC_CPK_NELSON_DRIFT",
        "trigger_title": "SMT-L01 回流焊温区4 软漂移战情（SPC+穴位杀手 Case 3）",
        "trigger_summary": "SMT-L01-RF01 温区4 在未超 253°C 硬红线前触发 Nelson 规则 2/3 与 CPK < 1.20 预警，联动排查 WO-202611-103 AOI 虚焊",
        "line_id": "SMT-L01",
        "work_order_id": "WO-202611-103",
        "station_type": "AOI",
        "date_from": "2026-11-23",
        "date_to": "2026-11-23",
        "rag_query": "回流焊 温区4 245°C 氮气 800ppm BGA 虚焊 X-Ray 3片 SOP-RF-001 MAN-RF-HELLER1913",
        "rag_entity": "SMT-L01-RF01",
        "run_spc_simulation": True,
    },
}


def ensure_warroom_tables(settings: Settings) -> None:
    with psycopg.connect(settings.postgres_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('audit.investigation_cases')")
            if cur.fetchone()[0] is not None:
                return
            try:
                cur.execute(WARROOM_CASES_DDL)
            except psycopg.errors.UniqueViolation:
                # Safe under concurrent first-time CREATE TABLE IF NOT EXISTS race
                pass


def _serialize(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_serialize(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    return obj


class WarRoomWorkflowEngine:
    """Deterministic, zero-hallucination proactive Investigation Case generator & store."""

    def __init__(
        self,
        settings: Settings,
        ontology: OntologyRegistry,
        pg_store: PostgresKnowledgeStore,
        neo4j_store: Neo4jKnowledgeStore,
        rag_store: HybridGraphRAGStore | None = None,
        action_store: ActionStore | None = None,
        init_tables: bool = True,
    ) -> None:
        self.settings = settings
        self.ontology = ontology
        self.pg = pg_store
        self.neo4j = neo4j_store
        self.rag = rag_store
        self.actions = action_store or ActionStore(settings, ontology, neo4j_driver=neo4j_store.driver)
        if init_tables:
            ensure_warroom_tables(settings)

    def _collect_rag_evidence(self, query: str, entity_id: str | None) -> list[dict[str, Any]]:
        """Retrieve grounded SOP/Manual/ECN chunks via lexical + Neo4j graph (zero LLM/embedding dependency)."""
        if self.rag is None:
            return []
        lex_hits = self.rag.lexical_search(query, top_k=5)
        graph_docs = self.rag._graph_expand_doc_ids([entity_id] if entity_id else [])
        graph_ids = {g["doc_id"] for g in graph_docs}
        out: list[dict[str, Any]] = []
        seen_docs: set[str] = set()
        for h in lex_hits:
            did = h["doc_id"]
            if did in seen_docs:
                continue
            seen_docs.add(did)
            sec = (h.get("section_title") or "正文").strip()
            out.append(
                {
                    "doc_id": did,
                    "doc_title": h.get("doc_title"),
                    "doc_type": h.get("doc_type"),
                    "section_title": sec,
                    "citation_tag": f"[{did} § {sec}]",
                    "graph_anchored": did in graph_ids,
                    "excerpt": (h.get("content") or "")[:240],
                }
            )
            if len(out) >= 4:
                break
        return out

    def run_investigation(
        self,
        *,
        preset_id: str | None = None,
        trigger_type: str = "MANUAL_WARROOM_TRIGGER",
        trigger_title: str | None = None,
        trigger_summary: str | None = None,
        line_id: str | None = None,
        work_order_id: str | None = None,
        station_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        auto_draft_actions: bool = True,
    ) -> dict[str, Any]:
        """Execute the 6-stage deterministic War-Room investigation state machine and persist case."""
        preset = WARROOM_PRESETS.get(preset_id or "")
        if preset_id and preset is None:
            return {"error": f"Unknown preset_id '{preset_id}'. Available: {sorted(WARROOM_PRESETS)}"}

        if preset:
            trigger_type = preset["trigger_type"]
            trigger_title = trigger_title or preset["trigger_title"]
            trigger_summary = trigger_summary or preset["trigger_summary"]
            line_id = line_id or preset.get("line_id")
            work_order_id = work_order_id or preset.get("work_order_id")
            station_type = station_type or preset.get("station_type")
            date_from = date_from or preset.get("date_from")
            date_to = date_to or preset.get("date_to")
            rag_query = preset["rag_query"]
            rag_entity = preset.get("rag_entity")
            run_spc_sim = bool(preset.get("run_spc_simulation"))
        else:
            trigger_title = trigger_title or f"主动质量战情调查 ({work_order_id or line_id or 'ALL'})"
            trigger_summary = trigger_summary or "由产线异常事件自动触发 4M1E 归因与 What-If 围堵评估"
            rag_query = f"{line_id or ''} {work_order_id or ''} SOP 排查 围堵 隔离"
            rag_entity = line_id
            run_spc_sim = False

        stage_trace: list[dict[str, Any]] = []

        # --- Stage 0 (optional): SPC Drift Snapshot ---
        spc_snapshot: dict[str, Any] = {}
        if run_spc_sim:
            sim_events = generate_telemetry_events(ticks=9, fault_type="reflow_spc_drift")
            z4_vals = [e["param_value"] for e in sim_events if e["param_name"] == "zone4_temp_c"]
            spc_snapshot = {
                "machine_id": "SMT-L01-RF01",
                "param_name": "zone4_temp_c",
                "unit": "°C",
                "series": z4_vals,
                **evaluate_spc_window(z4_vals, usl=253.0, lsl=237.0, target=245.0),
            }
            stage_trace.append(
                {
                    "stage": "SPC_DRIFT_DETECTION",
                    "status": spc_snapshot["spc_status"],
                    "detail": f"SMT-L01-RF01 zone4_temp_c CPK={spc_snapshot['cpk']} (max={spc_snapshot['max_val']}°C < 253°C 红线)",
                }
            )

        # --- Stage 1: Data Quality Contract Gate ---
        dq_gate = run_data_quality_checks(self.settings, scope="unit_sn")
        stage_trace.append(
            {
                "stage": "DATA_QUALITY_GATE",
                "status": dq_gate["overall_status"],
                "detail": f"{dq_gate['passed_checks']}/{dq_gate['total_checks']} 项数仓数据契约通过",
            }
        )

        # --- Stage 2: 4M1E UnitSN Statistical Commonality Attribution ---
        attribution = run_4m1e_commonality(
            self.settings,
            line_id=line_id,
            work_order_id=work_order_id,
            station_type=station_type,
            date_from=date_from,
            date_to=date_to,
            include_dq_gate=False,
        )
        verdict_code = attribution.get("verdict_code", "INCONCLUSIVE_OR_BASELINE")
        top_suspect = attribution.get("top_suspect") or {}
        stage_trace.append(
            {
                "stage": "CAUSAL_4M1E",
                "status": verdict_code,
                "detail": (
                    f"Top={top_suspect.get('value', '-')} (p={top_suspect.get('p_value', '-')}, "
                    f"Lift={top_suspect.get('relative_risk', '-')}x)"
                ),
            }
        )

        # --- Stage 3: Hybrid GraphRAG SOP / Manual / ECN Evidence ---
        rag_evidence = self._collect_rag_evidence(rag_query, rag_entity)
        stage_trace.append(
            {
                "stage": "HYBRID_GRAPHRAG",
                "status": "OK",
                "detail": f"召回 {len(rag_evidence)} 份受控工业文档证据：" + ", ".join(r["doc_id"] for r in rag_evidence),
            }
        )

        # --- Stage 4: What-If Operational Decision Sandbox ---
        sim_kwargs: dict[str, Any] = {}
        if verdict_code == "MATERIAL_KILLER":
            sim_type = "MATERIAL_KILLER"
            sim_kwargs["lot_id"] = top_suspect.get("value")
        elif verdict_code == "FIXTURE_KILLER":
            sim_type = "FIXTURE_KILLER"
            sim_kwargs["fixture_id"] = top_suspect.get("value")
            sim_kwargs["work_order_id"] = work_order_id
        else:
            sim_type = "CAVITY_PROCESS_KILLER"
            sim_kwargs["machine_id"] = "SMT-L01-RF01"
            cav_val = str(top_suspect.get("value", "CAVITY-2"))
            sim_kwargs["panel_cavity"] = int(cav_val.replace("CAVITY-", "")) if cav_val.startswith("CAVITY-") else 2

        whatif = simulate_mitigation_scenarios(self.settings, scenario_type=sim_type, **sim_kwargs)
        stage_trace.append(
            {
                "stage": "WHATIF_SANDBOX",
                "status": whatif.get("recommended_option_id", "N/A"),
                "detail": whatif.get("decision_rationale", ""),
            }
        )

        # --- Stage 5: Auto-Draft HITL Action Proposals (Strictly PENDING_CONFIRMATION) ---
        drafted_proposals: list[dict[str, Any]] = []
        if auto_draft_actions and self.actions is not None:
            if verdict_code == "MATERIAL_KILLER":
                lot_val = top_suspect.get("value", "LOT-PM8550-2611B")
                p1 = self.actions.propose_lot_quarantine(
                    lot_id=lot_val,
                    reason=f"[WarRoom 4M1E] {attribution['verdict_summary']}",
                    impacted_work_order_ids=whatif.get("context", {}).get("impacted_work_order_ids"),
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p1:
                    drafted_proposals.append(p1)
                ctx = whatif.get("context", {})
                p2 = self.actions.propose_activate_second_source(
                    primary_part_id=ctx.get("part_id", "MAT-IC-PM8550"),
                    alt_part_id=ctx.get("alt_part_id", "MAT-IC-PM8550-ALT"),
                    standby_lot_id=ctx.get("alt_lot_id", "LOT-PM8550ALT-2611A"),
                    ecn_no=ctx.get("ecn_no", "ECN-2026-088"),
                    reason=f"[WarRoom What-If OPT-B] 隔离 {lot_val} 后按 ECN 切二供保 P0 交期",
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p2:
                    drafted_proposals.append(p2)
                p3 = self.actions.propose_hold_unit_sns(
                    reason=f"[WarRoom SN精准围堵] 锁定已消费异常批次 {lot_val} 的暴露单机 SN",
                    scope_lot_id=lot_val,
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p3:
                    drafted_proposals.append(p3)

            elif verdict_code == "FIXTURE_KILLER":
                # ANTI-FALSE-KILL POLICY: NEVER draft quarantine_material_lot!
                fix_val = top_suspect.get("value", "FIX-FCT01-S3")
                p1 = self.actions.propose_disable_test_fixture(
                    fixture_id=fix_val,
                    reason=f"[WarRoom 4M1E 防误杀] {attribution['verdict_summary']}",
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p1:
                    drafted_proposals.append(p1)
                p2 = self.actions.propose_hold_unit_sns(
                    reason=f"[WarRoom 治具复测围堵] 仅锁定经 {fix_val} 槽位测试的暴露 SN 执行复测",
                    scope_fixture_id=fix_val,
                    scope_work_order_id=work_order_id,
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p2:
                    drafted_proposals.append(p2)

            elif verdict_code == "CAVITY_PROCESS_KILLER":
                cav_num = sim_kwargs.get("panel_cavity", 2)
                p1 = self.actions.propose_maintenance_ticket(
                    machine_id="SMT-L01-RF01",
                    alarm_code="ALM-TEMP-05",
                    suspected_failure_mode_id="FM-BGA-COLD-SOLDER",
                    priority="P1",
                    suggested_steps=[
                        "校验回流焊 SMT-L01-RF01 温区 4 热电偶与横向温场均匀性（目标 245°C）",
                        "确认氮气氧含量低于 800 ppm，排查拼板边缘第 2 穴受热偏移",
                        "调机后连续试跑 3 片首件主板通过 X-Ray 放行（SOP-RF-001）",
                    ],
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p1:
                    drafted_proposals.append(p1)
                p2 = self.actions.propose_hold_unit_sns(
                    reason=f"[WarRoom 穴位精准围堵] 仅拦截 {work_order_id or 'WO-202611-103'} 第 {cav_num} 穴 SN 做 X-Ray 复检",
                    scope_work_order_id=work_order_id or "WO-202611-103",
                    scope_cavity=cav_num,
                    requested_by="warroom_agent",
                )
                if "proposal_id" in p2:
                    drafted_proposals.append(p2)

        stage_trace.append(
            {
                "stage": "AUTO_DRAFT_ACTIONS",
                "status": f"{len(drafted_proposals)}_DRAFTED",
                "detail": "起草受控待审提案（PENDING_CONFIRMATION），等待工程师人工拍板执行",
            }
        )

        # --- Stage 6: Compile 8D War-Room Report & Run Deterministic Fact Verifier ---
        citations_md = "\n".join(
            f"- {r['citation_tag']}（{r['doc_title']}）" for r in rag_evidence
        ) or "- 暂无关联文档切片"

        sn_c = attribution.get("sn_containment", {})
        report_8d_md = (
            f"### D1-D2 问题触发与数据质量门禁\n"
            f"- **触发事件**：{trigger_summary}\n"
            f"- **数据质量契约门禁**：`{dq_gate['overall_status']}`（{dq_gate['passed_checks']}/{dq_gate['total_checks']} 通过）\n\n"
            f"### D4 4M1E 统计学共性归因结论\n"
            f"- **判定类型**：`{verdict_code}`\n"
            f"- **核心结论**：{attribution.get('verdict_summary', '-')}\n"
            f"- **防误杀核查**：{attribution.get('anti_false_kill_check', {}).get('explanation', '-')}\n"
            f"- **精准 SN 暴露面**：异常 FAIL `{sn_c.get('failed_sn_count', 0)}` 台 · 同因子风险 PASS `{sn_c.get('at_risk_passed_sn_count', 0)}` 台 · 合计 `{sn_c.get('total_exposed_sn_count', 0)}` 台\n\n"
            f"### D3 What-If 围堵决策沙盘推荐\n"
            f"- **推荐方案**：`{whatif.get('recommended_option_id')}` — {whatif.get('recommended_title')}\n"
            f"- **量化理由**：{whatif.get('decision_rationale', '-')}\n\n"
            f"### 受控工业知识证据引用\n"
            f"{citations_md}\n"
        )

        evidence_bundle = {
            "trigger_summary": trigger_summary,
            "attribution": attribution,
            "whatif": whatif,
            "rag_evidence": rag_evidence,
            "spc_snapshot": spc_snapshot,
            "drafted_proposals": drafted_proposals,
        }
        verification = verify_grounded_response(
            report_8d_md,
            evidence_bundle,
            verdict_code=verdict_code,
            drafted_actions=drafted_proposals,
        )
        stage_trace.append(
            {
                "stage": "FACT_VERIFIER",
                "status": verification["status"],
                "detail": f"事实与防误杀核验 {verification['checks_passed']}/{verification['checks_total']} 通过",
            }
        )

        case_id = f"CASE-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        with psycopg.connect(self.settings.postgres_dsn, autocommit=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit.investigation_cases
                        (case_id, preset_id, trigger_type, trigger_title, trigger_summary,
                         status, verdict_code, dq_gate_json, spc_snapshot_json,
                         attribution_json, whatif_json, rag_evidence_json,
                         report_8d_md, verification_json, drafted_proposals_json, stage_trace_json)
                    VALUES (%s, %s, %s, %s, %s, 'OPEN', %s, %s::jsonb, %s::jsonb,
                            %s::jsonb, %s::jsonb, %s::jsonb, %s, %s::jsonb, %s::jsonb, %s::jsonb)
                    """,
                    (
                        case_id,
                        preset_id,
                        trigger_type,
                        trigger_title,
                        trigger_summary,
                        verdict_code,
                        json.dumps(dq_gate, ensure_ascii=False, default=str),
                        json.dumps(spc_snapshot, ensure_ascii=False, default=str),
                        json.dumps(attribution, ensure_ascii=False, default=str),
                        json.dumps(whatif, ensure_ascii=False, default=str),
                        json.dumps(rag_evidence, ensure_ascii=False, default=str),
                        report_8d_md,
                        json.dumps(verification, ensure_ascii=False, default=str),
                        json.dumps(drafted_proposals, ensure_ascii=False, default=str),
                        json.dumps(stage_trace, ensure_ascii=False, default=str),
                    ),
                )
            conn.commit()

        return {
            "case_id": case_id,
            "preset_id": preset_id,
            "trigger_type": trigger_type,
            "trigger_title": trigger_title,
            "trigger_summary": trigger_summary,
            "status": "OPEN",
            "verdict_code": verdict_code,
            "dq_gate": dq_gate,
            "spc_snapshot": spc_snapshot,
            "attribution": attribution,
            "whatif": whatif,
            "rag_evidence": rag_evidence,
            "report_8d_md": report_8d_md,
            "verification": verification,
            "drafted_proposals": drafted_proposals,
            "stage_trace": stage_trace,
        }

    def list_cases(self, limit: int = 20) -> list[dict[str, Any]]:
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT case_id, preset_id, trigger_type, trigger_title, trigger_summary,
                           status, verdict_code, verification_json, drafted_proposals_json,
                           created_at
                    FROM audit.investigation_cases
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return _serialize(cur.fetchall())

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM audit.investigation_cases WHERE UPPER(case_id) = UPPER(%s)",
                    (case_id.strip(),),
                )
                row = cur.fetchone()
                return _serialize(dict(row)) if row else None
