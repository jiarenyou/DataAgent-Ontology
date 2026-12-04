"""Dynamic Ontology Query Compiler (OSDK-style Object Set SQL & Bounded-Hop Cypher).

Turns ontology/objects.yaml and ontology/relations.yaml into a true runtime execution
engine: any new ObjectDef or RelationDef added via Ontology Studio becomes immediately
queryable by the Agent without writing new hardcoded Python tools.

Security guarantees:
- All table, label, relation, and column identifiers are strictly whitelisted against
  the loaded OntologyRegistry (and regex-checked).
- All filter values are bound via parameterized SQL (%s) or Cypher ($param).
- Every compiled SQL statement is AST-verified via `validate_readonly_select_sql` (sqlglot).
- Graph traversals hard-enforce `1 <= hops <= ontology.max_traversal_hops`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg
from neo4j import GraphDatabase
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings
from dataagent_ontology.knowledge_store.pg_store import validate_readonly_select_sql
from dataagent_ontology.ontology_loader import (
    SAFE_IDENT_RE,
    SAFE_TABLE_RE,
    OntologyRegistry,
    RelationDef,
)

ALLOWED_FILTER_OPS = frozenset({"eq", "ne", "gt", "gte", "lt", "lte", "in", "contains"})
ALLOWED_AGG_FUNCS = frozenset({"count", "sum", "avg", "min", "max"})


@dataclass
class CompiledObjectQuery:
    object_type: str
    gold_table: str
    sql: str
    params: list[Any]
    selected_columns: list[str]


@dataclass
class CompiledLinkTraversal:
    start_object: str
    start_label: str
    start_pk: str
    relation_path: list[str]
    target_object: str
    target_label: str
    cypher: str
    params: dict[str, Any]


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {}
        for k, v in row.items():
            if hasattr(v, "isoformat"):
                item[k] = v.isoformat()
            elif hasattr(v, "__float__") and not isinstance(v, (int, float, bool)):
                item[k] = float(v)
            else:
                item[k] = v
        out.append(item)
    return out


class OntologyQueryCompiler:
    """Compiles and executes ontology-governed Object Set queries and bounded link traversals."""

    def __init__(
        self,
        settings: Settings,
        ontology: OntologyRegistry,
        neo4j_driver: Any | None = None,
    ) -> None:
        self.settings = settings
        self.ontology = ontology
        self._neo4j_driver = neo4j_driver

    # ------------------------------------------------------------------
    # 1. Dynamic Object Set SQL Compiler (PostgreSQL Gold/Silver)
    # ------------------------------------------------------------------
    def compile_object_query(
        self,
        object_type: str,
        filters: list[dict[str, Any]] | None = None,
        select_fields: list[str] | None = None,
        group_by: list[str] | None = None,
        aggregations: list[dict[str, Any]] | None = None,
        order_by: list[dict[str, Any]] | None = None,
        limit: int = 50,
    ) -> CompiledObjectQuery:
        """Pure-Python deterministic compiler: Ontology ObjectDef -> AST-checked SELECT SQL."""
        if object_type not in self.ontology.objects:
            raise ValueError(
                f"Unknown object_type '{object_type}'. Available objects: {sorted(self.ontology.objects)}"
            )

        obj_def = self.ontology.objects[object_type]
        if not SAFE_TABLE_RE.match(obj_def.gold_table):
            raise ValueError(f"Unsafe gold_table '{obj_def.gold_table}' for object '{object_type}'.")

        allowed_props = {p.name for p in obj_def.properties}
        capped_limit = min(max(int(limit), 1), 200)

        group_cols = list(group_by or [])
        for col in group_cols:
            if col not in allowed_props or not SAFE_IDENT_RE.match(col):
                raise ValueError(
                    f"Invalid group_by field '{col}' for '{object_type}'. Allowed: {sorted(allowed_props)}"
                )

        select_parts: list[str] = []
        selected_names: list[str] = []

        if aggregations:
            for col in group_cols:
                select_parts.append(col)
                selected_names.append(col)
            for idx, agg in enumerate(aggregations):
                func = str(agg.get("func", "")).strip().lower()
                if func not in ALLOWED_AGG_FUNCS:
                    raise ValueError(
                        f"Unsupported aggregation func '{func}'. Allowed: {sorted(ALLOWED_AGG_FUNCS)}"
                    )
                field = agg.get("field")
                alias = str(agg.get("alias") or f"{func}_{field or 'all'}_{idx}").strip()
                if not SAFE_IDENT_RE.match(alias):
                    raise ValueError(f"Invalid aggregation alias '{alias}'.")
                if func == "count" and (field is None or field == "*"):
                    select_parts.append(f"COUNT(*)::int AS {alias}")
                else:
                    if not isinstance(field, str) or field not in allowed_props or not SAFE_IDENT_RE.match(field):
                        raise ValueError(
                            f"Invalid aggregation field '{field}' for '{object_type}'. "
                            f"Allowed: {sorted(allowed_props)}"
                        )
                    if func == "count":
                        select_parts.append(f"COUNT({field})::int AS {alias}")
                    elif func == "avg":
                        select_parts.append(f"ROUND(AVG({field})::numeric, 4)::float AS {alias}")
                    else:
                        select_parts.append(f"{func.upper()}({field}) AS {alias}")
                selected_names.append(alias)
        else:
            if select_fields:
                for col in select_fields:
                    if col not in allowed_props or not SAFE_IDENT_RE.match(col):
                        raise ValueError(
                            f"Invalid select field '{col}' for '{object_type}'. Allowed: {sorted(allowed_props)}"
                        )
                    select_parts.append(col)
                    selected_names.append(col)
            else:
                for p in obj_def.properties:
                    select_parts.append(p.name)
                    selected_names.append(p.name)

        where_clauses: list[str] = []
        params: list[Any] = []
        for f in filters or []:
            field = str(f.get("field", "")).strip()
            op = str(f.get("op", "eq")).strip().lower()
            val = f.get("value")
            if field not in allowed_props or not SAFE_IDENT_RE.match(field):
                raise ValueError(
                    f"Invalid filter field '{field}' for '{object_type}'. Allowed: {sorted(allowed_props)}"
                )
            if op not in ALLOWED_FILTER_OPS:
                raise ValueError(f"Unsupported filter op '{op}'. Allowed: {sorted(ALLOWED_FILTER_OPS)}")

            if op == "eq":
                where_clauses.append(f"{field} = %s")
                params.append(val)
            elif op == "ne":
                where_clauses.append(f"{field} <> %s")
                params.append(val)
            elif op == "gt":
                where_clauses.append(f"{field} > %s")
                params.append(val)
            elif op == "gte":
                where_clauses.append(f"{field} >= %s")
                params.append(val)
            elif op == "lt":
                where_clauses.append(f"{field} < %s")
                params.append(val)
            elif op == "lte":
                where_clauses.append(f"{field} <= %s")
                params.append(val)
            elif op == "in":
                if not isinstance(val, list) or not val:
                    raise ValueError(f"Filter op 'in' for '{field}' requires a non-empty list.")
                where_clauses.append(f"{field} = ANY(%s)")
                params.append(val)
            elif op == "contains":
                where_clauses.append(f"CAST({field} AS TEXT) ILIKE %s")
                params.append(f"%{val}%")

        sql = f"SELECT {', '.join(select_parts)} FROM {obj_def.gold_table}"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        if group_cols:
            sql += " GROUP BY " + ", ".join(group_cols)

        order_clauses: list[str] = []
        allowed_order_targets = allowed_props | set(selected_names)
        for ob in order_by or []:
            ofield = str(ob.get("field", "")).strip()
            odir = str(ob.get("direction", "asc")).strip().upper()
            if ofield not in allowed_order_targets or not SAFE_IDENT_RE.match(ofield):
                raise ValueError(
                    f"Invalid order_by field '{ofield}'. Allowed: {sorted(allowed_order_targets)}"
                )
            if odir not in ("ASC", "DESC"):
                raise ValueError(f"Invalid order_by direction '{odir}'. Allowed: ASC | DESC")
            order_clauses.append(f"{ofield} {odir}")
        if order_clauses:
            sql += " ORDER BY " + ", ".join(order_clauses)
        elif not aggregations:
            sql += f" ORDER BY {obj_def.primary_key} ASC"

        sql += f" LIMIT {capped_limit}"

        # Mandatory sqlglot AST read-only verification before returning!
        ast_probe_sql = sql.replace("= ANY(%s)", "IN ('__PARAM__')").replace("%s", "'__PARAM__'")
        validate_readonly_select_sql(ast_probe_sql)

        return CompiledObjectQuery(
            object_type=object_type,
            gold_table=obj_def.gold_table,
            sql=sql,
            params=params,
            selected_columns=selected_names,
        )

    def query_objects(
        self,
        object_type: str,
        filters: list[dict[str, Any]] | None = None,
        select_fields: list[str] | None = None,
        group_by: list[str] | None = None,
        aggregations: list[dict[str, Any]] | None = None,
        order_by: list[dict[str, Any]] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Compile and execute a dynamic Ontology Object Set query against PostgreSQL."""
        try:
            compiled = self.compile_object_query(
                object_type=object_type,
                filters=filters,
                select_fields=select_fields,
                group_by=group_by,
                aggregations=aggregations,
                order_by=order_by,
                limit=limit,
            )
        except ValueError as exc:
            return {"error": str(exc)}

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '5000ms'")
                cur.execute(compiled.sql, compiled.params)
                rows = _serialize_rows(cur.fetchall())

        return {
            "object_type": compiled.object_type,
            "gold_table": compiled.gold_table,
            "compiled_sql": compiled.sql,
            "row_count": len(rows),
            "rows": rows,
        }

    # ------------------------------------------------------------------
    # 2. Dynamic Bounded-Hop Graph Link Traversal Compiler (Neo4j)
    # ------------------------------------------------------------------
    def compile_link_traversal(
        self,
        start_object: str,
        start_id: str,
        relation_path: list[str],
        limit: int = 50,
    ) -> CompiledLinkTraversal:
        """Compile a 1..max_traversal_hops Ontology link chain into safe parameterized Cypher."""
        if start_object not in self.ontology.objects:
            raise ValueError(
                f"Unknown start_object '{start_object}'. Available: {sorted(self.ontology.objects)}"
            )
        if not relation_path:
            raise ValueError("relation_path must contain at least 1 relation name.")
        if len(relation_path) > self.ontology.max_traversal_hops:
            raise ValueError(
                f"relation_path length {len(relation_path)} exceeds max_traversal_hops "
                f"({self.ontology.max_traversal_hops})."
            )

        start_def = self.ontology.objects[start_object]
        curr_obj_name = start_object
        pattern_parts: list[str] = [f"(n0:{start_def.neo4j_label})"]
        rel_vars: list[str] = []

        for idx, rel_name in enumerate(relation_path):
            if rel_name not in self.ontology.relations:
                raise ValueError(
                    f"Unknown relation '{rel_name}' at hop {idx + 1}. "
                    f"Available: {sorted(self.ontology.relations)}"
                )
            rel_def: RelationDef = self.ontology.relations[rel_name]
            rvar = f"r{idx}"
            rel_vars.append(rvar)

            # Determine traversal direction automatically from ontology schema
            if rel_def.from_object == curr_obj_name and rel_def.to_object == curr_obj_name:
                next_obj_name = curr_obj_name
                next_label = self.ontology.objects[next_obj_name].neo4j_label
                pattern_parts.append(f"-[{rvar}:{rel_def.name}]-(n{idx + 1}:{next_label})")
            elif rel_def.from_object == curr_obj_name:
                next_obj_name = rel_def.to_object
                next_label = self.ontology.objects[next_obj_name].neo4j_label
                pattern_parts.append(f"-[{rvar}:{rel_def.name}]->(n{idx + 1}:{next_label})")
            elif rel_def.to_object == curr_obj_name:
                next_obj_name = rel_def.from_object
                next_label = self.ontology.objects[next_obj_name].neo4j_label
                pattern_parts.append(f"<-[{rvar}:{rel_def.name}]-(n{idx + 1}:{next_label})")
            else:
                raise ValueError(
                    f"Relation '{rel_name}' ({rel_def.from_object} -> {rel_def.to_object}) "
                    f"cannot attach to current object '{curr_obj_name}' at hop {idx + 1}."
                )
            curr_obj_name = next_obj_name

        target_def = self.ontology.objects[curr_obj_name]
        last_node_var = f"n{len(relation_path)}"
        rel_props_expr = "[" + ", ".join(f"{{type: type({rv}), props: properties({rv})}}" for rv in rel_vars) + "]"

        cypher = (
            f"MATCH {''.join(pattern_parts)}\n"
            f"WHERE toUpper(toString(n0.{start_def.primary_key})) = toUpper($start_id)\n"
            f"RETURN properties(n0) AS start_node, "
            f"properties({last_node_var}) AS target_node, "
            f"{rel_props_expr} AS hops\n"
            f"LIMIT $limit"
        )

        capped_limit = min(max(int(limit), 1), 200)
        return CompiledLinkTraversal(
            start_object=start_object,
            start_label=start_def.neo4j_label,
            start_pk=start_def.primary_key,
            relation_path=list(relation_path),
            target_object=curr_obj_name,
            target_label=target_def.neo4j_label,
            cypher=cypher,
            params={"start_id": str(start_id).strip(), "limit": capped_limit},
        )

    def traverse_links(
        self,
        start_object: str,
        start_id: str,
        relation_path: list[str],
        limit: int = 50,
    ) -> dict[str, Any]:
        """Compile and execute a bounded-hop ontology link traversal against Neo4j."""
        try:
            compiled = self.compile_link_traversal(
                start_object=start_object,
                start_id=start_id,
                relation_path=relation_path,
                limit=limit,
            )
        except ValueError as exc:
            return {"error": str(exc)}

        owns_driver = self._neo4j_driver is None
        driver = self._neo4j_driver or GraphDatabase.driver(
            self.settings.neo4j_uri,
            auth=(self.settings.neo4j_user, self.settings.neo4j_password),
        )
        try:
            with driver.session() as session:
                records = [dict(r) for r in session.run(compiled.cypher, **compiled.params)]
        finally:
            if owns_driver:
                driver.close()

        # Normalize Neo4j temporal values for JSON output
        def _clean(val: Any) -> Any:
            if isinstance(val, dict):
                return {k: _clean(v) for k, v in val.items()}
            if isinstance(val, list):
                return [_clean(x) for x in val]
            if hasattr(val, "isoformat"):
                return val.isoformat()
            return val

        cleaned_matches = [_clean(rec) for rec in records]
        return {
            "start_object": compiled.start_object,
            "start_id": compiled.params["start_id"],
            "relation_path": compiled.relation_path,
            "target_object": compiled.target_object,
            "hop_count": len(compiled.relation_path),
            "max_traversal_hops": self.ontology.max_traversal_hops,
            "compiled_cypher": compiled.cypher,
            "match_count": len(cleaned_matches),
            "matches": cleaned_matches,
        }
