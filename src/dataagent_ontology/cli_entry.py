"""CLI entrypoint for DataAgent-Ontology (Phase 1+ interactive & admin commands)."""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from dataagent_ontology.agent_core.baseline_text2sql import BaselineText2SQLAgent
from dataagent_ontology.agent_core.ontology_agent import OntologyAgent
from dataagent_ontology.config import PROJECT_ROOT, get_settings
from dataagent_ontology.data_pipeline.generator import generate_smartphone_factory_data
from dataagent_ontology.data_pipeline.neo4j_sync import run_neo4j_sync
from dataagent_ontology.data_pipeline.pg_etl import run_pg_etl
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
def seed() -> None:
    """Generate smartphone factory data, run PG Medallion ETL, and sync Neo4j graph."""
    settings = get_settings()
    reg = load_ontology()
    console.print(f"[cyan]1/3[/cyan] Ontology validated ({reg.domain} v{reg.version}). Generating data...")
    ds = generate_smartphone_factory_data()

    console.print("[cyan]2/3[/cyan] Running PostgreSQL Medallion ETL (Bronze -> Silver -> Gold)...")
    pg_stats = run_pg_etl(ds, settings)

    console.print("[cyan]3/3[/cyan] Syncing Gold Ontology Layer into Neo4j Community...")
    neo_stats = run_neo4j_sync(settings)

    pg_table = Table(title="PostgreSQL Medallion ETL Summary")
    pg_table.add_column("Check", style="cyan")
    pg_table.add_column("Result", style="green")
    pg_table.add_row(
        "WorkOrder Deduplication (Bronze -> Gold)",
        f"{pg_stats['bronze_work_orders']} -> {pg_stats['gold_work_orders']}",
    )
    pg_table.add_row(
        "WorkOrder Legacy Part Codes Resolved",
        str(pg_stats["resolved_wo_legacy_codes"]),
    )
    pg_table.add_row(
        "Equipment Event Deduplication (Bronze -> Silver)",
        f"{pg_stats['bronze_equipment_events']} -> {pg_stats['silver_equipment_events']}",
    )
    pg_table.add_row(
        "SMT-L01 FPY (Naive Unfiltered vs Governed MP)",
        f"{pg_stats['smt_fpy_naive_unfiltered']:.2%}  vs  [bold]{pg_stats['smt_fpy_governed_mp']:.2%}[/bold]",
    )
    console.print(pg_table)

    graph_table = Table(title="Neo4j Ontology Graph Summary")
    graph_table.add_column("Kind", style="cyan")
    graph_table.add_column("Type", style="magenta")
    graph_table.add_column("Count", style="green")
    for label, cnt in neo_stats["nodes"].items():
        graph_table.add_row("Node", label, str(cnt))
    for rtype, cnt in neo_stats["relations"].items():
        graph_table.add_row("Relation", rtype, str(cnt))
    console.print(graph_table)
    console.print("[bold green][OK] Seed completed! Explore graph at http://localhost:7474[/bold green]")


@app.command("ask")
def ask(
    question: str = typer.Argument(..., help="Natural language question about the smartphone factory"),
    mode: str = typer.Option("ontology", "--mode", "-m", help="Agent mode: ontology | baseline"),
    show_tools: bool = typer.Option(True, "--show-tools/--no-tools", help="Display tool call trace"),
) -> None:
    """Ask a question to the Ontology Agent or Baseline Text2SQL Agent."""
    settings = get_settings()
    ontology = load_ontology()
    pg_store = PostgresKnowledgeStore(settings, ontology)
    neo4j_store = Neo4jKnowledgeStore(settings)
    try:
        if mode == "baseline":
            agent = BaselineText2SQLAgent(settings, pg_store)
        else:
            agent = OntologyAgent(settings, ontology, pg_store, neo4j_store)

        res = agent.ask(question)
    finally:
        neo4j_store.close()

    if show_tools and res.tool_calls:
        t = Table(title=f"Tool Trace ({res.mode} · {res.latency_ms}ms)")
        t.add_column("#", style="cyan")
        t.add_column("Tool", style="magenta")
        t.add_column("Input")
        for idx, tc in enumerate(res.tool_calls, start=1):
            inp = tc.get("args") or tc.get("sql")
            t.add_row(str(idx), tc["tool"], str(inp)[:120])
        console.print(t)

    console.print(Panel(res.answer, title=f"Answer ({res.mode})", border_style="green"))


@app.command("eval")
def run_eval(
    limit: int | None = typer.Option(None, "--limit", "-n", help="Run only first N benchmark questions"),
) -> None:
    """Run Phase 1 EDD benchmark comparing Baseline Text2SQL vs Ontology Agent."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from evals.runner import run_phase1_evaluation

    settings = get_settings()
    console.print(f"[cyan]Running Phase 1 EDD Benchmark on model={settings.llm_model}...[/cyan]")
    summary = run_phase1_evaluation(settings, limit=limit)

    table = Table(
        title=(
            f"Phase 1 Benchmark ({summary['model']}) — "
            f"Baseline {summary['baseline_accuracy']:.1%} vs Ontology {summary['ontology_accuracy']:.1%}"
        )
    )
    table.add_column("ID", style="cyan")
    table.add_column("Category")
    table.add_column("Baseline", justify="center")
    table.add_column("Ontology", justify="center")
    table.add_column("Baseline Issues", style="yellow")
    table.add_column("Ontology Issues", style="red")

    for c in summary["cases"]:
        b_badge = "[green]PASS[/green]" if c["baseline"]["passed"] else "[red]FAIL[/red]"
        o_badge = "[green]PASS[/green]" if c["ontology"]["passed"] else "[red]FAIL[/red]"
        table.add_row(
            c["id"],
            c["category"],
            b_badge,
            o_badge,
            ", ".join(c["baseline"]["failures"]) or "-",
            ", ".join(c["ontology"]["failures"]) or "-",
        )

    console.print(table)
    console.print(
        f"[bold green]Accuracy Lift: +{summary['accuracy_lift']:.1%}[/bold green] "
        f"| Report saved to: [underline]{Path(summary['report_path'])}[/underline]"
    )


if __name__ == "__main__":
    app()
