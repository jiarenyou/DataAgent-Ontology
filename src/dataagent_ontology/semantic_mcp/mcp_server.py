"""Standard Model Context Protocol (MCP) Server for DataAgent-Ontology (Phase 3).

Exposes 9 governed tools (7 read/reasoning + 2 human-in-the-loop action proposals)
and 4 read-only Ontology YAML resources over standard stdio MCP transport.
Compatible with Claude Desktop, Cursor, Antigravity, Windsurf, and any MCP client.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from dataagent_ontology.config import ONTOLOGY_DIR
from dataagent_ontology.runtime import AppRuntime
from dataagent_ontology.semantic_mcp.tools import OntologyToolset


def build_mcp_server() -> MCPServer:
    """Create and configure the MCP v2 server reusing unified AppRuntime."""
    rt = AppRuntime.create(ensure_action_tables=True)
    toolset = OntologyToolset(
        rt.ontology, rt.pg_store, rt.neo4j_store, rt.rag_store, rt.action_store
    )

    mcp = MCPServer(
        name="dataagent-ontology",
        instructions=(
            "Smartphone Manufacturing Data + Ontology MCP Server. "
            "Use governed semantic metrics, bounded-hop Neo4j BOM/Lot/Alarm traversals, "
            "Hybrid GraphRAG SOP search, and two-phase human-in-the-loop Action proposals."
        ),
    )

    # ------------------------------------------------------------------
    # 4 Read-Only Ontology YAML Resources (Single Source of Truth)
    # ------------------------------------------------------------------
    def _read_yaml_text(filename: str) -> str:
        path: Path = ONTOLOGY_DIR / filename
        return path.read_text(encoding="utf-8")

    @mcp.resource("ontology://objects")
    def resource_objects() -> str:
        """Smartphone manufacturing Ontology objects schema (objects.yaml)."""
        return _read_yaml_text("objects.yaml")

    @mcp.resource("ontology://relations")
    def resource_relations() -> str:
        """Bounded-hop Ontology relationship definitions (relations.yaml)."""
        return _read_yaml_text("relations.yaml")

    @mcp.resource("ontology://metrics")
    def resource_metrics() -> str:
        """Governed manufacturing KPI metric definitions & mandatory filters (metrics.yaml)."""
        return _read_yaml_text("metrics.yaml")

    @mcp.resource("ontology://actions")
    def resource_actions() -> str:
        """Kinetic human-in-the-loop action contracts (actions.yaml)."""
        return _read_yaml_text("actions.yaml")

    # ------------------------------------------------------------------
    # 9 Governed MCP Tools (7 Read/GraphRAG + 2 Two-Phase Action Proposals)
    # ------------------------------------------------------------------
    @mcp.tool()
    def list_ontology_schema() -> str:
        """Inspect all 8 Ontology objects, 15 relations, 4 governed metrics, and 2 action contracts."""
        return toolset.execute("list_ontology_schema", {})

    @mcp.tool()
    def resolve_entity(query_text: str) -> str:
        """Resolve legacy MES/ERP part aliases (e.g. MB-PRO-V2, MES-PM8550-V1), machines, lots, or orders."""
        return toolset.execute("resolve_entity", {"query_text": query_text})

    @mcp.tool()
    def query_metric(
        metric_name: str,
        group_by: list[str] | None = None,
        filters: dict[str, Any] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> str:
        """Query governed KPI (first_pass_yield, oee, mtbf, unplanned_downtime_hours) with mandatory filters."""
        return toolset.execute(
            "query_metric",
            {
                "metric_name": metric_name,
                "group_by": group_by,
                "filters": filters,
                "date_from": date_from,
                "date_to": date_to,
            },
        )

    @mcp.tool()
    def trace_alarm_root_cause(
        machine_id: str | None = None,
        alarm_code: str | None = None,
    ) -> str:
        """Bounded 2-3 hop Neo4j root-cause trace: Machine -> AlarmCode -> FailureMode + suspected lots."""
        return toolset.execute(
            "trace_alarm_root_cause",
            {"machine_id": machine_id, "alarm_code": alarm_code},
        )

    @mcp.tool()
    def analyze_bom_impact(
        part_id: str | None = None,
        machine_id: str | None = None,
        only_active_mp: bool = True,
    ) -> str:
        """Bounded 3-hop BOM impact propagation + approved 2nd-source substitutes and standby lots."""
        return toolset.execute(
            "analyze_bom_impact",
            {"part_id": part_id, "machine_id": machine_id, "only_active_mp": only_active_mp},
        )

    @mcp.tool()
    def trace_lot_lineage(
        lot_id: str | None = None,
        work_order_id: str | None = None,
        machine_id: str | None = None,
    ) -> str:
        """Forward (lot_id) & backward (work_order_id / machine_id) MaterialLot traceability + yield comparison."""
        return toolset.execute(
            "trace_lot_lineage",
            {"lot_id": lot_id, "work_order_id": work_order_id, "machine_id": machine_id},
        )

    @mcp.tool()
    def search_sop_knowledge(
        query: str,
        entity_id: str | None = None,
        doc_type: str | None = None,
        top_k: int = 5,
    ) -> str:
        """Hybrid GraphRAG (pgvector + Neo4j 2-hop expansion with RRF) over SOPs, OEM manuals, datasheets & shift logs."""
        return toolset.execute(
            "search_sop_knowledge",
            {"query": query, "entity_id": entity_id, "doc_type": doc_type, "top_k": top_k},
        )

    @mcp.tool()
    def query_equipment_spec(
        machine_id: str | None = None,
        param_name: str | None = None,
        alarm_code: str | None = None,
    ) -> str:
        """Query structured OEM equipment parameter redlines, alarm thresholds, and certified spare parts."""
        return toolset.execute(
            "query_equipment_spec",
            {"machine_id": machine_id, "param_name": param_name, "alarm_code": alarm_code},
        )

    @mcp.tool()
    def query_realtime_telemetry(
        machine_id: str | None = None,
        param_name: str | None = None,
        limit: int = 20,
    ) -> str:
        """Query latest 1-minute Kafka/Flink streaming telemetry windows and live threshold breach alerts."""
        return toolset.execute(
            "query_realtime_telemetry",
            {"machine_id": machine_id, "param_name": param_name, "limit": limit},
        )

    @mcp.tool()
    def propose_maintenance_ticket(
        machine_id: str,
        alarm_code: str,
        suspected_failure_mode_id: str,
        priority: str,
        suggested_steps: list[str],
    ) -> str:
        """Draft a human-in-the-loop maintenance work order proposal (PENDING_CONFIRMATION)."""
        return toolset.execute(
            "propose_maintenance_ticket",
            {
                "machine_id": machine_id,
                "alarm_code": alarm_code,
                "suspected_failure_mode_id": suspected_failure_mode_id,
                "priority": priority,
                "suggested_steps": suggested_steps,
            },
        )

    @mcp.tool()
    def propose_lot_quarantine(
        lot_id: str,
        reason: str,
        impacted_work_order_ids: list[str] | None = None,
    ) -> str:
        """Draft a human-in-the-loop MaterialLot quarantine proposal (PENDING_CONFIRMATION)."""
        return toolset.execute(
            "propose_lot_quarantine",
            {
                "lot_id": lot_id,
                "reason": reason,
                "impacted_work_order_ids": impacted_work_order_ids,
            },
        )

    return mcp


def run_mcp_server() -> None:
    """Start the DataAgent-Ontology MCP Server on stdio transport."""
    server = build_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    run_mcp_server()
