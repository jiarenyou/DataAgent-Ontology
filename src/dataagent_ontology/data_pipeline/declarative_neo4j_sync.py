"""Declarative, lossless, MERGE-only incremental Neo4j synchronizer.

Reads certified ObjectDef and RelationDef (with physical RelationMappingDef) definitions
from OntologyRegistry, validates every identifier against strict regex whitelists and
live PostgreSQL information_schema metadata, creates missing uniqueness constraints, and
upserts nodes and relationships without removing any existing graph data.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from neo4j import GraphDatabase
from psycopg import sql

from dataagent_ontology.config import Settings
from dataagent_ontology.ontology_loader import (
    OntologyRegistry,
    validate_safe_identifier,
    validate_safe_table_name,
)

_ALLOWED_SCHEMAS = ("gold", "silver")


def _neo4j_value(value: Any) -> Any:
    """Convert Python/PostgreSQL values to Neo4j-compatible property values."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", errors="replace")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        converted = [_neo4j_value(item) for item in value]
        if any(isinstance(item, (dict, list)) for item in converted):
            return json.dumps(converted, ensure_ascii=False)
        return converted
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _fetch_pg_columns(conn: Any) -> dict[str, set[str]]:
    columns_by_table: dict[str, set[str]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_schema, table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = ANY(%s)
            """,
            (list(_ALLOWED_SCHEMAS),),
        )
        for row in cur.fetchall():
            if isinstance(row, dict):
                schema_name = str(row["table_schema"])
                table_name = str(row["table_name"])
                col_name = str(row["column_name"])
            else:
                schema_name, table_name, col_name = str(row[0]), str(row[1]), str(row[2])
            full_name = f"{schema_name}.{table_name}"
            columns_by_table.setdefault(full_name, set()).add(col_name)
    return columns_by_table


def _select_table_rows(
    conn: Any,
    full_table: str,
    columns: list[str],
) -> list[dict[str, Any]]:
    validate_safe_table_name(full_table, "source_table")
    for col in columns:
        validate_safe_identifier(col, "column")

    schema_name, table_name = full_table.split(".", 1)
    query = sql.SQL("SELECT {cols} FROM {schema}.{table}").format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        schema=sql.Identifier(schema_name),
        table=sql.Identifier(table_name),
    )
    with conn.cursor() as cur:
        cur.execute(query)
        raw_rows = cur.fetchall()

    out: list[dict[str, Any]] = []
    for row in raw_rows:
        if isinstance(row, dict):
            out.append({c: row.get(c) for c in columns})
        else:
            out.append({columns[idx]: row[idx] for idx in range(min(len(columns), len(row)))})
    return out


def _iter_batches(rows: list[dict[str, Any]], batch_size: int) -> list[list[dict[str, Any]]]:
    return [rows[idx : idx + batch_size] for idx in range(0, len(rows), batch_size)]


def _extract_merged_count(result: Any, fallback: int) -> int:
    if result is None:
        return fallback
    single_fn = getattr(result, "single", None)
    if callable(single_fn):
        record = single_fn()
        if record is None:
            return 0
        if isinstance(record, dict):
            val = record.get("merged_count")
        else:
            try:
                val = record["merged_count"]
            except (KeyError, IndexError, TypeError):
                val = None
        return int(val) if val is not None else 0
    if isinstance(result, (list, tuple)):
        if not result:
            return fallback
        first = result[0]
        if isinstance(first, dict) and "merged_count" in first:
            return int(first["merged_count"])
    return fallback


def run_declarative_incremental_sync(
    settings: Settings,
    ontology: OntologyRegistry,
    neo4j_driver: Any | None = None,
    object_names: list[str] | None = None,
    relation_names: list[str] | None = None,
    pg_conn: Any | None = None,
    batch_size: int = 2000,
) -> dict[str, Any]:
    """Incrementally MERGE certified Ontology objects and mapped relations into Neo4j."""
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError(f"batch_size must be an integer >= 1, got {batch_size!r}")

    if object_names is not None:
        unknown_objs = [name for name in object_names if name not in ontology.objects]
        if unknown_objs:
            raise ValueError(f"Unknown object name(s): {unknown_objs}")
        target_objects = [ontology.objects[name] for name in object_names]
    else:
        target_objects = list(ontology.objects.values())

    if relation_names is not None:
        unknown_rels = [name for name in relation_names if name not in ontology.relations]
        if unknown_rels:
            raise ValueError(f"Unknown relation name(s): {unknown_rels}")
        target_relations = [ontology.relations[name] for name in relation_names]
    else:
        target_relations = list(ontology.relations.values())

    own_pg = pg_conn is None
    active_pg = pg_conn
    if own_pg:
        active_pg = psycopg.connect(settings.postgres_dsn)
        active_pg.read_only = True

    own_neo4j = neo4j_driver is None
    active_driver = neo4j_driver
    if own_neo4j:
        active_driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )

    synced_objects: dict[str, int] = {}
    synced_relations: dict[str, int] = {}
    skipped_relations_without_mapping: list[str] = []

    try:
        pg_columns_by_table = _fetch_pg_columns(active_pg)

        with active_driver.session() as session:
            # 1. Lossless node MERGE + idempotent uniqueness constraint
            for obj in target_objects:
                validate_safe_identifier(obj.neo4j_label, "ObjectDef.neo4j_label")
                validate_safe_identifier(obj.primary_key, "ObjectDef.primary_key")
                validate_safe_table_name(obj.gold_table, "ObjectDef.gold_table")

                if obj.gold_table not in pg_columns_by_table:
                    raise ValueError(
                        f"Object '{obj.name}' gold_table '{obj.gold_table}' not found in PG."
                    )
                table_cols = pg_columns_by_table[obj.gold_table]
                if obj.primary_key not in table_cols:
                    raise ValueError(
                        f"Object '{obj.name}' primary_key '{obj.primary_key}' "
                        f"not found in '{obj.gold_table}'."
                    )

                select_cols: list[str] = [obj.primary_key]
                for prop in obj.properties:
                    validate_safe_identifier(prop.name, "PropertyDef.name")
                    if prop.name in table_cols and prop.name not in select_cols:
                        select_cols.append(prop.name)

                raw_rows = _select_table_rows(active_pg, obj.gold_table, select_cols)
                valid_rows: list[dict[str, Any]] = []
                for row in raw_rows:
                    pk_val = row.get(obj.primary_key)
                    if pk_val is None:
                        continue
                    valid_rows.append(
                        {col: _neo4j_value(row.get(col)) for col in select_cols}
                    )

                session.run(
                    f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{obj.neo4j_label}) "
                    f"REQUIRE n.{obj.primary_key} IS UNIQUE"
                )
                if valid_rows:
                    protect_alarm = (
                        obj.neo4j_label == "Machine" or obj.name == "Machine"
                    ) and "status" in select_cols
                    if protect_alarm:
                        merge_node_cypher = (
                            f"UNWIND $rows AS row\n"
                            f"MERGE (n:{obj.neo4j_label} "
                            f"{{{obj.primary_key}: row.{obj.primary_key}}})\n"
                            f"WITH n, row, n.status AS prev_status\n"
                            f"SET n += row\n"
                            f"SET n.status = CASE WHEN prev_status = 'ALARM' "
                            f"THEN prev_status ELSE row.status END"
                        )
                    else:
                        merge_node_cypher = (
                            f"UNWIND $rows AS row\n"
                            f"MERGE (n:{obj.neo4j_label} "
                            f"{{{obj.primary_key}: row.{obj.primary_key}}})\n"
                            f"SET n += row"
                        )
                    for batch in _iter_batches(valid_rows, batch_size):
                        session.run(merge_node_cypher, rows=batch)
                synced_objects[obj.name] = len(valid_rows)

            # 2. Lossless relationship MERGE (mapped relations only)
            for rel in target_relations:
                if rel.mapping is None:
                    skipped_relations_without_mapping.append(rel.name)
                    continue

                validate_safe_identifier(rel.name, "RelationDef.name")
                mapping = rel.mapping
                validate_safe_table_name(mapping.source_table, "RelationMappingDef.source_table")
                validate_safe_identifier(mapping.from_column, "RelationMappingDef.from_column")
                validate_safe_identifier(mapping.to_column, "RelationMappingDef.to_column")

                from_obj = ontology.objects[rel.from_object]
                to_obj = ontology.objects[rel.to_object]
                validate_safe_identifier(from_obj.neo4j_label, "from_object.neo4j_label")
                validate_safe_identifier(from_obj.primary_key, "from_object.primary_key")
                validate_safe_identifier(to_obj.neo4j_label, "to_object.neo4j_label")
                validate_safe_identifier(to_obj.primary_key, "to_object.primary_key")

                if mapping.source_table not in pg_columns_by_table:
                    raise ValueError(
                        f"Relation '{rel.name}' source_table '{mapping.source_table}' "
                        "not found in PG."
                    )
                table_cols = pg_columns_by_table[mapping.source_table]
                required_cols = [mapping.from_column, mapping.to_column]
                for rel_prop, col_name in mapping.property_columns.items():
                    validate_safe_identifier(rel_prop, "RelationMappingDef.property_columns key")
                    validate_safe_identifier(col_name, "RelationMappingDef.property_columns value")
                    required_cols.append(col_name)

                missing_cols = [c for c in required_cols if c not in table_cols]
                if missing_cols:
                    raise ValueError(
                        f"Relation '{rel.name}' missing column(s) {missing_cols} "
                        f"in '{mapping.source_table}'."
                    )

                select_cols = list(dict.fromkeys(required_cols))
                raw_rows = _select_table_rows(active_pg, mapping.source_table, select_cols)
                edge_rows: list[dict[str, Any]] = []
                for row in raw_rows:
                    from_val = row.get(mapping.from_column)
                    to_val = row.get(mapping.to_column)
                    if from_val is None or to_val is None:
                        continue
                    props_dict = {
                        rel_prop: _neo4j_value(row.get(col_name))
                        for rel_prop, col_name in mapping.property_columns.items()
                        if row.get(col_name) is not None
                    }
                    edge_rows.append(
                        {
                            "_from_id": _neo4j_value(from_val),
                            "_to_id": _neo4j_value(to_val),
                            "_props": props_dict,
                        }
                    )

                merged_total = 0
                if edge_rows:
                    merge_rel_cypher = (
                        f"UNWIND $rows AS row\n"
                        f"MATCH (a:{from_obj.neo4j_label} "
                        f"{{{from_obj.primary_key}: row._from_id}})\n"
                        f"MATCH (b:{to_obj.neo4j_label} "
                        f"{{{to_obj.primary_key}: row._to_id}})\n"
                        f"MERGE (a)-[r:{rel.name}]->(b)\n"
                        f"SET r += row._props\n"
                        f"RETURN count(r) AS merged_count"
                    )
                    for batch in _iter_batches(edge_rows, batch_size):
                        run_res = session.run(merge_rel_cypher, rows=batch)
                        merged_total += _extract_merged_count(run_res, fallback=len(batch))
                synced_relations[rel.name] = merged_total
    finally:
        if own_pg:
            active_pg.close()
        if own_neo4j:
            active_driver.close()

    return {
        "synced_objects": synced_objects,
        "synced_relations": synced_relations,
        "skipped_relations_without_mapping": skipped_relations_without_mapping,
    }
