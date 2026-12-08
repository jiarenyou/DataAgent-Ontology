"""FastAPI Backend serving REST APIs and the Phase 4 Interactive Ontology Workbench UI.

Uses FastAPI lifespan with singleton AppRuntime (shared Neo4j Driver, single YAML parse,
no per-request DDL), multi-turn conversation support, and health checks.
"""

from __future__ import annotations

import json
import re
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psycopg
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dataagent_ontology.agent_core.baseline_text2sql import BaselineText2SQLAgent
from dataagent_ontology.agent_core.baseline_vector_rag import BaselineVectorRAGAgent
from dataagent_ontology.agent_core.ontology_agent import OntologyAgent
from dataagent_ontology.config import ONTOLOGY_DIR, PROJECT_ROOT, get_settings
from dataagent_ontology.data_pipeline.declarative_neo4j_sync import (
    run_declarative_incremental_sync,
)
from dataagent_ontology.ontology_loader import load_ontology
from dataagent_ontology.runtime import AppRuntime
from dataagent_ontology.studio_service import (
    certify_and_write_ontology,
    export_studio_ontology,
    generate_ai_draft,
    inspect_warehouse_schema,
    validate_candidate_ontology,
)

WEB_DIR = PROJECT_ROOT / "apps" / "web"
GUIDE_DOCS_DIR = PROJECT_ROOT / "docs" / "guide"
EVAL_RESULTS_DIR = PROJECT_ROOT / "evals" / "results"
_PROPOSAL_ID_RE = re.compile(r"\bACT-(?:MT|LQ)-[A-Z0-9]{8}\b")
_GUIDE_SLUG_RE = re.compile(r"^[a-z0-9-]+$")
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _slugify_heading(text: str, idx: int) -> str:
    clean = re.sub(r"[`*_~]", "", text).strip().lower()
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", clean).strip("-")
    return slug or f"sec-{idx}"


def _parse_guide_markdown(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    meta: dict[str, Any] = {}
    body = raw
    m = _FRONTMATTER_RE.match(raw)
    if m:
        parsed = yaml.safe_load(m.group(1))
        if isinstance(parsed, dict):
            meta = parsed
        body = raw[m.end() :]

    slug = str(meta.get("slug") or path.stem)
    toc: list[dict[str, Any]] = []
    in_fence = False
    seen_ids: dict[str, int] = {}
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        hm = re.match(r"^(#{2,3})\s+(.+?)\s*$", stripped)
        if hm:
            level = len(hm.group(1))
            title_text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", hm.group(2)).strip()
            base_id = _slugify_heading(title_text, len(toc) + 1)
            cnt = seen_ids.get(base_id, 0)
            seen_ids[base_id] = cnt + 1
            anchor_id = base_id if cnt == 0 else f"{base_id}-{cnt + 1}"
            toc.append({"level": level, "title": title_text, "id": anchor_id})

    return {
        "slug": slug,
        "order": int(meta.get("order", 99)),
        "group": str(meta.get("group") or "使用指南"),
        "title": str(meta.get("title") or path.stem),
        "summary": str(meta.get("summary") or ""),
        "primary_action_label": str(meta.get("primary_action_label") or "进入工作台"),
        "primary_action_href": str(meta.get("primary_action_href") or "/?ws=warroom"),
        "source_path": f"docs/guide/{path.name}",
        "toc": toc,
        "markdown": body.strip(),
    }


def _load_all_guide_docs() -> list[dict[str, Any]]:
    if not GUIDE_DOCS_DIR.exists():
        return []
    docs = [
        _parse_guide_markdown(p)
        for p in sorted(GUIDE_DOCS_DIR.glob("*.md"))
        if not p.name.startswith(".")
    ]
    docs.sort(key=lambda d: (d["order"], d["slug"]))
    return docs

_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="6" fill="#0F172A"/>'
    '<text x="16" y="21" text-anchor="middle" font-family="monospace" '
    'font-size="13" font-weight="700" fill="#FFFFFF">DO</text></svg>'
)


class ChatTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    mode: str = Field(default="ontology", pattern="^(ontology|baseline|vector_rag)$")
    history: list[ChatTurn] = Field(default_factory=list)


class ApproveRequest(BaseModel):
    approver: str = "engineer"
    note: str = "Approved via Ontology Workbench UI"


class RejectRequest(BaseModel):
    reviewer: str = "engineer"
    reason: str = Field(min_length=1)


class FeedbackRequest(BaseModel):
    feedback: str = Field(min_length=1)


class StreamSimRequest(BaseModel):
    fault_type: str = Field(
        default="reflow_overtemp",
        pattern="^(none|reflow_overtemp|reflow_spc_drift|mounter_vacuum|fct_overcurrent)$",
    )
    ticks: int = Field(default=5, ge=1, le=20)


class WarRoomTriggerRequest(BaseModel):
    preset_id: str | None = None
    line_id: str | None = None
    work_order_id: str | None = None
    station_type: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    auto_draft_actions: bool = True


class StreamToggleRequest(BaseModel):
    action: str = Field(pattern="^(start|stop)$")


class StudioAiDraftRequest(BaseModel):
    tables: list[str] = Field(default_factory=list)
    hint: str = ""
    table_schemas: list[dict[str, Any]] | None = None


class StudioValidateRequest(BaseModel):
    objects: list[dict[str, Any]]
    relations: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    check_db: bool = True


class StudioCertifyRequest(BaseModel):
    objects: list[dict[str, Any]]
    relations: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    check_db: bool = True
    sync_neo4j: bool = False
    sync_object_names: list[str] | None = None
    sync_relation_names: list[str] | None = None


class StudioSyncNeo4jRequest(BaseModel):
    object_names: list[str] | None = None
    relation_names: list[str] | None = None


_STREAMING_SERVICES = ("redpanda", "flink-jobmanager", "flink-taskmanager")
_STREAMING_CONTAINERS = {
    "redpanda": "dao-redpanda",
    "flink_jobmanager": "dao-flink-jm",
    "flink_taskmanager": "dao-flink-tm",
}


def _inspect_streaming_containers() -> dict[str, Any]:
    """Query live Docker status for the 3 fixed streaming containers."""
    statuses: dict[str, str] = {}
    for key, cname in _STREAMING_CONTAINERS.items():
        try:
            proc = subprocess.run(
                ["docker", "inspect", "--format", "{{.State.Status}}", cname],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            statuses[key] = proc.stdout.strip() if proc.returncode == 0 else "stopped"
        except Exception:  # noqa: BLE001
            statuses[key] = "unknown"

    running_count = sum(1 for st in statuses.values() if st == "running")
    return {
        "running": statuses.get("redpanda") == "running",
        "all_running": running_count == len(_STREAMING_CONTAINERS),
        "running_count": running_count,
        "total_count": len(_STREAMING_CONTAINERS),
        "services": statuses,
    }


def create_app(
    ontology_dir: Path | None = None,
    runtime: AppRuntime | None = None,
) -> FastAPI:
    target_ontology_dir = ontology_dir or ONTOLOGY_DIR
    runtime_box: dict[str, AppRuntime] = {}
    if runtime is not None:
        runtime_box["rt"] = runtime

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if "rt" not in runtime_box:
            rt = AppRuntime.create(ensure_action_tables=True, ontology_dir=target_ontology_dir)
            runtime_box["rt"] = rt
            created_here = True
        else:
            rt = runtime_box["rt"]
            created_here = False
        try:
            yield
        finally:
            if created_here:
                rt.close()
                runtime_box.clear()

    def get_rt() -> AppRuntime:
        if "rt" not in runtime_box:
            runtime_box["rt"] = AppRuntime.create(
                ensure_action_tables=True,
                ontology_dir=target_ontology_dir,
            )
        return runtime_box["rt"]

    app = FastAPI(
        title="DataAgent-Ontology Workbench API",
        version="1.0.0",
        description="Smartphone Manufacturing Data + Ontology + Hybrid GraphRAG + Kinetic Actions",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def disable_static_cache(request, call_next):
        response = await call_next(request)
        if request.url.path in ("/", "/intro", "/guide") or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, must-revalidate"
        return response

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path: Path = WEB_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Workbench frontend not found.")
        return FileResponse(index_path)

    @app.get("/intro", include_in_schema=False)
    def serve_intro() -> FileResponse:
        intro_path: Path = WEB_DIR / "intro.html"
        if not intro_path.exists():
            raise HTTPException(status_code=404, detail="Product intro page not found.")
        return FileResponse(intro_path)

    @app.get("/guide", include_in_schema=False)
    def serve_guide() -> FileResponse:
        guide_path: Path = WEB_DIR / "guide.html"
        if not guide_path.exists():
            raise HTTPException(status_code=404, detail="User guide page not found.")
        return FileResponse(guide_path)

    @app.get("/api/guide/docs")
    def list_guide_docs() -> dict[str, Any]:
        docs = _load_all_guide_docs()
        items = [
            {
                "slug": d["slug"],
                "order": d["order"],
                "group": d["group"],
                "title": d["title"],
                "summary": d["summary"],
                "primary_action_label": d["primary_action_label"],
                "primary_action_href": d["primary_action_href"],
                "source_path": d["source_path"],
            }
            for d in docs
        ]
        return {"count": len(items), "docs": items}

    @app.get("/api/guide/docs/{slug}")
    def get_guide_doc(slug: str) -> dict[str, Any]:
        if not _GUIDE_SLUG_RE.match(slug):
            raise HTTPException(status_code=400, detail="Invalid guide slug.")
        docs = _load_all_guide_docs()
        for idx, doc in enumerate(docs):
            if doc["slug"] == slug:
                prev_doc = (
                    {"slug": docs[idx - 1]["slug"], "title": docs[idx - 1]["title"]}
                    if idx > 0
                    else None
                )
                next_doc = (
                    {"slug": docs[idx + 1]["slug"], "title": docs[idx + 1]["title"]}
                    if idx + 1 < len(docs)
                    else None
                )
                return {**doc, "prev": prev_doc, "next": next_doc}
        raise HTTPException(status_code=404, detail=f"Guide doc '{slug}' not found.")

    @app.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> Response:
        return Response(content=_FAVICON_SVG, media_type="image/svg+xml")

    @app.get("/api/health")
    def health_check() -> dict[str, Any]:
        rt = get_rt()
        pg_ok = False
        neo_ok = False
        try:
            with psycopg.connect(rt.settings.postgres_dsn) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    pg_ok = cur.fetchone()[0] == 1
        except Exception:  # noqa: BLE001
            pg_ok = False
        try:
            with rt.neo4j_store.driver.session() as s:
                neo_ok = s.run("RETURN 1 AS ok").single()["ok"] == 1
        except Exception:  # noqa: BLE001
            neo_ok = False
        return {
            "status": "ok" if (pg_ok and neo_ok) else "degraded",
            "postgres": pg_ok,
            "neo4j": neo_ok,
            "ontology_version": rt.ontology.version,
        }

    @app.get("/api/overview")
    def get_overview() -> dict[str, Any]:
        rt = get_rt()
        smt_fpy = rt.pg_store.query_metric("first_pass_yield", filters={"line_id": "SMT-L01"})
        fatp_fpy = rt.pg_store.query_metric("first_pass_yield", filters={"line_id": "FATP-L01"})
        smt_oee = rt.pg_store.query_metric("oee", filters={"line_id": "SMT-L01"})
        rf_down = rt.pg_store.query_metric("unplanned_downtime_hours", filters={"machine_id": "SMT-L01-RF01"})

        with psycopg.connect(rt.settings.postgres_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ROUND(SUM(first_pass_qty)::numeric / NULLIF(SUM(input_qty), 0), 4)::float "
                    "FROM gold.fact_production_daily WHERE line_id = 'SMT-L01'"
                )
                smt_fpy_naive = cur.fetchone()[0]

        proposals = rt.action_store.list_proposals(limit=100)
        pending_cnt = sum(1 for p in proposals if p["status"] == "PENDING_CONFIRMATION")
        executed_cnt = sum(1 for p in proposals if p["status"] == "EXECUTED")

        return {
            "domain": rt.ontology.domain,
            "ontology_version": rt.ontology.version,
            "model": rt.settings.llm_model,
            "embedding_model": rt.settings.embedding_model,
            "counts": {
                "objects": len(rt.ontology.objects),
                "relations": len(rt.ontology.relations),
                "metrics": len(rt.ontology.metrics),
                "actions": len(rt.ontology.actions),
                "functions": len(rt.ontology.functions),
                "pending_actions": pending_cnt,
                "executed_actions": executed_cnt,
            },
            "kpis": {
                "smt_fpy_governed": smt_fpy["rows"][0]["first_pass_yield"] if smt_fpy.get("rows") else None,
                "smt_fpy_naive": smt_fpy_naive,
                "fatp_fpy_governed": fatp_fpy["rows"][0]["first_pass_yield"] if fatp_fpy.get("rows") else None,
                "smt_oee_governed": smt_oee["rows"][0]["oee"] if smt_oee.get("rows") else None,
                "rf01_unplanned_downtime_hours": (
                    rf_down["rows"][0]["unplanned_downtime_hours"] if rf_down.get("rows") else None
                ),
            },
            "metrics_schema": {
                k: {
                    "display_name": m.display_name,
                    "unit": m.unit,
                    "mandatory_filters": m.mandatory_filters,
                    "pitfall_note": m.pitfall_note,
                }
                for k, m in rt.ontology.metrics.items()
            },
        }

    @app.get("/api/graph")
    def get_graph() -> dict[str, Any]:
        rt = get_rt()
        return rt.neo4j_store.get_full_graph(ontology=rt.ontology)

    @app.post("/api/ask")
    def ask_agent(req: AskRequest) -> dict[str, Any]:
        rt = get_rt()
        if req.mode == "baseline":
            agent = BaselineText2SQLAgent(rt.settings, rt.pg_store)
            resp = agent.ask(req.question)
        elif req.mode == "vector_rag":
            agent = BaselineVectorRAGAgent(rt.settings, rt.pg_store, rt.rag_store)
            resp = agent.ask(req.question)
        else:
            agent = OntologyAgent(
                rt.settings, rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
            )
            history_dicts = [t.model_dump() for t in req.history]
            resp = agent.ask(req.question, history=history_dicts)

        graph_data = rt.neo4j_store.get_full_graph(ontology=rt.ontology)
        corpus_text = resp.answer + "\n" + json.dumps(resp.tool_calls, ensure_ascii=False, default=str)
        corpus_upper = corpus_text.upper()
        highlighted_node_ids = [
            n["id"] for n in graph_data["nodes"] if n["id"].upper() in corpus_upper
        ]

        proposal_ids = sorted(set(_PROPOSAL_ID_RE.findall(corpus_upper)))
        proposals_by_id = {p["proposal_id"]: p for p in rt.action_store.list_proposals(limit=50)}
        drafted_proposals = [proposals_by_id[pid] for pid in proposal_ids if pid in proposals_by_id]

        return {
            "mode": resp.mode,
            "question": resp.question,
            "answer": resp.answer,
            "latency_ms": resp.latency_ms,
            "tool_calls": resp.tool_calls,
            "highlighted_node_ids": highlighted_node_ids,
            "drafted_proposals": drafted_proposals,
        }

    @app.get("/api/actions")
    def list_actions(status: str | None = None, limit: int = 30) -> dict[str, Any]:
        return {"proposals": get_rt().action_store.list_proposals(status=status, limit=limit)}

    @app.post("/api/actions/{proposal_id}/approve")
    def approve_action(proposal_id: str, req: ApproveRequest) -> dict[str, Any]:
        res = get_rt().action_store.approve_proposal(proposal_id, approver=req.approver, note=req.note)
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.post("/api/actions/{proposal_id}/reject")
    def reject_action(proposal_id: str, req: RejectRequest) -> dict[str, Any]:
        res = get_rt().action_store.reject_proposal(proposal_id, reason=req.reason, reviewer=req.reviewer)
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.post("/api/actions/{proposal_id}/rollback")
    def rollback_action(proposal_id: str, req: RejectRequest) -> dict[str, Any]:
        res = get_rt().action_store.rollback_proposal(
            proposal_id, operator=req.reviewer, reason=req.reason
        )
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.get("/api/specs")
    def list_equipment_specs(machine_id: str | None = None) -> dict[str, Any]:
        return get_rt().pg_store.query_equipment_spec(machine_id=machine_id)

    @app.get("/api/knowledge")
    def list_knowledge_docs(doc_type: str | None = None) -> dict[str, Any]:
        docs = get_rt().pg_store.list_knowledge_documents(doc_type=doc_type)
        return {"count": len(docs), "documents": docs}

    @app.get("/api/stream/status")
    def get_stream_status(machine_id: str | None = None) -> dict[str, Any]:
        rt = get_rt()
        telemetry = rt.pg_store.query_realtime_telemetry(machine_id=machine_id, limit=25)
        containers = _inspect_streaming_containers()
        return {
            "kafka_bootstrap": rt.settings.kafka_bootstrap_servers,
            "telemetry_topic": rt.settings.kafka_telemetry_topic,
            "alerts_topic": rt.settings.kafka_alerts_topic,
            "flink_ui_url": rt.settings.flink_ui_url,
            "containers": containers,
            **telemetry,
        }

    @app.get("/api/stream/containers")
    def get_stream_containers() -> dict[str, Any]:
        return _inspect_streaming_containers()

    @app.post("/api/stream/toggle")
    def toggle_streaming_containers(req: StreamToggleRequest) -> dict[str, Any]:
        """Safely start or stop the fixed Redpanda + Flink streaming profile containers."""
        if req.action == "start":
            cmd = ["docker", "compose", "--profile", "streaming", "up", "-d", *_STREAMING_SERVICES]
        else:
            cmd = ["docker", "compose", "--profile", "streaming", "stop", *_STREAMING_SERVICES]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"Docker CLI execution failed: {exc}") from exc

        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "Unknown docker compose error").strip()
            raise HTTPException(status_code=500, detail=f"Failed to {req.action} streaming stack: {err_msg[:300]}")

        return {
            "action": req.action,
            "containers": _inspect_streaming_containers(),
        }

    @app.post("/api/stream/simulate")
    def trigger_stream_simulation(req: StreamSimRequest) -> dict[str, Any]:
        from dataagent_ontology.streaming.stream_processor import simulate_end_to_end_stream

        rt = get_rt()
        try:
            return simulate_end_to_end_stream(
                rt.settings,
                neo4j_driver=rt.neo4j_store.driver,
                fault_type=req.fault_type,
                ticks=req.ticks,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503,
                detail=f"Streaming broker unavailable (start with `docker compose --profile streaming up -d`): {exc}",
            ) from exc

    @app.get("/api/evals")
    def get_eval_results() -> dict[str, Any]:
        for fname in ("phase2_results.json", "phase1_results.json"):
            p = EVAL_RESULTS_DIR / fname
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        return {"total_cases": 0, "cases": []}

    @app.get("/api/traces")
    def get_traces(limit: int = 20, mode: str | None = None) -> dict[str, Any]:
        return {"traces": get_rt().action_store.list_traces(limit=limit, mode=mode)}

    @app.post("/api/traces/{trace_id}/feedback")
    def submit_feedback(trace_id: int, req: FeedbackRequest) -> dict[str, Any]:
        res = get_rt().action_store.add_trace_feedback(trace_id, req.feedback)
        if "error" in res:
            raise HTTPException(status_code=404, detail=res["error"])
        return res

    # ------------------------------------------------------------------
    # v2.0 War-Room Proactive Investigation, Data Quality & Feedback Drafts
    # ------------------------------------------------------------------
    @app.get("/api/dq/check")
    def api_dq_check(scope: str = "all") -> dict[str, Any]:
        from dataagent_ontology.data_pipeline.data_quality import run_data_quality_checks

        res = run_data_quality_checks(get_rt().settings, scope=scope)
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.get("/api/warroom/presets")
    def api_warroom_presets() -> dict[str, Any]:
        from dataagent_ontology.agent_core.warroom_workflow import WARROOM_PRESETS

        return {"presets": list(WARROOM_PRESETS.values())}

    @app.get("/api/warroom/cases")
    def api_warroom_list_cases(limit: int = 20) -> dict[str, Any]:
        from dataagent_ontology.agent_core.warroom_workflow import WarRoomWorkflowEngine

        rt = get_rt()
        engine = WarRoomWorkflowEngine(
            rt.settings, rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
        )
        return {"cases": engine.list_cases(limit=limit)}

    @app.get("/api/warroom/cases/{case_id}")
    def api_warroom_get_case(case_id: str) -> dict[str, Any]:
        from dataagent_ontology.agent_core.warroom_workflow import WarRoomWorkflowEngine

        rt = get_rt()
        engine = WarRoomWorkflowEngine(
            rt.settings, rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
        )
        case = engine.get_case(case_id)
        if not case:
            raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")
        return case

    @app.post("/api/warroom/trigger")
    def api_warroom_trigger(req: WarRoomTriggerRequest) -> dict[str, Any]:
        from dataagent_ontology.agent_core.warroom_workflow import WarRoomWorkflowEngine

        rt = get_rt()
        engine = WarRoomWorkflowEngine(
            rt.settings, rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
        )
        res = engine.run_investigation(
            preset_id=req.preset_id,
            line_id=req.line_id,
            work_order_id=req.work_order_id,
            station_type=req.station_type,
            date_from=req.date_from,
            date_to=req.date_to,
            auto_draft_actions=req.auto_draft_actions,
        )
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.get("/api/studio/feedback-drafts")
    def api_studio_feedback_drafts(limit: int = 30) -> dict[str, Any]:
        return get_rt().action_store.synthesize_feedback_draft_patches(limit=limit)

    # ------------------------------------------------------------------
    # Ontology Studio APIs (Warehouse Schema, AI Draft, Validate, Certify, Lossless Neo4j Sync)
    # ------------------------------------------------------------------
    @app.get("/api/studio/schema")
    def studio_get_schema(
        schemas: str = "gold,silver",
        sample_limit: int = 5,
    ) -> dict[str, Any]:
        schema_tuple = tuple(s.strip() for s in schemas.split(",") if s.strip())
        settings = runtime_box["rt"].settings if "rt" in runtime_box else get_settings()
        try:
            return inspect_warehouse_schema(
                pg_dsn=settings.postgres_dsn,
                schemas=schema_tuple,
                sample_limit=sample_limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503,
                detail=f"PostgreSQL warehouse unavailable: {exc}",
            ) from exc

    @app.get("/api/studio/ontology")
    def studio_get_ontology() -> dict[str, Any]:
        return export_studio_ontology(target_ontology_dir)

    @app.post("/api/studio/ai-draft")
    def studio_ai_draft(req: StudioAiDraftRequest) -> dict[str, Any]:
        settings = runtime_box["rt"].settings if "rt" in runtime_box else get_settings()
        existing_ontology = (
            runtime_box["rt"].ontology
            if "rt" in runtime_box
            else load_ontology(target_ontology_dir)
        )

        if req.table_schemas is not None:
            selected_schemas = req.table_schemas
        else:
            try:
                inspected = inspect_warehouse_schema(pg_dsn=settings.postgres_dsn)
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=503,
                    detail=f"PostgreSQL warehouse unavailable: {exc}",
                ) from exc
            all_tables = inspected.get("tables", [])
            if req.tables:
                wanted = set(req.tables)
                selected_schemas = [t for t in all_tables if t.get("full_name") in wanted]
            else:
                selected_schemas = all_tables

        return generate_ai_draft(
            settings=settings,
            table_schemas=selected_schemas,
            existing_ontology=existing_ontology,
            user_hint=req.hint,
        )

    @app.post("/api/studio/validate")
    def studio_validate(req: StudioValidateRequest) -> dict[str, Any]:
        settings = runtime_box["rt"].settings if "rt" in runtime_box else get_settings()
        return validate_candidate_ontology(
            candidate={
                "objects": req.objects,
                "relations": req.relations,
                "metrics": req.metrics,
            },
            ontology_dir=target_ontology_dir,
            pg_dsn=settings.postgres_dsn if req.check_db else None,
            check_db=req.check_db,
        )

    @app.post("/api/studio/certify")
    def studio_certify(req: StudioCertifyRequest) -> dict[str, Any]:
        settings = runtime_box["rt"].settings if "rt" in runtime_box else get_settings()
        try:
            cert_res = certify_and_write_ontology(
                candidate={
                    "objects": req.objects,
                    "relations": req.relations,
                    "metrics": req.metrics,
                },
                ontology_dir=target_ontology_dir,
                pg_dsn=settings.postgres_dsn if req.check_db else None,
                check_db=req.check_db,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if "rt" in runtime_box:
            new_ontology = runtime_box["rt"].reload_ontology(target_ontology_dir)
        else:
            new_ontology = load_ontology(target_ontology_dir)

        sync_result: dict[str, Any] | None = None
        if req.sync_neo4j:
            try:
                rt = get_rt()
                if rt.ontology is not new_ontology:
                    new_ontology = rt.reload_ontology(target_ontology_dir)
                raw_sync_result = run_declarative_incremental_sync(
                    settings=rt.settings,
                    ontology=new_ontology,
                    neo4j_driver=rt.neo4j_store.driver,
                    object_names=req.sync_object_names,
                    relation_names=req.sync_relation_names,
                )
                sync_result = {"status": "ok", **raw_sync_result}
            except Exception as exc:  # noqa: BLE001
                sync_result = {"status": "failed", "error": str(exc)}

        return {
            "certified": cert_res["certified"],
            "backup_dir": cert_res["backup_dir"],
            "written_files": cert_res["written_files"],
            "diffs": cert_res["diffs"],
            "ontology_counts": {
                "objects": len(new_ontology.objects),
                "relations": len(new_ontology.relations),
                "metrics": len(new_ontology.metrics),
            },
            "sync_result": sync_result,
        }

    @app.post("/api/studio/sync-neo4j")
    def studio_sync_neo4j(req: StudioSyncNeo4jRequest) -> dict[str, Any]:
        rt = get_rt()
        try:
            return run_declarative_incremental_sync(
                settings=rt.settings,
                ontology=rt.ontology,
                neo4j_driver=rt.neo4j_store.driver,
                object_names=req.object_names,
                relation_names=req.relation_names,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=503,
                detail=f"Neo4j incremental sync failed: {exc}",
            ) from exc

    return app


app = create_app()
