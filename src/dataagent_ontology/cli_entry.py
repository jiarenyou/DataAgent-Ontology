"""CLI entrypoint for DataAgent-Ontology (Phase 1, 2 & 3 commands)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from dataagent_ontology.agent_core.baseline_text2sql import BaselineText2SQLAgent
from dataagent_ontology.agent_core.baseline_vector_rag import BaselineVectorRAGAgent
from dataagent_ontology.agent_core.ontology_agent import OntologyAgent
from dataagent_ontology.config import PROJECT_ROOT, get_settings
from dataagent_ontology.data_pipeline.generator import generate_smartphone_factory_data
from dataagent_ontology.data_pipeline.neo4j_sync import run_neo4j_sync
from dataagent_ontology.data_pipeline.pg_etl import run_pg_etl
from dataagent_ontology.data_pipeline.sop_ingest import run_sop_ingest
from dataagent_ontology.knowledge_store.action_store import ActionStore
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import load_ontology

app = typer.Typer(
    help="DataAgent-Ontology CLI — Smartphone Manufacturing Data + Ontology Agent",
    no_args_is_help=True,
)
console = Console()


@app.callback()
def main() -> None:
    """DataAgent-Ontology command group."""


@app.command("validate-ontology")
def validate_ontology() -> None:
    """Validate ontology/*.yaml schema, SQL expressions, and cross-references."""
    reg = load_ontology()
    table = Table(title=f"Ontology Registry ({reg.domain} v{reg.version})")
    table.add_column("Layer", style="cyan")
    table.add_column("Count", style="green")
    table.add_column("Items")
    table.add_row("Objects", str(len(reg.objects)), ", ".join(reg.objects.keys()))
    table.add_row("Relations", str(len(reg.relations)), ", ".join(reg.relations.keys()))
    table.add_row("Metrics", str(len(reg.metrics)), ", ".join(reg.metrics.keys()))
    table.add_row("Actions", str(len(reg.actions)), ", ".join(reg.actions.keys()))
    table.add_row("Functions", str(len(reg.functions)), ", ".join(reg.functions.keys()))
    console.print(table)


@app.command("seed")
def seed(
    include_sops: bool = typer.Option(True, "--with-sops/--no-sops", help="Also ingest Phase 2 SOPs into pgvector & Neo4j"),
) -> None:
    """Generate smartphone factory data, run PG Medallion ETL, sync Neo4j graph, and ingest SOPs."""
    settings = get_settings()
    reg = load_ontology()
    console.print(f"[cyan]1/4[/cyan] Ontology validated ({reg.domain} v{reg.version}). Generating structured data...")
    ds = generate_smartphone_factory_data()

    console.print("[cyan]2/4[/cyan] Running PostgreSQL Medallion ETL (Bronze -> Silver -> Gold)...")
    pg_stats = run_pg_etl(ds, settings)

    console.print("[cyan]3/4[/cyan] Syncing Gold Ontology Layer into Neo4j Community...")
    neo_stats = run_neo4j_sync(settings)

    # Ensure Phase 3 operational action tables exist after seed
    ActionStore(settings, reg).ensure_tables()

    pg_table = Table(title="PostgreSQL Medallion ETL Summary")
    pg_table.add_column("Check", style="cyan")
    pg_table.add_column("Result", style="green")
    pg_table.add_row(
        "WorkOrder Deduplication (Bronze -> Gold)",
        f"{pg_stats['bronze_work_orders']} -> {pg_stats['gold_work_orders']}",
    )
    pg_table.add_row("WorkOrder Legacy Part Codes Resolved", str(pg_stats["resolved_wo_legacy_codes"]))
    pg_table.add_row(
        "Equipment Event Deduplication (Bronze -> Silver)",
        f"{pg_stats['bronze_equipment_events']} -> {pg_stats['silver_equipment_events']}",
    )
    pg_table.add_row(
        "SMT-L01 FPY (Naive Unfiltered vs Governed MP)",
        f"{pg_stats['smt_fpy_naive_unfiltered']:.2%}  vs  [bold]{pg_stats['smt_fpy_governed_mp']:.2%}[/bold]",
    )
    pg_table.add_row(
        "v2.0 UnitSN & Temporal Station Events",
        f"{pg_stats['gold_unit_sns']:,} SNs · {pg_stats['gold_unit_process_events']:,} events",
    )
    pg_table.add_row(
        "v2.0 4M1E Sub-Components",
        f"{pg_stats['gold_fixture_slots']} FixtureSlots · {pg_stats['gold_placement_heads']} PlacementHeads",
    )
    console.print(pg_table)

    from dataagent_ontology.data_pipeline.data_quality import run_data_quality_checks

    dq = run_data_quality_checks(settings, scope="all")
    dq_color = "green" if dq["overall_status"] == "PASS" else ("yellow" if dq["overall_status"] == "WARN" else "red")
    console.print(
        f"[{dq_color}][DQ Gate: {dq['overall_status']}][/{dq_color}] "
        f"{dq['passed_checks']}/{dq['total_checks']} data quality contracts passed."
    )

    if include_sops:
        console.print("[cyan]4/4[/cyan] Ingesting 15 Maintenance SOPs into pgvector + Neo4j...")
        sop_stats = run_sop_ingest(settings)
        console.print(
            f"[green][OK] SOPs indexed: {sop_stats['sop_files']} docs, "
            f"{sop_stats['chunks_indexed']} chunks ({sop_stats['embedding_dim']}d pgvector), "
            f"Neo4j links={sop_stats['neo4j']}[/green]"
        )

    graph_table = Table(title="Neo4j Ontology Graph Summary (Structured Core)")
    graph_table.add_column("Kind", style="cyan")
    graph_table.add_column("Type", style="magenta")
    graph_table.add_column("Count", style="green")
    for label, cnt in neo_stats["nodes"].items():
        graph_table.add_row("Node", label, str(cnt))
    for rtype, cnt in neo_stats["relations"].items():
        graph_table.add_row("Relation", rtype, str(cnt))
    console.print(graph_table)
    console.print("[bold green][OK] Seed completed! Explore graph at http://localhost:7474[/bold green]")


@app.command("ingest-sops")
def ingest_sops() -> None:
    """Ingest Markdown SOP documents from data/sops/ into pgvector and Neo4j Ontology."""
    settings = get_settings()
    reg = load_ontology()
    console.print(f"[cyan]Ingesting SOPs for {reg.domain} v{reg.version} using {settings.embedding_model}...[/cyan]")
    stats = run_sop_ingest(settings)
    table = Table(title="v1.1 Multi-Format Industrial Knowledge Ingestion Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Total Knowledge Docs", str(stats["sop_files"]))
    table.add_row("Source Formats (.md/.txt/.pdf)", str(stats.get("formats", {})))
    table.add_row("Document Categories", str(stats.get("doc_types", {})))
    table.add_row("pgvector Chunks Indexed", str(stats["chunks_indexed"]))
    table.add_row("Structured Equipment Specs", str(stats.get("equipment_specs", 0)))
    table.add_row("Embedding Dimensions", str(stats["embedding_dim"]))
    for k, v in stats["neo4j"].items():
        table.add_row(f"Neo4j {k}", str(v))
    console.print(table)


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="Natural language question or action request"),
    mode: str = typer.Option("ontology", "--mode", "-m", help="Agent mode: ontology | baseline | vector_rag"),
    show_tools: bool = typer.Option(True, "--show-tools/--no-tools", help="Display tool call trace"),
) -> None:
    """Ask a question (or draft a governed Action) via Ontology+GraphRAG or Baseline agents."""
    settings = get_settings()
    ontology = load_ontology()
    pg_store = PostgresKnowledgeStore(settings, ontology)
    neo4j_store = Neo4jKnowledgeStore(settings)
    rag_store = HybridGraphRAGStore(settings, pg_store)
    action_store = ActionStore(settings, ontology)
    try:
        if mode == "baseline":
            agent = BaselineText2SQLAgent(settings, pg_store)
        elif mode == "vector_rag":
            agent = BaselineVectorRAGAgent(settings, pg_store, rag_store)
        else:
            agent = OntologyAgent(settings, ontology, pg_store, neo4j_store, rag_store, action_store)

        res = agent.ask(question)
    finally:
        neo4j_store.close()
        rag_store.close()

    if show_tools and res.tool_calls:
        t = Table(title=f"Tool Trace ({res.mode} · {res.latency_ms}ms)")
        t.add_column("#", style="cyan")
        t.add_column("Tool", style="magenta")
        t.add_column("Input")
        for idx, tc in enumerate(res.tool_calls, start=1):
            inp = tc.get("args") or tc.get("sql") or tc.get("docs")
            t.add_row(str(idx), tc["tool"], str(inp)[:120])
        console.print(t)

    console.print(Panel(res.answer, title=f"Answer ({res.mode})", border_style="green"))


# ======================================================================
# Phase 3: Human-in-the-Loop Kinetic Actions & Trace Feedback Commands
# ======================================================================


@app.command("actions")
def list_actions(
    status: str | None = typer.Option(None, "--status", "-s", help="Filter: PENDING_CONFIRMATION | EXECUTED | REJECTED"),
    limit: int = typer.Option(20, "--limit", "-n"),
) -> None:
    """List kinetic action proposals and their approval/execution status."""
    store = ActionStore(get_settings(), load_ontology())
    rows = store.list_proposals(status=status, limit=limit)
    table = Table(title=f"Kinetic Action Proposals ({len(rows)})")
    table.add_column("Proposal ID", style="cyan")
    table.add_column("Action", style="magenta")
    table.add_column("Target")
    table.add_column("Status")
    table.add_column("Reviewer")
    table.add_column("Execution / Summary")
    for r in rows:
        st = r["status"]
        badge = (
            f"[yellow]{st}[/yellow]"
            if st == "PENDING_CONFIRMATION"
            else (f"[green]{st}[/green]" if st == "EXECUTED" else f"[red]{st}[/red]")
        )
        detail = json.dumps(r["execution_result"] or r["payload_json"], ensure_ascii=False)[:80]
        table.add_row(
            r["proposal_id"],
            r["action_name"],
            f"{r['target_object']}:{r['target_id']}",
            badge,
            r["reviewed_by"] or "-",
            detail,
        )
    console.print(table)


@app.command("approve-action")
def approve_action(
    proposal_id: str = typer.Argument(..., help="Proposal ID (e.g. ACT-LQ-XXXXXXXX)"),
    approver: str = typer.Option("engineer", "--approver", "-a", help="Engineer approving this action"),
    note: str = typer.Option("Confirmed after review", "--note", "-n"),
) -> None:
    """Approve a PENDING action proposal and execute atomic PostgreSQL + Neo4j write-back."""
    store = ActionStore(get_settings(), load_ontology())
    res = store.approve_proposal(proposal_id, approver=approver, note=note)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)
    console.print(
        Panel(
            json.dumps(res, ensure_ascii=False, indent=2),
            title=f"Action Executed ({res['proposal_id']})",
            border_style="green",
        )
    )


@app.command("reject-action")
def reject_action(
    proposal_id: str = typer.Argument(..., help="Proposal ID to reject"),
    reason: str = typer.Option(..., "--reason", "-r", help="Reason for rejection"),
    reviewer: str = typer.Option("engineer", "--reviewer"),
) -> None:
    """Reject a PENDING action proposal without mutating operational tables."""
    store = ActionStore(get_settings(), load_ontology())
    res = store.reject_proposal(proposal_id, reason=reason, reviewer=reviewer)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)
    console.print(f"[yellow][REJECTED][/yellow] {res['proposal_id']} — {res['reason']}")


@app.command("rollback-action")
def rollback_action(
    proposal_id: str = typer.Argument(..., help="Executed Proposal ID to roll back"),
    reason: str = typer.Option(..., "--reason", "-r", help="Reason for compensating rollback"),
    operator: str = typer.Option("engineer", "--operator", "-o"),
) -> None:
    """Compensating rollback: revert an EXECUTED action across PostgreSQL and Neo4j."""
    store = ActionStore(get_settings(), load_ontology())
    res = store.rollback_proposal(proposal_id, operator=operator, reason=reason)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)
    console.print(
        Panel(
            json.dumps(res, ensure_ascii=False, indent=2),
            title=f"Action Rolled Back ({res['proposal_id']})",
            border_style="yellow",
        )
    )


@app.command("simulate-whatif")
def simulate_whatif(
    scenario_type: str = typer.Option(
        "MATERIAL_KILLER",
        "--type",
        "-t",
        help="MATERIAL_KILLER | FIXTURE_KILLER | CAVITY_PROCESS_KILLER",
    ),
    lot_id: str | None = typer.Option(None, "--lot", help="MaterialLot ID"),
    fixture_id: str | None = typer.Option(None, "--fixture", help="FixtureSlot ID"),
    machine_id: str | None = typer.Option(None, "--machine", help="Machine ID"),
    panel_cavity: int | None = typer.Option(None, "--cavity", help="Panel cavity (1-4)"),
) -> None:
    """Run v2.0 What-If Operational Decision Sandbox simulation across 3 containment options."""
    from dataagent_ontology.functions.whatif_simulator import simulate_mitigation_scenarios

    res = simulate_mitigation_scenarios(
        get_settings(),
        scenario_type=scenario_type,
        lot_id=lot_id,
        fixture_id=fixture_id,
        machine_id=machine_id,
        panel_cavity=panel_cavity,
    )
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)

    table = Table(title=f"What-If Decision Sandbox ({res['scenario_type']})")
    table.add_column("Option", style="cyan")
    table.add_column("Strategy")
    table.add_column("Est. Cost (CNY)", justify="right")
    table.add_column("Delay (h)", justify="right")
    table.add_column("Kitting %", justify="right")
    table.add_column("Escape Risk", justify="right")
    table.add_column("SOP?", justify="center")
    table.add_column("Pick", justify="center")
    for s in res["scenarios"]:
        pick = "[bold green]★ BEST[/bold green]" if s["recommended"] else "-"
        sop_badge = "[green]YES[/green]" if s["sop_compliant"] else "[red]NO[/red]"
        table.add_row(
            s["option_id"],
            s["title"],
            f"¥{s['estimated_cost_cny']:,.0f}",
            f"{s['delivery_delay_hours']}h",
            f"{s['kitting_coverage_pct']}%",
            f"{s['quality_escape_risk_score']}/100",
            sop_badge,
            pick,
        )
    console.print(table)
    console.print(Panel(res["decision_rationale"], title="Recommended Decision", border_style="green"))


@app.command("osdk-query")
def osdk_query(
    object_type: str = typer.Argument(..., help="Ontology Object name (e.g. FixtureSlot, PlacementHead, UnitSN)"),
    limit: int = typer.Option(10, "--limit", "-n"),
) -> None:
    """Execute a live OSDK dynamic Object Set query compiled directly from ontology/objects.yaml."""
    from dataagent_ontology.osdk.query_compiler import OntologyQueryCompiler

    compiler = OntologyQueryCompiler(get_settings(), load_ontology())
    res = compiler.query_objects(object_type=object_type, limit=limit)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)
    console.print(f"[cyan]Compiled SQL:[/cyan] {res['compiled_sql']}")
    console.print(json.dumps(res["rows"][:limit], ensure_ascii=False, indent=2))


@app.command("traces")
def list_traces(
    limit: int = typer.Option(15, "--limit", "-n"),
    mode: str | None = typer.Option(None, "--mode", "-m", help="Filter by agent_mode"),
    annotated: bool = typer.Option(False, "--annotated", help="Only show traces with human feedback"),
) -> None:
    """Inspect recent audit.interaction_trace logs."""
    store = ActionStore(get_settings(), load_ontology())
    rows = store.list_traces(limit=limit, mode=mode, only_annotated=annotated)
    table = Table(title=f"Interaction Traces (latest {len(rows)})")
    table.add_column("ID", style="cyan")
    table.add_column("Mode", style="magenta")
    table.add_column("Tools", justify="right")
    table.add_column("Latency", justify="right")
    table.add_column("Question")
    table.add_column("Human Feedback", style="green")
    for r in rows:
        table.add_row(
            str(r["trace_id"]),
            r["agent_mode"],
            str(r["tool_call_count"]),
            f"{r['latency_ms']}ms",
            (r["question"] or "")[:48],
            (r["human_feedback"] or "-")[:40],
        )
    console.print(table)


@app.command("feedback")
def add_feedback(
    trace_id: int = typer.Argument(..., help="Trace ID from `dao traces`"),
    note: str = typer.Argument(..., help="Corrective feedback or ontology rule suggestion"),
) -> None:
    """Attach human corrective feedback to an interaction trace for Ontology evolution."""
    store = ActionStore(get_settings(), load_ontology())
    res = store.add_trace_feedback(trace_id, note)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)
    console.print(f"[green][OK] Feedback saved on trace #{res['trace_id']}:[/green] {res['human_feedback']}")


@app.command("export-feedback")
def export_feedback() -> None:
    """Export human-annotated traces into evals/results/feedback_backlog.yaml."""
    store = ActionStore(get_settings(), load_ontology())
    res = store.export_feedback_backlog()
    console.print(
        f"[green][OK] Exported {res['exported_count']} annotated trace(s) to "
        f"[underline]{res['output_path']}[/underline][/green]"
    )


@app.command("dq-check")
def dq_check(
    scope: str = typer.Option("all", "--scope", "-s", help="all | unit_sn | metrics | lineage"),
) -> None:
    """Run v2.0 Data Quality Contract Gate checks across PostgreSQL Gold/Silver layers."""
    from dataagent_ontology.data_pipeline.data_quality import run_data_quality_checks

    res = run_data_quality_checks(get_settings(), scope=scope)
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)

    table = Table(title=f"Data Quality Contract Gate — {res['overall_status']} ({res['passed_checks']}/{res['total_checks']})")
    table.add_column("Rule", style="cyan")
    table.add_column("Contract")
    table.add_column("Observed", justify="right")
    table.add_column("Threshold")
    table.add_column("Status", justify="center")
    for c in res["checks"]:
        st = c["status"]
        badge = f"[green]{st}[/green]" if st == "PASS" else (f"[yellow]{st}[/yellow]" if st == "WARN" else f"[red]{st}[/red]")
        table.add_row(c["rule_id"], c["name"], str(c["observed"]), c["threshold"], badge)
    console.print(table)


@app.command("diagnose-4m1e")
def diagnose_4m1e(
    line_id: str | None = typer.Option(None, "--line", "-l", help="Production line ID (e.g. FATP-L01, SMT-L01)"),
    work_order_id: str | None = typer.Option(None, "--wo", help="Work order ID (e.g. WO-202611-107, WO-202611-108)"),
    station_type: str | None = typer.Option(None, "--station", help="Station type: FCT | AOI"),
    date_from: str | None = typer.Option(None, "--from", help="Start date YYYY-MM-DD"),
    date_to: str | None = typer.Option(None, "--to", help="End date YYYY-MM-DD"),
    shift: str | None = typer.Option(None, "--shift", help="Shift: DAY | NIGHT"),
) -> None:
    """Run v2.0 UnitSN-level 4M1E Statistical Commonality Attribution (Fisher exact test)."""
    from dataagent_ontology.functions.commonality_4m1e import run_4m1e_commonality

    res = run_4m1e_commonality(
        get_settings(),
        line_id=line_id,
        work_order_id=work_order_id,
        station_type=station_type,
        date_from=date_from,
        date_to=date_to,
        shift=shift,
    )
    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)

    border = "yellow" if res["verdict_code"] == "FIXTURE_KILLER" else ("red" if res["top_suspect"] else "green")
    console.print(
        Panel(
            f"[bold]Verdict:[/bold] {res['verdict_code']}\n"
            f"[bold]Events:[/bold] {res['total_events']:,} (Failed: {res['total_failed']:,}, Defect Rate: {res['overall_defect_rate']:.2%})\n"
            f"[bold]Summary:[/bold] {res['verdict_summary']}\n"
            f"[bold]Anti-False-Kill:[/bold] {res['anti_false_kill_check'].get('explanation', '-')}\n"
            f"[bold]SN Containment:[/bold] Failed={res['sn_containment']['failed_sn_count']}, "
            f"At-Risk Passed={res['sn_containment']['at_risk_passed_sn_count']}, "
            f"Total Exposed={res['sn_containment']['total_exposed_sn_count']}",
            title="4M1E Statistical Commonality Attribution",
            border_style=border,
        )
    )
    if res["ranked_factors"]:
        table = Table(title="Top Ranked 4M1E Factors")
        table.add_column("Axis", style="cyan")
        table.add_column("Value", style="magenta")
        table.add_column("Defect Rate", justify="right")
        table.add_column("Rest Rate", justify="right")
        table.add_column("Lift", justify="right")
        table.add_column("Fisher p", justify="right")
        table.add_column("Sig?", justify="center")
        for f in res["ranked_factors"][:8]:
            sig = "[bold red]YES[/bold red]" if f["is_significant"] else "no"
            table.add_row(
                f["axis"],
                f["value"],
                f"{f['defect_rate']:.2%}",
                f"{f['rest_defect_rate']:.2%}",
                f"{f['relative_risk']}x",
                str(f["p_value"]),
                sig,
            )
        console.print(table)


@app.command("mcp")
def start_mcp() -> None:
    """Start the standard stdio Model Context Protocol (MCP) Server."""
    from dataagent_ontology.semantic_mcp.mcp_server import run_mcp_server

    run_mcp_server()


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host"),
    port: int = typer.Option(8000, "--port", "-p", help="Bind port"),
) -> None:
    """Start the Phase 4 FastAPI + Interactive Ontology Workbench Web UI."""
    import uvicorn

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    console.print(
        f"[bold green]Starting DataAgent-Ontology Workbench at http://{host}:{port}[/bold green]"
    )
    uvicorn.run("apps.api.server:app", host=host, port=port, reload=False)


@app.command("stream-sim")
def stream_sim(
    fault: str = typer.Option(
        "reflow_overtemp",
        "--fault",
        "-f",
        help="Fault scenario: none | reflow_overtemp | reflow_spc_drift | mounter_vacuum | fct_overcurrent",
    ),
    ticks: int = typer.Option(5, "--ticks", "-t", help="Number of telemetry ticks to emit across 6 sensors"),
) -> None:
    """Run end-to-end Kafka (Redpanda) real-time telemetry simulation + PG/Neo4j digital twin sync."""
    from dataagent_ontology.streaming.stream_processor import simulate_end_to_end_stream

    settings = get_settings()
    console.print(
        f"[cyan]Streaming {ticks} ticks ({ticks * 6} events) to Kafka topic '{settings.kafka_telemetry_topic}' "
        f"[scenario={fault}]...[/cyan]"
    )
    res = simulate_end_to_end_stream(settings, fault_type=fault, ticks=ticks)
    proc = res["process"]
    console.print(
        Panel(
            json.dumps(
                {
                    "kafka_topic_in": res["produce"]["topic"],
                    "published_events": res["produce"]["published_count"],
                    "consumed_events": proc["consumed_count"],
                    "windows_upserted": proc["windows_upserted"],
                    "alerts_triggered": proc["alerts_triggered"],
                    "spc_drift_triggers": len(proc.get("spc_drift_triggers", [])),
                    "kafka_topic_alerts": proc.get("alerts_topic"),
                    "neo4j_machines_updated": proc.get("neo4j_machines_updated"),
                    "sample_alerts": proc.get("alerts", [])[:3],
                },
                ensure_ascii=False,
                indent=2,
            ),
            title=f"Real-Time Streaming Result ({fault})",
            border_style="green" if proc["alerts_triggered"] == 0 else "red",
        )
    )


@app.command("warroom-trigger")
def warroom_trigger(
    preset: str = typer.Option(
        "case2_fixture_false_kill",
        "--preset",
        "-p",
        help="case1_material_killer | case2_fixture_false_kill | case3_spc_cavity_drift",
    ),
    draft_actions: bool = typer.Option(True, "--draft/--no-draft", help="Auto-draft PENDING HITL actions"),
) -> None:
    """Trigger the v2.0 6-stage deterministic War-Room Investigation State Machine."""
    from dataagent_ontology.agent_core.warroom_workflow import WarRoomWorkflowEngine
    from dataagent_ontology.runtime import AppRuntime

    rt = AppRuntime.create(ensure_action_tables=True)
    try:
        engine = WarRoomWorkflowEngine(
            rt.settings, rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
        )
        res = engine.run_investigation(preset_id=preset, auto_draft_actions=draft_actions)
    finally:
        rt.close()

    if "error" in res:
        console.print(f"[red][ERROR][/red] {res['error']}")
        raise typer.Exit(code=1)

    ver = res["verification"]
    v_color = "green" if ver["verified"] else "red"
    console.print(
        Panel(
            res["report_8d_md"],
            title=(
                f"War-Room Case {res['case_id']} | Verdict={res['verdict_code']} | "
                f"Verifier=[{v_color}]{ver['status']}[/{v_color}]"
            ),
            border_style=v_color,
        )
    )
    if res["drafted_proposals"]:
        t = Table(title=f"Drafted HITL Action Proposals ({len(res['drafted_proposals'])})")
        t.add_column("Proposal ID", style="cyan")
        t.add_column("Action", style="magenta")
        t.add_column("Status", style="yellow")
        t.add_column("Note")
        for p in res["drafted_proposals"]:
            t.add_row(p["proposal_id"], p.get("action_name", "-"), p["status"], (p.get("note") or "")[:72])
        console.print(t)


@app.command("eval")
def run_eval(
    phase: int = typer.Option(2, "--phase", "-p", help="Benchmark phase: 1 (10 cases) | 2 (20 cases, 3-way)"),
    limit: int | None = typer.Option(None, "--limit", "-n", help="Run only first N benchmark questions"),
) -> None:
    """Run EDD benchmark comparing Baselines vs DataAgent-Ontology (+ Hybrid GraphRAG)."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from evals.runner import run_evaluation

    settings = get_settings()
    console.print(f"[cyan]Running Phase {phase} EDD Benchmark on model={settings.llm_model}...[/cyan]")
    summary = run_evaluation(settings, phase=phase, limit=limit)

    if phase >= 2:
        table = Table(
            title=(
                f"Phase 2 Benchmark ({summary['model']}) — "
                f"VectorRAG {summary['baseline_vector_rag_accuracy']:.1%} | "
                f"Text2SQL {summary['baseline_text2sql_accuracy']:.1%} | "
                f"Ontology+GraphRAG {summary['ontology_accuracy']:.1%}"
            )
        )
        table.add_column("ID", style="cyan")
        table.add_column("Category")
        table.add_column("Vector RAG", justify="center")
        table.add_column("Text2SQL", justify="center")
        table.add_column("Ontology+GraphRAG", justify="center")
        table.add_column("Ontology Issues", style="red")
        for c in summary["cases"]:
            v_badge = "[green]PASS[/green]" if c["baseline_vector_rag"]["passed"] else "[red]FAIL[/red]"
            s_badge = "[green]PASS[/green]" if c["baseline_text2sql"]["passed"] else "[red]FAIL[/red]"
            o_badge = "[green]PASS[/green]" if c["ontology"]["passed"] else "[red]FAIL[/red]"
            table.add_row(
                c["id"],
                c["category"],
                v_badge,
                s_badge,
                o_badge,
                ", ".join(c["ontology"]["failures"]) or "-",
            )
        console.print(table)
        console.print(
            f"[bold green]Lift vs VectorRAG: +{summary['accuracy_lift_vs_vector_rag']:.1%} "
            f"| Lift vs Text2SQL: +{summary['accuracy_lift_vs_text2sql']:.1%}[/bold green]\n"
            f"Report saved to: [underline]{Path(summary['report_path'])}[/underline]"
        )
    else:
        table = Table(
            title=(
                f"Phase 1 Benchmark ({summary['model']}) — "
                f"Text2SQL {summary['baseline_text2sql_accuracy']:.1%} vs Ontology {summary['ontology_accuracy']:.1%}"
            )
        )
        table.add_column("ID", style="cyan")
        table.add_column("Category")
        table.add_column("Text2SQL", justify="center")
        table.add_column("Ontology", justify="center")
        table.add_column("Text2SQL Issues", style="yellow")
        table.add_column("Ontology Issues", style="red")
        for c in summary["cases"]:
            s_badge = "[green]PASS[/green]" if c["baseline_text2sql"]["passed"] else "[red]FAIL[/red]"
            o_badge = "[green]PASS[/green]" if c["ontology"]["passed"] else "[red]FAIL[/red]"
            table.add_row(
                c["id"],
                c["category"],
                s_badge,
                o_badge,
                ", ".join(c["baseline_text2sql"]["failures"]) or "-",
                ", ".join(c["ontology"]["failures"]) or "-",
            )
        console.print(table)
        console.print(
            f"[bold green]Accuracy Lift: +{summary['accuracy_lift_vs_text2sql']:.1%}[/bold green] "
            f"| Report saved to: [underline]{Path(summary['report_path'])}[/underline]"
        )


if __name__ == "__main__":
    app()
