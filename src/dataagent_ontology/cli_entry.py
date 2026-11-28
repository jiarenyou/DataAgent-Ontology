"""CLI entrypoint for DataAgent-Ontology (Phase 1 & Phase 2 commands)."""

from __future__ import annotations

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
    console.print(pg_table)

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
    table = Table(title="Phase 2 SOP Knowledge Ingestion Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("SOP Markdown Files", str(stats["sop_files"]))
    table.add_row("pgvector Chunks Indexed", str(stats["chunks_indexed"]))
    table.add_row("Embedding Dimensions", str(stats["embedding_dim"]))
    for k, v in stats["neo4j"].items():
        table.add_row(f"Neo4j {k}", str(v))
    console.print(table)


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="Natural language question about the smartphone factory"),
    mode: str = typer.Option("ontology", "--mode", "-m", help="Agent mode: ontology | baseline | vector_rag"),
    show_tools: bool = typer.Option(True, "--show-tools/--no-tools", help="Display tool call trace"),
) -> None:
    """Ask a question to Ontology+GraphRAG Agent, Baseline Text2SQL, or Pure Vector RAG."""
    settings = get_settings()
    ontology = load_ontology()
    pg_store = PostgresKnowledgeStore(settings, ontology)
    neo4j_store = Neo4jKnowledgeStore(settings)
    rag_store = HybridGraphRAGStore(settings, pg_store)
    try:
        if mode == "baseline":
            agent = BaselineText2SQLAgent(settings, pg_store)
        elif mode == "vector_rag":
            agent = BaselineVectorRAGAgent(settings, pg_store, rag_store)
        else:
            agent = OntologyAgent(settings, ontology, pg_store, neo4j_store, rag_store)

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
