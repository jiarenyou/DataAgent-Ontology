"""Neo4j bounded-hop (<= 3 hops) Ontology Graph Query Engine."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from neo4j import GraphDatabase

from dataagent_ontology.config import Settings

if TYPE_CHECKING:
    from dataagent_ontology.ontology_loader import OntologyRegistry


class Neo4jKnowledgeStore:
    """Parameterized, read-only, bounded-hop graph queries over the 7-object Ontology."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )

    @property
    def driver(self):
        """Expose underlying Neo4j driver for sharing across runtime stores."""
        return self._driver

    def close(self) -> None:
        self._driver.close()

    def trace_alarm_root_cause(
        self,
        machine_id: str | None = None,
        alarm_code: str | None = None,
    ) -> dict[str, Any]:
        """Bounded 2-3 hop traversal: Machine -> EMITS_ALARM -> AlarmCode -> INDICATES -> FailureMode
        (+ any suspected MaterialLot linked to that FailureMode).
        """
        with self._driver.session() as session:
            records = session.run(
                """
                MATCH (l:ProductionLine)-[:HAS_MACHINE]->(m:Machine)-[e:EMITS_ALARM]->(a:AlarmCode)
                WHERE ($machine_id IS NULL OR toUpper(m.machine_id) = toUpper($machine_id))
                  AND ($alarm_code IS NULL OR toUpper(a.alarm_code) = toUpper($alarm_code))
                OPTIONAL MATCH (a)-[ind:INDICATES]->(f:FailureMode)
                OPTIONAL MATCH (lot:MaterialLot)-[sc:SUSPECTED_CAUSE_OF]->(f)
                RETURN
                    l.line_id             AS line_id,
                    m.machine_id          AS machine_id,
                    m.machine_name        AS machine_name,
                    m.machine_type        AS machine_type,
                    a.alarm_code          AS alarm_code,
                    a.alarm_name          AS alarm_name,
                    a.severity            AS severity,
                    a.description         AS alarm_description,
                    e.occurrence_count    AS occurrence_count,
                    e.last_occurred_at    AS last_occurred_at,
                    f.failure_mode_id     AS failure_mode_id,
                    f.failure_name        AS failure_name,
                    f.category            AS failure_category,
                    f.typical_root_cause  AS typical_root_cause,
                    f.recommended_check   AS recommended_check,
                    ind.confidence        AS confidence,
                    collect(DISTINCT CASE WHEN lot IS NOT NULL THEN {
                        lot_id: lot.lot_id,
                        supplier_name: lot.supplier_name,
                        iqc_status: lot.iqc_status,
                        defect_rate_delta: sc.defect_rate_delta,
                        investigation_status: sc.status
                    } END) AS suspected_lots
                ORDER BY e.occurrence_count DESC
                """,
                machine_id=machine_id,
                alarm_code=alarm_code,
            )
            rows = [dict(r) for r in records]

        for r in rows:
            r["suspected_lots"] = [x for x in r["suspected_lots"] if x is not None]

        return {
            "hop_limit_enforced": 3,
            "filter": {"machine_id": machine_id, "alarm_code": alarm_code},
            "matches": rows,
        }

    def analyze_bom_impact(
        self,
        part_id: str | None = None,
        machine_id: str | None = None,
        only_active_mp: bool = True,
    ) -> dict[str, Any]:
        """Bounded 1-3 hop upstream BOM traversal:
        (Machine -> PRODUCES_PART ->)? SeedPart <-[:BOM_CHILD*0..3]- AffectedPart <-[:FOR_PRODUCT]- WorkOrder
        plus approved 2nd-source SUBSTITUTE_FOR parts and their MaterialLots.
        """
        with self._driver.session() as session:
            # 1. Determine seed parts (from part_id or from machine_id)
            if part_id:
                seed_rows = [
                    dict(r)
                    for r in session.run(
                        """
                        MATCH (p:Part)
                        WHERE toUpper(p.part_id) = toUpper($part_id)
                        RETURN p.part_id AS part_id, p.part_name AS part_name, p.part_level AS part_level
                        """,
                        part_id=part_id,
                    )
                ]
            elif machine_id:
                seed_rows = [
                    dict(r)
                    for r in session.run(
                        """
                        MATCH (m:Machine)-[:PRODUCES_PART]->(p:Part)
                        WHERE toUpper(m.machine_id) = toUpper($machine_id)
                        RETURN DISTINCT p.part_id AS part_id, p.part_name AS part_name, p.part_level AS part_level
                        """,
                        machine_id=machine_id,
                    )
                ]
            else:
                return {"error": "Provide either part_id or machine_id."}

            if not seed_rows:
                return {"seed_parts": [], "impacted_parts": [], "impacted_work_orders": [], "substitutes": []}

            seed_ids = [s["part_id"] for s in seed_rows]

            # 2. Upstream BOM propagation (bounded 0..3 hops)
            impacted_parts = [
                dict(r)
                for r in session.run(
                    """
                    MATCH path = (ancestor:Part)-[:BOM_CHILD*0..3]->(seed:Part)
                    WHERE seed.part_id IN $seed_ids
                    RETURN DISTINCT
                        seed.part_id        AS seed_part_id,
                        ancestor.part_id    AS affected_part_id,
                        ancestor.part_name  AS affected_part_name,
                        ancestor.part_level AS affected_part_level,
                        length(path)        AS bom_hops
                    ORDER BY bom_hops ASC, affected_part_id ASC
                    """,
                    seed_ids=seed_ids,
                )
            ]

            affected_ids = sorted({r["affected_part_id"] for r in impacted_parts})

            # 3. Impacted Work Orders
            wo_query = """
                MATCH (w:WorkOrder)-[:FOR_PRODUCT]->(p:Part)
                WHERE p.part_id IN $affected_ids
                  AND ($only_active_mp = FALSE OR (w.order_type = 'MP' AND w.status IN ['IN_PROGRESS', 'PLANNED']))
                RETURN
                    w.work_order_id     AS work_order_id,
                    w.order_type        AS order_type,
                    w.status            AS status,
                    w.line_id           AS line_id,
                    w.planned_qty       AS planned_qty,
                    w.completed_qty     AS completed_qty,
                    (w.planned_qty - w.completed_qty) AS remaining_qty,
                    w.due_date          AS due_date,
                    w.customer_priority AS customer_priority,
                    p.part_id           AS product_part_id,
                    p.part_name         AS product_part_name,
                    p.part_level        AS product_part_level
                ORDER BY w.customer_priority ASC, w.due_date ASC
            """
            impacted_work_orders = [
                dict(r)
                for r in session.run(
                    wo_query,
                    affected_ids=affected_ids,
                    only_active_mp=only_active_mp,
                )
            ]

            # 4. Approved 2nd-source substitutes & standby lots
            substitutes = [
                dict(r)
                for r in session.run(
                    """
                    MATCH (alt:Part)-[sub:SUBSTITUTE_FOR]->(pri:Part)
                    WHERE pri.part_id IN $seed_ids
                    OPTIONAL MATCH (lot:MaterialLot)-[:IS_LOT_OF]->(alt)
                    RETURN
                        pri.part_id              AS primary_part_id,
                        alt.part_id              AS substitute_part_id,
                        alt.part_name            AS substitute_part_name,
                        sub.ecn_no               AS ecn_no,
                        sub.qualification_status AS qualification_status,
                        sub.priority             AS priority,
                        collect(DISTINCT CASE WHEN lot IS NOT NULL THEN {
                            lot_id: lot.lot_id,
                            supplier_name: lot.supplier_name,
                            iqc_status: lot.iqc_status,
                            qty_received: lot.qty_received
                        } END) AS available_lots
                    ORDER BY sub.priority ASC
                    """,
                    seed_ids=seed_ids,
                )
            ]
            for s in substitutes:
                s["available_lots"] = [x for x in s["available_lots"] if x is not None]

        remaining_by_level: dict[str, int] = {}
        for wo in impacted_work_orders:
            lvl = wo["product_part_level"]
            remaining_by_level[lvl] = remaining_by_level.get(lvl, 0) + int(wo["remaining_qty"])

        return {
            "hop_limit_enforced": 3,
            "only_active_mp": only_active_mp,
            "seed_parts": seed_rows,
            "impacted_parts": impacted_parts,
            "impacted_work_orders": impacted_work_orders,
            "impact_summary": {
                "total_work_orders": len(impacted_work_orders),
                "remaining_qty_by_level": remaining_by_level,
                "total_remaining_qty_all_levels": sum(remaining_by_level.values()),
            },
            "substitutes": substitutes,
        }

    def trace_lot_forward(self, lot_id: str) -> dict[str, Any]:
        """Forward Lot Traceability: MaterialLot -> Part, Machines, WorkOrders, FailureModes, Substitutes."""
        with self._driver.session() as session:
            lot_rec = session.run(
                """
                MATCH (lot:MaterialLot)-[:IS_LOT_OF]->(p:Part)
                WHERE toUpper(lot.lot_id) = toUpper($lot_id)
                OPTIONAL MATCH (lot)-[sc:SUSPECTED_CAUSE_OF]->(f:FailureMode)
                RETURN
                    lot.lot_id        AS lot_id,
                    lot.supplier_id   AS supplier_id,
                    lot.supplier_name AS supplier_name,
                    lot.received_date AS received_date,
                    lot.iqc_status    AS iqc_status,
                    lot.qty_received  AS qty_received,
                    p.part_id         AS part_id,
                    p.part_name       AS part_name,
                    collect(DISTINCT CASE WHEN f IS NOT NULL THEN {
                        failure_mode_id: f.failure_mode_id,
                        failure_name: f.failure_name,
                        defect_rate_delta: sc.defect_rate_delta,
                        status: sc.status
                    } END) AS suspected_failure_modes
                """,
                lot_id=lot_id,
            ).single()

            if not lot_rec:
                return {"error": f"MaterialLot '{lot_id}' not found."}

            lot_info = dict(lot_rec)
            lot_info["suspected_failure_modes"] = [
                x for x in lot_info["suspected_failure_modes"] if x is not None
            ]

            machines_used = [
                dict(r)
                for r in session.run(
                    """
                    MATCH (lot:MaterialLot)-[r:CONSUMED_ON]->(m:Machine)
                    WHERE toUpper(lot.lot_id) = toUpper($lot_id)
                    RETURN
                        m.machine_id   AS machine_id,
                        m.machine_name AS machine_name,
                        m.line_id      AS line_id,
                        r.shift        AS shift,
                        r.start_time   AS start_time,
                        r.end_time     AS end_time,
                        r.qty_loaded   AS qty_loaded
                    ORDER BY r.start_time ASC
                    """,
                    lot_id=lot_id,
                )
            ]

            consumed_work_orders = [
                dict(r)
                for r in session.run(
                    """
                    MATCH (w:WorkOrder)-[r:CONSUMED_LOT]->(lot:MaterialLot)
                    WHERE toUpper(lot.lot_id) = toUpper($lot_id)
                    MATCH (w)-[:FOR_PRODUCT]->(prod:Part)
                    RETURN
                        w.work_order_id     AS work_order_id,
                        w.order_type        AS order_type,
                        w.status            AS status,
                        w.line_id           AS line_id,
                        w.planned_qty       AS planned_qty,
                        w.completed_qty     AS completed_qty,
                        w.due_date          AS due_date,
                        w.customer_priority AS customer_priority,
                        prod.part_id        AS product_part_id,
                        prod.part_name      AS product_part_name,
                        prod.part_level     AS product_part_level,
                        r.qty_used          AS qty_used,
                        r.usage_date        AS usage_date
                    ORDER BY r.usage_date ASC, w.work_order_id ASC
                    """,
                    lot_id=lot_id,
                )
            ]

            substitutes = [
                dict(r)
                for r in session.run(
                    """
                    MATCH (lot:MaterialLot)-[:IS_LOT_OF]->(pri:Part)<-[sub:SUBSTITUTE_FOR]-(alt:Part)
                    WHERE toUpper(lot.lot_id) = toUpper($lot_id)
                    OPTIONAL MATCH (alt_lot:MaterialLot)-[:IS_LOT_OF]->(alt)
                    RETURN
                        alt.part_id              AS substitute_part_id,
                        alt.part_name            AS substitute_part_name,
                        sub.ecn_no               AS ecn_no,
                        sub.qualification_status AS qualification_status,
                        collect(DISTINCT CASE WHEN alt_lot IS NOT NULL THEN {
                            lot_id: alt_lot.lot_id,
                            supplier_name: alt_lot.supplier_name,
                            iqc_status: alt_lot.iqc_status,
                            qty_received: alt_lot.qty_received
                        } END) AS available_lots
                    """,
                    lot_id=lot_id,
                )
            ]
            for s in substitutes:
                s["available_lots"] = [x for x in s["available_lots"] if x is not None]

        return {
            "direction": "forward",
            "hop_limit_enforced": 3,
            "lot_info": lot_info,
            "machines_loaded": machines_used,
            "impacted_work_orders": consumed_work_orders,
            "approved_substitutes": substitutes,
        }

    def trace_lot_backward(
        self,
        work_order_id: str | None = None,
        machine_id: str | None = None,
    ) -> dict[str, Any]:
        """Backward Lot Traceability: from an anomalous WorkOrder or Machine back to consumed MaterialLots."""
        with self._driver.session() as session:
            if work_order_id:
                rows = [
                    dict(r)
                    for r in session.run(
                        """
                        MATCH (w:WorkOrder)-[cl:CONSUMED_LOT]->(lot:MaterialLot)-[:IS_LOT_OF]->(p:Part)
                        WHERE toUpper(w.work_order_id) = toUpper($work_order_id)
                        OPTIONAL MATCH (lot)-[sc:SUSPECTED_CAUSE_OF]->(f:FailureMode)
                        OPTIONAL MATCH (alt:Part)-[sub:SUBSTITUTE_FOR]->(p)
                        OPTIONAL MATCH (alt_lot:MaterialLot)-[:IS_LOT_OF]->(alt)
                        RETURN
                            w.work_order_id   AS work_order_id,
                            w.order_type      AS order_type,
                            w.status          AS work_order_status,
                            lot.lot_id        AS lot_id,
                            lot.supplier_name AS supplier_name,
                            lot.iqc_status    AS iqc_status,
                            p.part_id         AS part_id,
                            p.part_name       AS part_name,
                            cl.qty_used       AS qty_used,
                            cl.usage_date     AS usage_date,
                            f.failure_mode_id AS suspected_failure_mode_id,
                            f.failure_name    AS suspected_failure_name,
                            sc.defect_rate_delta AS defect_rate_delta,
                            sc.status         AS investigation_status,
                            alt.part_id       AS substitute_part_id,
                            alt.part_name     AS substitute_part_name,
                            sub.ecn_no        AS substitute_ecn_no,
                            collect(DISTINCT CASE WHEN alt_lot IS NOT NULL THEN {
                                lot_id: alt_lot.lot_id,
                                supplier_name: alt_lot.supplier_name,
                                iqc_status: alt_lot.iqc_status,
                                qty_received: alt_lot.qty_received
                            } END) AS substitute_lots
                        ORDER BY sc.defect_rate_delta DESC
                        """,
                        work_order_id=work_order_id,
                    )
                ]
            elif machine_id:
                rows = [
                    dict(r)
                    for r in session.run(
                        """
                        MATCH (lot:MaterialLot)-[co:CONSUMED_ON]->(m:Machine)
                        WHERE toUpper(m.machine_id) = toUpper($machine_id)
                        MATCH (lot)-[:IS_LOT_OF]->(p:Part)
                        OPTIONAL MATCH (lot)-[sc:SUSPECTED_CAUSE_OF]->(f:FailureMode)
                        RETURN
                            m.machine_id      AS machine_id,
                            lot.lot_id        AS lot_id,
                            lot.supplier_name AS supplier_name,
                            lot.iqc_status    AS iqc_status,
                            p.part_id         AS part_id,
                            p.part_name       AS part_name,
                            co.shift          AS shift,
                            co.start_time     AS start_time,
                            co.end_time       AS end_time,
                            co.qty_loaded     AS qty_loaded,
                            f.failure_mode_id AS suspected_failure_mode_id,
                            f.failure_name    AS suspected_failure_name,
                            sc.defect_rate_delta AS defect_rate_delta,
                            sc.status         AS investigation_status
                        ORDER BY co.start_time DESC
                        """,
                        machine_id=machine_id,
                    )
                ]
            else:
                return {"error": "Provide either work_order_id or machine_id for backward trace."}

        for r in rows:
            if "substitute_lots" in r:
                r["substitute_lots"] = [x for x in r["substitute_lots"] if x is not None]

        return {
            "direction": "backward",
            "hop_limit_enforced": 3,
            "filter": {"work_order_id": work_order_id, "machine_id": machine_id},
            "consumed_lots": rows,
        }

    def get_full_graph(self, ontology: OntologyRegistry | None = None) -> dict[str, Any]:
        """Export the live Neo4j Ontology Graph (all nodes + edges) for the Phase 4 Workbench UI."""
        label_to_pk: dict[str, str] = {}
        if ontology is not None:
            for obj in ontology.objects.values():
                label_to_pk[obj.neo4j_label] = obj.primary_key

        pk_fields = (
            "line_id",
            "machine_id",
            "alarm_code",
            "failure_mode_id",
            "part_id",
            "lot_id",
            "work_order_id",
            "doc_id",
            "ticket_id",
            "fixture_id",
            "head_id",
            "unit_sn",
        )
        name_fields = (
            "line_name",
            "machine_name",
            "alarm_name",
            "failure_name",
            "part_name",
            "title",
            "supplier_name",
            "product_part_id",
            "fixture_name",
            "nozzle_model",
            "priority",
            "name",
        )

        nodes: list[dict[str, Any]] = []
        elem_to_biz_id: dict[str, str] = {}
        edges: list[dict[str, Any]] = []

        with self._driver.session() as session:
            for rec in session.run(
                "MATCH (n) RETURN elementId(n) AS eid, labels(n) AS labels, properties(n) AS props"
            ):
                props = {}
                for k, v in dict(rec["props"]).items():
                    props[k] = v.isoformat() if hasattr(v, "isoformat") else v
                labels = list(rec["labels"] or [])
                matched_label = next((lbl for lbl in labels if lbl in label_to_pk), None)
                label = matched_label or (labels[0] if labels else "Entity")

                biz_id: str | None = None
                if matched_label is not None:
                    declared_pk = label_to_pk[matched_label]
                    if (
                        declared_pk in props
                        and props[declared_pk] is not None
                        and str(props[declared_pk]) != ""
                    ):
                        biz_id = str(props[declared_pk])

                if biz_id is None:
                    biz_id = next(
                        (
                            str(props[f])
                            for f in pk_fields
                            if f in props and props[f] is not None and str(props[f]) != ""
                        ),
                        rec["eid"],
                    )

                display = next(
                    (
                        str(props[f])
                        for f in name_fields
                        if f in props and props[f] is not None and str(props[f]) != ""
                    ),
                    biz_id,
                )
                elem_to_biz_id[rec["eid"]] = biz_id
                nodes.append(
                    {
                        "id": biz_id,
                        "label": label,
                        "display": display,
                        "properties": props,
                    }
                )

            for idx, rec in enumerate(
                session.run(
                    "MATCH (a)-[r]->(b) "
                    "RETURN elementId(a) AS src, elementId(b) AS dst, type(r) AS rtype, properties(r) AS props"
                )
            ):
                src_id = elem_to_biz_id.get(rec["src"])
                dst_id = elem_to_biz_id.get(rec["dst"])
                if not src_id or not dst_id:
                    continue
                rprops = {
                    k: (v.isoformat() if hasattr(v, "isoformat") else v)
                    for k, v in dict(rec["props"]).items()
                }
                edges.append(
                    {
                        "id": f"e-{idx}",
                        "source": src_id,
                        "target": dst_id,
                        "type": rec["rtype"],
                        "properties": rprops,
                    }
                )

        return {"nodes": nodes, "edges": edges}
