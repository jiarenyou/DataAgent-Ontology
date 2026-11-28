"""CLI entrypoint for DataAgent-Ontology (Phase 1+ interactive & admin commands)."""

import typer
from rich.console import Console
from rich.table import Table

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


if __name__ == "__main__":
    app()
