"""Ontology Studio backend service layer.

Provides read-only PostgreSQL warehouse schema profiling (whitelisted to gold/silver,
sample_limit capped at 5), current ontology export, LLM-assisted DRAFT generation,
three-layer validation with Unified Diff preview, and atomic backup-then-write
certification for ontology/*.yaml.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import sqlglot
import yaml
from openai import OpenAI
from psycopg import sql
from pydantic import ValidationError
from sqlglot import TokenType, exp

from dataagent_ontology.config import ONTOLOGY_DIR, Settings
from dataagent_ontology.ontology_loader import (
    SAFE_IDENT_RE,
    ActionsFile,
    FunctionsFile,
    MetricDef,
    MetricsFile,
    ObjectDef,
    ObjectsFile,
    OntologyRegistry,
    RelationDef,
    RelationMappingDef,
    RelationsFile,
    load_ontology,
)

ALLOWED_WAREHOUSE_SCHEMAS = frozenset({"gold", "silver"})
MAX_SAMPLE_LIMIT = 5
_CERTIFY_WRITE_LOCK = threading.Lock()
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")

_DRAFT_TRANSIENT_KEYS = frozenset(
    {"status", "confidence", "rationale", "valid", "warnings", "is_draft", "x", "y"}
)

_FORBIDDEN_SQL_NODES: tuple[type[exp.Expression], ...] = tuple(
    cls
    for cls in (
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Create", None),
        getattr(exp, "TruncateTable", None),
        getattr(exp, "Grant", None),
        getattr(exp, "Revoke", None),
        getattr(exp, "Copy", None),
        getattr(exp, "Command", None),
        getattr(exp, "Into", None),
        getattr(exp, "Execute", None),
        getattr(exp, "Commit", None),
        getattr(exp, "Rollback", None),
        getattr(exp, "Set", None),
    )
    if cls is not None
)

_FORBIDDEN_PG_FUNCS = frozenset(
    {
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_execute_server_program",
        "lo_import",
        "lo_export",
        "lo_unlink",
        "dblink",
        "dblink_exec",
        "dblink_connect",
    }
)

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _serialize_value(value: Any) -> Any:
    """Convert PostgreSQL Python values into JSON-safe primitives."""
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
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    return str(value)


def _row_get(row: Any, index: int, key: str) -> Any:
    if isinstance(row, dict):
        return row[key]
    return row[index]


def _normalize_schemas(schemas: tuple[str, ...] | list[str]) -> list[str]:
    normalized: list[str] = []
    for raw in schemas:
        name = str(raw).strip().lower()
        if not name:
            continue
        if name not in ALLOWED_WAREHOUSE_SCHEMAS:
            raise ValueError(
                f"Schema '{raw}' is not permitted. Only {sorted(ALLOWED_WAREHOUSE_SCHEMAS)} "
                "schemas may be inspected."
            )
        if name not in normalized:
            normalized.append(name)
    if not normalized:
        raise ValueError(
            f"At least one allowed schema must be specified: {sorted(ALLOWED_WAREHOUSE_SCHEMAS)}"
        )
    return normalized


def _clamp_sample_limit(sample_limit: int) -> int:
    try:
        limit_val = int(sample_limit)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid sample_limit '{sample_limit}': expected integer.") from exc
    return max(1, min(limit_val, MAX_SAMPLE_LIMIT))


def inspect_warehouse_schema(
    pg_dsn: str,
    schemas: tuple[str, ...] | list[str] = ("gold", "silver"),
    sample_limit: int = 5,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Read whitelisted PostgreSQL schema metadata (tables, columns, comments, PK/FK, samples)."""
    schema_list = _normalize_schemas(schemas)
    effective_limit = _clamp_sample_limit(sample_limit)

    own_conn = conn is None
    active_conn = conn
    if own_conn:
        active_conn = psycopg.connect(pg_dsn)
        active_conn.read_only = True

    try:
        with active_conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    t.table_schema,
                    t.table_name,
                    COALESCE(obj_description(c.oid, 'pg_class'), '') AS table_comment
                FROM information_schema.tables t
                LEFT JOIN pg_namespace n ON n.nspname = t.table_schema
                LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
                WHERE t.table_schema = ANY(%s)
                  AND t.table_type IN ('BASE TABLE', 'VIEW')
                ORDER BY t.table_schema, t.table_name
                """,
                (schema_list,),
            )
            table_rows = cur.fetchall()

            cur.execute(
                """
                SELECT
                    col.table_schema,
                    col.table_name,
                    col.column_name,
                    col.data_type,
                    col.is_nullable,
                    COALESCE(col_description(c.oid, col.ordinal_position), '') AS column_comment
                FROM information_schema.columns col
                LEFT JOIN pg_namespace n ON n.nspname = col.table_schema
                LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = col.table_name
                WHERE col.table_schema = ANY(%s)
                ORDER BY col.table_schema, col.table_name, col.ordinal_position
                """,
                (schema_list,),
            )
            col_rows = cur.fetchall()

            cur.execute(
                """
                SELECT
                    tc.table_schema,
                    tc.table_name,
                    kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.constraint_type = 'PRIMARY KEY'
                  AND tc.table_schema = ANY(%s)
                ORDER BY tc.table_schema, tc.table_name, kcu.ordinal_position
                """,
                (schema_list,),
            )
            pk_rows = cur.fetchall()

            cur.execute(
                """
                SELECT
                    tc.table_schema,
                    tc.table_name,
                    kcu.column_name,
                    ccu.table_schema AS ref_schema,
                    ccu.table_name AS ref_table,
                    ccu.column_name AS ref_column
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                JOIN information_schema.constraint_column_usage ccu
                  ON ccu.constraint_name = tc.constraint_name
                 AND ccu.constraint_schema = tc.constraint_schema
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND tc.table_schema = ANY(%s)
                ORDER BY tc.table_schema, tc.table_name, kcu.ordinal_position
                """,
                (schema_list,),
            )
            fk_rows = cur.fetchall()

            pks_by_table: dict[str, list[str]] = {}
            for row in pk_rows:
                full = f"{_row_get(row, 0, 'table_schema')}.{_row_get(row, 1, 'table_name')}"
                col_name = str(_row_get(row, 2, "column_name"))
                pks_by_table.setdefault(full, [])
                if col_name not in pks_by_table[full]:
                    pks_by_table[full].append(col_name)

            fks_by_table: dict[str, list[dict[str, str]]] = {}
            for row in fk_rows:
                full = f"{_row_get(row, 0, 'table_schema')}.{_row_get(row, 1, 'table_name')}"
                fk_entry = {
                    "column": str(_row_get(row, 2, "column_name")),
                    "ref_table": (
                        f"{_row_get(row, 3, 'ref_schema')}.{_row_get(row, 4, 'ref_table')}"
                    ),
                    "ref_column": str(_row_get(row, 5, "ref_column")),
                }
                fks_by_table.setdefault(full, []).append(fk_entry)

            cols_by_table: dict[str, list[dict[str, Any]]] = {}
            for row in col_rows:
                full = f"{_row_get(row, 0, 'table_schema')}.{_row_get(row, 1, 'table_name')}"
                col_name = str(_row_get(row, 2, "column_name"))
                data_type = str(_row_get(row, 3, "data_type"))
                raw_nullable = _row_get(row, 4, "is_nullable")
                nullable = (
                    raw_nullable
                    if isinstance(raw_nullable, bool)
                    else str(raw_nullable).upper() == "YES"
                )
                col_comment = str(_row_get(row, 5, "column_comment") or "")
                pk_set = set(pks_by_table.get(full, []))
                fk_set = {fk["column"] for fk in fks_by_table.get(full, [])}
                cols_by_table.setdefault(full, []).append(
                    {
                        "name": col_name,
                        "data_type": data_type,
                        "nullable": nullable,
                        "comment": col_comment,
                        "is_pk": col_name in pk_set,
                        "is_fk": col_name in fk_set,
                    }
                )

            tables_out: list[dict[str, Any]] = []
            for row in table_rows:
                schema_name = str(_row_get(row, 0, "table_schema"))
                table_name = str(_row_get(row, 1, "table_name"))
                table_comment = str(_row_get(row, 2, "table_comment") or "")
                if schema_name not in ALLOWED_WAREHOUSE_SCHEMAS or not SAFE_IDENT_RE.match(
                    table_name
                ):
                    continue
                full_name = f"{schema_name}.{table_name}"
                sample_query = sql.SQL("SELECT * FROM {}.{} LIMIT %s").format(
                    sql.Identifier(schema_name),
                    sql.Identifier(table_name),
                )
                cur.execute(sample_query, (effective_limit,))
                fetched = cur.fetchall()[:effective_limit]
                sample_rows: list[dict[str, Any]] = []
                if fetched:
                    col_names = [
                        desc[0] if not hasattr(desc, "name") else desc.name
                        for desc in (cur.description or [])
                    ]
                    for srow in fetched:
                        if isinstance(srow, dict):
                            sample_rows.append(
                                {str(k): _serialize_value(v) for k, v in srow.items()}
                            )
                        else:
                            sample_rows.append(
                                {
                                    col_names[idx]: _serialize_value(val)
                                    for idx, val in enumerate(srow)
                                    if idx < len(col_names)
                                }
                            )

                tables_out.append(
                    {
                        "full_name": full_name,
                        "schema": schema_name,
                        "table": table_name,
                        "comment": table_comment,
                        "primary_keys": pks_by_table.get(full_name, []),
                        "foreign_keys": fks_by_table.get(full_name, []),
                        "columns": cols_by_table.get(full_name, []),
                        "sample_rows": sample_rows,
                    }
                )
    finally:
        if own_conn:
            active_conn.close()

    return {
        "schemas": schema_list,
        "sample_limit": effective_limit,
        "tables": tables_out,
    }


def _load_yaml_text_and_dict(path: Path) -> tuple[str, dict[str, Any]]:
    raw_text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_text) or {}
    return raw_text, data


def export_studio_ontology(ontology_dir: Path = ONTOLOGY_DIR) -> dict[str, Any]:
    """Export current ontology YAML files with top-level metadata and raw text for Studio UI."""
    raw_objects, obj_data = _load_yaml_text_and_dict(ontology_dir / "objects.yaml")
    raw_relations, rel_data = _load_yaml_text_and_dict(ontology_dir / "relations.yaml")
    raw_metrics, met_data = _load_yaml_text_and_dict(ontology_dir / "metrics.yaml")

    objects_file = ObjectsFile.model_validate(obj_data)
    relations_file = RelationsFile.model_validate(rel_data)
    metrics_file = MetricsFile.model_validate(met_data)

    actions_list: list[dict[str, Any]] = []
    actions_path = ontology_dir / "actions.yaml"
    if actions_path.exists():
        _, act_data = _load_yaml_text_and_dict(actions_path)
        actions_file = ActionsFile.model_validate(act_data)
        actions_list = [a.model_dump(exclude_none=True) for a in actions_file.actions]

    functions_list: list[dict[str, Any]] = []
    functions_path = ontology_dir / "functions.yaml"
    if functions_path.exists():
        _, fn_data = _load_yaml_text_and_dict(functions_path)
        functions_file = FunctionsFile.model_validate(fn_data)
        functions_list = [f.model_dump(exclude_none=True) for f in functions_file.functions]

    return {
        "objects_meta": {
            "version": objects_file.version,
            "domain": objects_file.domain,
            "description": objects_file.description,
        },
        "relations_meta": {
            "version": relations_file.version,
            "domain": rel_data.get("domain", objects_file.domain),
            "description": relations_file.description,
            "max_traversal_hops": relations_file.max_traversal_hops,
        },
        "metrics_meta": {
            "version": metrics_file.version,
            "domain": met_data.get("domain", objects_file.domain),
            "description": metrics_file.description,
        },
        "objects": [o.model_dump(exclude_none=True) for o in objects_file.objects],
        "relations": [r.model_dump(exclude_none=True) for r in relations_file.relations],
        "metrics": [m.model_dump(exclude_none=True) for m in metrics_file.metrics],
        "actions": actions_list,
        "functions": functions_list,
        "raw_yaml": {
            "objects": raw_objects,
            "relations": raw_relations,
            "metrics": raw_metrics,
        },
    }


def _strip_transient_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in _DRAFT_TRANSIENT_KEYS}


def _check_ast_safety(tree: exp.Expression, label: str) -> list[str]:
    errors: list[str] = []
    for forbidden in _FORBIDDEN_SQL_NODES:
        if tree.find(forbidden) is not None:
            errors.append(f"{label}: forbidden SQL operation '{forbidden.__name__}' detected.")
    for fn in tree.find_all(exp.Anonymous):
        if fn.name.lower() in _FORBIDDEN_PG_FUNCS:
            errors.append(f"{label}: forbidden PostgreSQL function '{fn.name}' detected.")
    for fn in tree.find_all(exp.Func):
        if fn.sql_name().lower() in _FORBIDDEN_PG_FUNCS:
            errors.append(f"{label}: forbidden PostgreSQL function '{fn.sql_name()}' detected.")
    return errors


def _has_semicolon_token(sql_fragment: str) -> bool:
    try:
        tokens = sqlglot.tokenize(sql_fragment, read="postgres")
    except Exception:  # noqa: BLE001
        return ";" in sql_fragment
    return any(tok.token_type == TokenType.SEMICOLON for tok in tokens)


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text)


def _validate_metric_sql_expression(metric_name: str, expr_sql: str) -> list[str]:
    label = f"Metric '{metric_name}' sql_expression"
    if not isinstance(expr_sql, str) or not expr_sql.strip():
        return [f"{label}: must be a non-empty SQL expression."]
    if _has_semicolon_token(expr_sql):
        return [f"{label}: multiple statements / semicolons are forbidden."]

    errors: list[str] = []
    try:
        parsed_expr = sqlglot.parse_one(expr_sql, read="postgres")
    except Exception as exc:  # noqa: BLE001
        return [f"{label}: failed to parse PostgreSQL expression: {_strip_ansi(str(exc))}"]

    if isinstance(parsed_expr, _FORBIDDEN_SQL_NODES):
        errors.append(f"{label}: forbidden SQL statement '{type(parsed_expr).__name__}'.")
    errors.extend(_check_ast_safety(parsed_expr, label))

    try:
        wrapped = sqlglot.parse(f"SELECT {expr_sql} FROM _studio_check", read="postgres")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{label}: invalid SELECT projection syntax: {_strip_ansi(str(exc))}")
        return errors

    if len(wrapped) != 1 or wrapped[0] is None or not isinstance(wrapped[0], exp.Select):
        errors.append(f"{label}: must form a single SELECT expression.")
        return errors

    select_tree = wrapped[0]
    if len(select_tree.expressions) != 1:
        errors.append(f"{label}: must evaluate to exactly one column expression.")
    errors.extend(_check_ast_safety(select_tree, label))
    return list(dict.fromkeys(errors))


def _validate_metric_filter(metric_name: str, flt_sql: str) -> list[str]:
    label = f"Metric '{metric_name}' mandatory_filter '{flt_sql}'"
    if not isinstance(flt_sql, str) or not flt_sql.strip():
        return [f"{label}: filter must be a non-empty SQL predicate."]
    if _has_semicolon_token(flt_sql):
        return [f"{label}: multiple statements / semicolons are forbidden."]

    errors: list[str] = []
    try:
        parsed_flt = sqlglot.parse_one(flt_sql, read="postgres")
    except Exception as exc:  # noqa: BLE001
        return [f"{label}: failed to parse PostgreSQL predicate: {_strip_ansi(str(exc))}"]

    if isinstance(parsed_flt, _FORBIDDEN_SQL_NODES):
        errors.append(f"{label}: forbidden SQL statement '{type(parsed_flt).__name__}'.")
    errors.extend(_check_ast_safety(parsed_flt, label))

    try:
        wrapped = sqlglot.parse(f"SELECT 1 FROM _studio_check WHERE ({flt_sql})", read="postgres")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{label}: invalid WHERE predicate syntax: {_strip_ansi(str(exc))}")
        return errors

    if len(wrapped) != 1 or wrapped[0] is None or not isinstance(wrapped[0], exp.Select):
        errors.append(f"{label}: must form a single WHERE predicate.")
        return errors

    errors.extend(_check_ast_safety(wrapped[0], label))
    return list(dict.fromkeys(errors))


def _fetch_db_schema_map(pg_dsn: str) -> dict[str, set[str]]:
    schema_map: dict[str, set[str]] = {}
    with psycopg.connect(pg_dsn) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_schema, table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = ANY(%s)
                """,
                (sorted(ALLOWED_WAREHOUSE_SCHEMAS),),
            )
            for schema_name, table_name, col_name in cur.fetchall():
                full = f"{schema_name}.{table_name}"
                schema_map.setdefault(full, set()).add(str(col_name))
    return schema_map


def _pg_type_to_property_type(pg_type: str | None) -> str:
    """Map PostgreSQL data_type strings to PropertyDef.type strings."""
    raw = str(pg_type or "").strip().lower()
    if not raw:
        return "string"
    if "bool" in raw:
        return "boolean"
    if "timestamp" in raw:
        return "datetime"
    if raw == "date":
        return "date"
    if "int" in raw or "serial" in raw:
        return "integer"
    if any(tok in raw for tok in ("numeric", "decimal", "real", "double", "float")):
        return "float"
    return "string"


def _build_table_col_meta(
    table_schemas: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    col_meta: dict[str, dict[str, dict[str, Any]]] = {}
    for tbl in table_schemas:
        full_name = tbl.get("full_name")
        if not full_name:
            continue
        cols: dict[str, dict[str, Any]] = {}
        for col in tbl.get("columns", []):
            col_name = str(col.get("name") or "").strip()
            if not col_name:
                continue
            comment = str(col.get("comment") or "").strip()
            cols[col_name] = {
                "name": col_name,
                "type": _pg_type_to_property_type(col.get("data_type")),
                "description": comment or col_name,
            }
        col_meta[str(full_name)] = cols
    return col_meta


def _normalize_properties_list(
    raw_props: Any,
    table_name: str | None,
    table_col_meta: dict[str, dict[str, dict[str, Any]]],
    primary_key: str | None = None,
) -> tuple[list[Any], list[str]]:
    """Normalize string-list or partial-dict properties into PropertyDef-compatible dicts."""
    if not isinstance(raw_props, list):
        return [], []

    cols_for_table = table_col_meta.get(table_name or "", {})
    normalized: list[Any] = []
    seen_names: set[str] = set()
    converted_strings: list[str] = []
    completed_fields: list[str] = []
    notes: list[str] = []

    for entry in raw_props:
        if isinstance(entry, str):
            col_name = entry.strip()
            if not col_name or col_name in seen_names:
                continue
            meta = cols_for_table.get(col_name)
            normalized.append(
                {
                    "name": col_name,
                    "type": meta["type"] if meta else "string",
                    "description": meta["description"] if meta else col_name,
                }
            )
            seen_names.add(col_name)
            converted_strings.append(col_name)
        elif isinstance(entry, dict):
            prop = dict(entry)
            col_name = str(prop.get("name") or "").strip()
            if col_name:
                if col_name in seen_names:
                    continue
                seen_names.add(col_name)
                meta = cols_for_table.get(col_name)
                prop["name"] = col_name
                if not isinstance(prop.get("type"), str) or not str(prop.get("type")).strip():
                    prop["type"] = meta["type"] if meta else "string"
                    completed_fields.append(f"{col_name}.type")
                if (
                    not isinstance(prop.get("description"), str)
                    or not str(prop.get("description")).strip()
                ):
                    prop["description"] = meta["description"] if meta else col_name
                    completed_fields.append(f"{col_name}.description")
                if prop.get("enum") is not None and not isinstance(prop.get("enum"), list):
                    prop.pop("enum", None)
            normalized.append(prop)
        else:
            normalized.append(entry)

    if primary_key and primary_key not in seen_names and primary_key in cols_for_table:
        meta = cols_for_table[primary_key]
        normalized.insert(
            0,
            {
                "name": primary_key,
                "type": meta["type"],
                "description": meta["description"],
            },
        )
        notes.append(f"已自动补充缺失的主键属性 '{primary_key}' 到 properties。")

    if converted_strings:
        notes.append(
            f"已自动将字符串列表 properties ({', '.join(converted_strings)}) "
            "规范化为 PropertyDef 对象列表。"
        )
    if completed_fields:
        notes.append(
            f"已基于数仓元数据自动补全属性字段：{', '.join(completed_fields)}。"
        )
    return normalized, notes


def _format_first_validation_error(exc: ValidationError) -> str:
    first = exc.errors()[0]
    loc = ".".join(str(part) for part in first.get("loc", ()))
    msg = _strip_ansi(str(first.get("msg", "validation error")))
    return f"Schema validation error ({loc}): {msg}" if loc else f"Schema validation error: {msg}"


def _build_draft_prompt(
    table_schemas: list[dict[str, Any]],
    existing_ontology: OntologyRegistry,
    user_hint: str,
) -> tuple[str, str]:
    existing_summary = {
        "objects": [
            {
                "name": o.name,
                "gold_table": o.gold_table,
                "primary_key": o.primary_key,
                "neo4j_label": o.neo4j_label,
            }
            for o in existing_ontology.objects.values()
        ],
        "relations": [
            {
                "name": r.name,
                "from_object": r.from_object,
                "to_object": r.to_object,
            }
            for r in existing_ontology.relations.values()
        ],
        "metrics": [
            {
                "name": m.name,
                "source_table": m.source_table,
            }
            for m in existing_ontology.metrics.values()
        ],
    }

    compact_tables = [
        {
            "full_name": t.get("full_name"),
            "comment": t.get("comment", ""),
            "primary_keys": t.get("primary_keys", []),
            "foreign_keys": t.get("foreign_keys", []),
            "columns": t.get("columns", []),
            "sample_rows": (t.get("sample_rows") or [])[:3],
        }
        for t in table_schemas
    ]

    schema_example = {
        "objects": [
            {
                "name": "EquipmentSpec",
                "display_name": "设备工艺规格",
                "primary_key": "spec_id",
                "gold_table": "gold.dim_equipment_spec",
                "neo4j_label": "EquipmentSpec",
                "description": "设备工艺参数红线与标准规格定义",
                "properties": [
                    {"name": "spec_id", "type": "string", "description": "规格唯一编码"},
                    {"name": "machine_id", "type": "string", "description": "关联设备编码"},
                    {"name": "upper_limit", "type": "float", "description": "参数上限红线"},
                ],
                "confidence": 0.92,
                "rationale": "dim_equipment_spec has PK spec_id and FK machine_id.",
            }
        ],
        "relations": [
            {
                "name": "HAS_SPEC",
                "from_object": "Machine",
                "to_object": "EquipmentSpec",
                "description": "设备关联的工艺参数规格",
                "properties": [],
                "mapping": {
                    "source_table": "gold.dim_equipment_spec",
                    "from_column": "machine_id",
                    "to_column": "spec_id",
                    "property_columns": {},
                },
                "confidence": 0.9,
                "rationale": "machine_id links Machine to EquipmentSpec.spec_id.",
            }
        ],
        "metrics": [
            {
                "name": "active_spec_count",
                "display_name": "生效规格数",
                "unit": "count",
                "description": "统计有效设备工艺规格条数",
                "source_table": "gold.dim_equipment_spec",
                "sql_expression": "COUNT(DISTINCT spec_id)",
                "mandatory_filters": ["spec_id IS NOT NULL"],
                "allowed_dimensions": ["machine_id"],
                "pitfall_note": "仅统计存在有效 spec_id 的设备规格记录。",
                "confidence": 0.85,
                "rationale": "Counts distinct valid specs per machine.",
            }
        ],
    }

    system_prompt = (
        "You are an Ontology Modeling Architect for an industrial DataAgent-Ontology platform. "
        "Given PostgreSQL gold/silver warehouse table schemas and the existing ontology registry, "
        "propose candidate Ontology Objects, Relations (with physical table mapping), and "
        "Governed Metrics.\n"
        "STRICT OUTPUT SCHEMA & RULES:\n"
        "1. Return ONLY a single valid JSON object with top-level keys: "
        "`objects`, `relations`, `metrics` (use `[]` if none proposed for a section).\n"
        "2. ONLY reference tables and columns that actually exist in `selected_table_schemas`.\n"
        "3. Identifiers (`name`, `primary_key`, `neo4j_label`, property `name`, "
        "`from_column`, `to_column`, `allowed_dimensions`, `property_columns` keys/values) "
        "MUST match `^[a-zA-Z_][a-zA-Z0-9_]*$`. Table names (`gold_table`, `source_table`) "
        "MUST match `^(gold|silver)\\.[a-zA-Z_][a-zA-Z0-9_]*$`.\n"
        "4. `ObjectDef` schema: `{name, display_name, primary_key, gold_table, neo4j_label, "
        "description, properties, confidence, rationale}`.\n"
        "   - `properties` MUST be a non-empty array of PropertyDef objects: "
        '`[{"name": "...", "type": "string|integer|float|boolean|date|datetime", '
        '"description": "...", "enum": ["optional"]}]` (NEVER a list of bare strings).\n'
        "   - `primary_key` MUST appear in `properties` and exist in `gold_table`.\n"
        "5. `RelationDef` schema: `{name, from_object, to_object, description, properties, "
        "mapping, confidence, rationale}`.\n"
        "   - `properties` MUST be a list of PropertyDef objects (or `[]`).\n"
        "   - `mapping` MUST be `null` or a JSON object `{source_table, from_column, to_column, "
        "property_columns}` where `property_columns` is a dict `{rel_prop: table_col}`.\n"
        "   - `mapping.from_column` MUST identify `from_object` primary key values and "
        "`mapping.to_column` MUST identify `to_object` primary key values. "
        "NEVER set `from_column == to_column` unless `from_object == to_object` (self-loop).\n"
        "6. `MetricDef` schema: `{name, display_name, unit, description, source_table, "
        "sql_expression, mandatory_filters, allowed_dimensions, pitfall_note, "
        "confidence, rationale}`.\n"
        "   - `sql_expression` MUST be a single read-only PostgreSQL aggregate expression.\n"
        "   - `mandatory_filters` MUST be a non-empty array containing at least 1 valid SQL "
        "WHERE predicate representing a real business/data-quality condition "
        '(e.g. `"spec_id IS NOT NULL"` or `"status = \'ACTIVE\'"`, avoid trivial `"1 = 1"`).\n'
        "   - `allowed_dimensions` MUST be a non-empty array of existing columns in "
        "`source_table`.\n"
        "   - `pitfall_note` MUST be a non-empty string.\n"
        "7. Do not duplicate existing objects/relations/metrics unless refining them.\n\n"
        "VALID JSON EXAMPLE:\n"
        + json.dumps(schema_example, ensure_ascii=False, indent=2)
    )

    user_payload = {
        "existing_ontology": existing_summary,
        "selected_table_schemas": compact_tables,
        "user_hint": user_hint or "",
    }
    return system_prompt, json.dumps(user_payload, ensure_ascii=False, indent=2)


def _extract_json_payload(raw_content: str) -> dict[str, Any]:
    cleaned = _FENCE_RE.sub("", raw_content.strip()).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("LLM response JSON root must be an object.")
    return data


def _clamp_confidence(raw: Any) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 0.75
    return round(max(0.0, min(val, 1.0)), 3)


def generate_ai_draft(
    settings: Settings,
    table_schemas: list[dict[str, Any]],
    existing_ontology: OntologyRegistry,
    user_hint: str = "",
    client: Any | None = None,
) -> dict[str, Any]:
    """Use LLM to propose DRAFT objects, relations (with mapping), and metrics."""
    empty_draft: dict[str, list[Any]] = {"objects": [], "relations": [], "metrics": []}
    if not table_schemas:
        return {
            "status": "DRAFT",
            "draft": empty_draft,
            "warnings": ["未提供数据表 Schema，无法生成本体草案。"],
            "error": "No table schemas provided.",
        }

    if client is None:
        if not settings.llm_api_key:
            return {
                "status": "DRAFT",
                "draft": empty_draft,
                "warnings": ["未配置 LLM_API_KEY，无法调用 AI 草案生成服务。"],
                "error": "LLM API key is not configured.",
            }
        llm_client = OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url)
    else:
        llm_client = client

    system_prompt, user_prompt = _build_draft_prompt(table_schemas, existing_ontology, user_hint)

    try:
        resp = llm_client.chat.completions.create(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        raw_content = (resp.choices[0].message.content or "") if resp.choices else ""
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "DRAFT",
            "draft": empty_draft,
            "warnings": [f"LLM 接口调用异常: {exc}"],
            "error": str(exc),
        }

    if not raw_content.strip():
        return {
            "status": "DRAFT",
            "draft": empty_draft,
            "warnings": ["LLM 返回内容为空。"],
            "error": "Empty response from LLM.",
        }

    try:
        parsed = _extract_json_payload(raw_content)
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "DRAFT",
            "draft": empty_draft,
            "warnings": [f"LLM 返回了非法 JSON: {exc}"],
            "error": f"Invalid JSON from LLM: {exc}",
        }

    schema_map: dict[str, set[str]] = {
        str(t["full_name"]): {str(c["name"]) for c in t.get("columns", []) if c.get("name")}
        for t in table_schemas
        if t.get("full_name")
    }
    table_col_meta = _build_table_col_meta(table_schemas)
    table_comments: dict[str, str] = {
        str(t["full_name"]): str(t.get("comment") or "").strip()
        for t in table_schemas
        if t.get("full_name")
    }
    top_warnings: list[str] = []

    raw_objects = parsed.get("objects") if isinstance(parsed.get("objects"), list) else []
    raw_relations = parsed.get("relations") if isinstance(parsed.get("relations"), list) else []
    raw_metrics = parsed.get("metrics") if isinstance(parsed.get("metrics"), list) else []

    draft_objects: list[dict[str, Any]] = []
    draft_object_names: set[str] = set()
    for raw_item in raw_objects:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        item["status"] = "DRAFT"
        item["confidence"] = _clamp_confidence(item.get("confidence", 0.75))
        item["rationale"] = str(item.get("rationale") or "")
        item_errors: list[str] = []
        item_notes: list[str] = []

        gold_table = str(item.get("gold_table") or "").strip()
        primary_key = str(item.get("primary_key") or "").strip() or None
        if not item.get("neo4j_label") and item.get("name"):
            item["neo4j_label"] = item["name"]
        if not item.get("display_name") and item.get("name"):
            item["display_name"] = item["name"]
        if not item.get("description"):
            item["description"] = table_comments.get(gold_table) or str(
                item.get("display_name") or item.get("name") or ""
            )

        if "properties" in item:
            norm_props, prop_notes = _normalize_properties_list(
                item.get("properties"),
                table_name=gold_table,
                table_col_meta=table_col_meta,
                primary_key=primary_key,
            )
            item["properties"] = norm_props
            item_notes.extend(prop_notes)

        cleaned = _strip_transient_fields(item)
        try:
            obj = ObjectDef.model_validate(cleaned)
            draft_object_names.add(obj.name)
            if obj.gold_table not in schema_map:
                item_errors.append(f"Table '{obj.gold_table}' is not in selected table schemas.")
            elif obj.primary_key not in schema_map[obj.gold_table]:
                item_errors.append(
                    f"Primary key '{obj.primary_key}' not found in '{obj.gold_table}'."
                )
        except ValidationError as exc:
            item_errors.append(_format_first_validation_error(exc))

        item_warnings = list(dict.fromkeys(item_errors + item_notes))
        item["valid"] = len(item_errors) == 0
        item["warnings"] = item_warnings
        top_warnings.extend(item_warnings)
        draft_objects.append(item)

    known_objects = set(existing_ontology.objects.keys()) | draft_object_names
    draft_relations: list[dict[str, Any]] = []
    for raw_item in raw_relations:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        item["status"] = "DRAFT"
        item["confidence"] = _clamp_confidence(item.get("confidence", 0.75))
        item["rationale"] = str(item.get("rationale") or "")
        item_errors = []
        item_notes = []

        rel_name = str(item.get("name") or "?")
        raw_mapping = item.get("mapping")
        mapping_table: str | None = None
        if raw_mapping is not None:
            if not isinstance(raw_mapping, dict):
                item["mapping"] = None
                item_notes.append(
                    f"关系 '{rel_name}' 的 mapping 格式非法（非字典），已安全降级置为 None，"
                    "请人工补充物理映射。"
                )
            else:
                src_tbl = raw_mapping.get("source_table")
                from_col = raw_mapping.get("from_column")
                to_col = raw_mapping.get("to_column")
                if (
                    not isinstance(src_tbl, str)
                    or not src_tbl.strip()
                    or not isinstance(from_col, str)
                    or not from_col.strip()
                    or not isinstance(to_col, str)
                    or not to_col.strip()
                ):
                    item["mapping"] = None
                    item_notes.append(
                        f"关系 '{rel_name}' 的 mapping 缺少必要字段"
                        "（source_table/from_column/to_column），已安全降级置为 None。"
                    )
                else:
                    norm_prop_cols: dict[str, str] = {}
                    raw_prop_cols = raw_mapping.get("property_columns")
                    if isinstance(raw_prop_cols, dict):
                        norm_prop_cols = {
                            str(k).strip(): str(v).strip()
                            for k, v in raw_prop_cols.items()
                            if str(k).strip() and str(v).strip()
                        }
                    elif isinstance(raw_prop_cols, list):
                        valid_cols = [
                            str(c).strip()
                            for c in raw_prop_cols
                            if isinstance(c, str) and c.strip()
                        ]
                        norm_prop_cols = {c: c for c in valid_cols}
                        if valid_cols:
                            item_notes.append(
                                f"关系 '{rel_name}' 的 mapping.property_columns "
                                "已从列表自动规范化为键值映射。"
                            )
                    elif raw_prop_cols is not None:
                        item_notes.append(
                            f"关系 '{rel_name}' 的 mapping.property_columns 格式非法，已清空。"
                        )

                    norm_mapping = {
                        "source_table": src_tbl.strip(),
                        "from_column": from_col.strip(),
                        "to_column": to_col.strip(),
                        "property_columns": norm_prop_cols,
                    }
                    if (
                        norm_mapping["from_column"] == norm_mapping["to_column"]
                        and item.get("from_object") != item.get("to_object")
                    ):
                        item["mapping"] = None
                        item_notes.append(
                            f"关系 '{rel_name}' 的 mapping.from_column 与 to_column 同列自指"
                            f"（'{norm_mapping['from_column']}'），非自环关系已安全降级置为 "
                            "None，请人工核对物理映射列。"
                        )
                    else:
                        try:
                            RelationMappingDef.model_validate(norm_mapping)
                            item["mapping"] = norm_mapping
                            mapping_table = norm_mapping["source_table"]
                        except ValidationError as map_exc:
                            item["mapping"] = None
                            map_msg = _strip_ansi(str(map_exc.errors()[0].get("msg", "")))
                            item_notes.append(
                                f"关系 '{rel_name}' 的 mapping 校验未通过（{map_msg}），"
                                "已安全降级置为 None。"
                            )

        if item.get("properties") is None:
            item["properties"] = []
        elif isinstance(item.get("properties"), list):
            norm_rel_props, rel_prop_notes = _normalize_properties_list(
                item.get("properties"),
                table_name=mapping_table,
                table_col_meta=table_col_meta,
            )
            item["properties"] = norm_rel_props
            item_notes.extend(rel_prop_notes)

        cleaned = _strip_transient_fields(item)
        try:
            rel = RelationDef.model_validate(cleaned)
            if rel.from_object not in known_objects:
                item_errors.append(f"Unknown from_object '{rel.from_object}'.")
            if rel.to_object not in known_objects:
                item_errors.append(f"Unknown to_object '{rel.to_object}'.")
            if rel.mapping is not None:
                if rel.mapping.source_table not in schema_map:
                    item_errors.append(
                        f"Mapping table '{rel.mapping.source_table}' not in selected schemas."
                    )
                else:
                    cols = schema_map[rel.mapping.source_table]
                    for col_label, col_name in (
                        ("from_column", rel.mapping.from_column),
                        ("to_column", rel.mapping.to_column),
                    ):
                        if col_name not in cols:
                            item_errors.append(
                                f"Mapping {col_label} '{col_name}' not found in "
                                f"'{rel.mapping.source_table}'."
                            )
                    for prop_name, col_name in rel.mapping.property_columns.items():
                        if col_name not in cols:
                            item_errors.append(
                                f"Mapping property column '{col_name}' (for '{prop_name}') "
                                f"not found in '{rel.mapping.source_table}'."
                            )
        except ValidationError as exc:
            item_errors.append(_format_first_validation_error(exc))

        item_warnings = list(dict.fromkeys(item_errors + item_notes))
        item["valid"] = len(item_errors) == 0
        item["warnings"] = item_warnings
        top_warnings.extend(item_warnings)
        draft_relations.append(item)

    draft_metrics: list[dict[str, Any]] = []
    for raw_item in raw_metrics:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        item["status"] = "DRAFT"
        item["confidence"] = _clamp_confidence(item.get("confidence", 0.75))
        item["rationale"] = str(item.get("rationale") or "")
        item_errors = []

        cleaned = _strip_transient_fields(item)
        try:
            metric = MetricDef.model_validate(cleaned)
            item_errors.extend(
                _validate_metric_sql_expression(metric.name, metric.sql_expression)
            )
            for flt in metric.mandatory_filters:
                item_errors.extend(_validate_metric_filter(metric.name, flt))
            if metric.source_table not in schema_map:
                item_errors.append(
                    f"Metric source_table '{metric.source_table}' not in selected schemas."
                )
            else:
                cols = schema_map[metric.source_table]
                for dim in metric.allowed_dimensions:
                    if dim not in cols:
                        item_errors.append(
                            f"Dimension '{dim}' not found in '{metric.source_table}'."
                        )
        except ValidationError as exc:
            item_errors.append(_format_first_validation_error(exc))

        item_warnings = list(dict.fromkeys(item_errors))
        item["valid"] = len(item_errors) == 0
        item["warnings"] = item_warnings
        top_warnings.extend(item_warnings)
        draft_metrics.append(item)

    return {
        "status": "DRAFT",
        "draft": {
            "objects": draft_objects,
            "relations": draft_relations,
            "metrics": draft_metrics,
        },
        "warnings": list(dict.fromkeys(top_warnings)),
    }


def _dump_yaml(payload: dict[str, Any]) -> str:
    return yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=120,
    )


def _make_unified_diff(old_text: str, new_text: str, filename: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/ontology/{filename}",
            tofile=f"b/ontology/{filename}",
        )
    )


def _format_validation_error(prefix: str, exc: ValidationError) -> list[str]:
    messages: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = _strip_ansi(str(err.get("msg", "validation error")))
        messages.append(f"{prefix}[{loc}]: {msg}" if loc else f"{prefix}: {msg}")
    return messages


def _prepare_candidate_validation(
    candidate: dict[str, Any],
    ontology_dir: Path,
    pg_dsn: str | None = None,
    check_db: bool = True,
    db_schema_map: dict[str, set[str]] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    raw_objects, existing_obj_data = _load_yaml_text_and_dict(ontology_dir / "objects.yaml")
    raw_relations, existing_rel_data = _load_yaml_text_and_dict(ontology_dir / "relations.yaml")
    raw_metrics, existing_met_data = _load_yaml_text_and_dict(ontology_dir / "metrics.yaml")
    _, existing_act_data = _load_yaml_text_and_dict(ontology_dir / "actions.yaml")

    cand_objects_raw = [
        _strip_transient_fields(o) if isinstance(o, dict) else o
        for o in (candidate.get("objects") or [])
    ]
    cand_relations_raw = [
        _strip_transient_fields(r) if isinstance(r, dict) else r
        for r in (candidate.get("relations") or [])
    ]
    cand_metrics_raw = [
        _strip_transient_fields(m) if isinstance(m, dict) else m
        for m in (candidate.get("metrics") or [])
    ]

    obj_meta = candidate.get("objects_meta") or {}
    rel_meta = candidate.get("relations_meta") or {}
    met_meta = candidate.get("metrics_meta") or {}

    objects_payload: dict[str, Any] = {
        "version": obj_meta.get("version", existing_obj_data.get("version", "1.1")),
        "domain": obj_meta.get("domain", existing_obj_data.get("domain", "")),
        "description": obj_meta.get("description", existing_obj_data.get("description", "")),
        "objects": cand_objects_raw,
    }
    relations_payload: dict[str, Any] = {
        "version": rel_meta.get("version", existing_rel_data.get("version", "1.0")),
        "description": rel_meta.get("description", existing_rel_data.get("description", "")),
        "max_traversal_hops": rel_meta.get(
            "max_traversal_hops", existing_rel_data.get("max_traversal_hops", 3)
        ),
        "relations": cand_relations_raw,
    }
    metrics_payload: dict[str, Any] = {
        "version": met_meta.get("version", existing_met_data.get("version", "0.1")),
        "description": met_meta.get("description", existing_met_data.get("description", "")),
        "metrics": cand_metrics_raw,
    }

    errors: list[str] = []
    warnings: list[str] = []

    objects_file: ObjectsFile | None = None
    relations_file: RelationsFile | None = None
    metrics_file: MetricsFile | None = None
    actions_file: ActionsFile | None = None

    try:
        objects_file = ObjectsFile.model_validate(objects_payload)
    except ValidationError as exc:
        errors.extend(_format_validation_error("objects.yaml", exc))

    try:
        relations_file = RelationsFile.model_validate(relations_payload)
    except ValidationError as exc:
        errors.extend(_format_validation_error("relations.yaml", exc))

    try:
        metrics_file = MetricsFile.model_validate(metrics_payload)
    except ValidationError as exc:
        errors.extend(_format_validation_error("metrics.yaml", exc))

    try:
        actions_file = ActionsFile.model_validate(existing_act_data)
    except ValidationError as exc:
        errors.extend(_format_validation_error("actions.yaml", exc))

    # Always run sqlglot AST safety checks on every candidate metric even if Pydantic caught errors
    for idx, raw_m in enumerate(cand_metrics_raw):
        if not isinstance(raw_m, dict):
            continue
        m_name = str(raw_m.get("name") or f"#{idx}")
        if "sql_expression" in raw_m:
            errors.extend(_validate_metric_sql_expression(m_name, str(raw_m["sql_expression"])))
        flts = raw_m.get("mandatory_filters")
        if isinstance(flts, list):
            for flt in flts:
                errors.extend(_validate_metric_filter(m_name, str(flt)))

    # Cross-reference validation via OntologyRegistry
    if objects_file and relations_file and metrics_file and actions_file:
        try:
            OntologyRegistry(
                domain=objects_file.domain,
                version=objects_file.version,
                max_traversal_hops=relations_file.max_traversal_hops,
                objects={o.name: o for o in objects_file.objects},
                relations={r.name: r for r in relations_file.relations},
                metrics={m.name: m for m in metrics_file.metrics},
                actions={a.name: a for a in actions_file.actions},
            )
        except ValidationError as exc:
            errors.extend(_format_validation_error("cross-reference", exc))

    # Layer 3: PostgreSQL real table & column verification
    if check_db:
        schema_map: dict[str, set[str]] | None = None
        if db_schema_map is not None:
            schema_map = {k: set(v) for k, v in db_schema_map.items()}
        elif pg_dsn:
            try:
                schema_map = _fetch_db_schema_map(pg_dsn)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"PostgreSQL schema check failed: {exc}")
        else:
            warnings.append("No pg_dsn or db_schema_map provided; skipped live DB schema check.")

        if schema_map is not None:
            if objects_file:
                for obj in objects_file.objects:
                    if obj.gold_table not in schema_map:
                        errors.append(
                            f"Object '{obj.name}' references missing table '{obj.gold_table}'."
                        )
                    else:
                        cols = schema_map[obj.gold_table]
                        if obj.primary_key not in cols:
                            errors.append(
                                f"Object '{obj.name}' primary_key '{obj.primary_key}' "
                                f"does not exist in '{obj.gold_table}'."
                            )
                        for prop in obj.properties:
                            if prop.name not in cols:
                                warnings.append(
                                    f"Object '{obj.name}' property '{prop.name}' not found "
                                    f"in '{obj.gold_table}'."
                                )
            if relations_file:
                for rel in relations_file.relations:
                    if rel.mapping is None:
                        continue
                    src = rel.mapping.source_table
                    if src not in schema_map:
                        errors.append(
                            f"Relation '{rel.name}' mapping.source_table '{src}' does not exist."
                        )
                    else:
                        cols = schema_map[src]
                        if rel.mapping.from_column not in cols:
                            errors.append(
                                f"Relation '{rel.name}' mapping.from_column "
                                f"'{rel.mapping.from_column}' does not exist in '{src}'."
                            )
                        if rel.mapping.to_column not in cols:
                            errors.append(
                                f"Relation '{rel.name}' mapping.to_column "
                                f"'{rel.mapping.to_column}' does not exist in '{src}'."
                            )
                        for prop_key, col_name in rel.mapping.property_columns.items():
                            if col_name not in cols:
                                errors.append(
                                    f"Relation '{rel.name}' mapping.property_columns['{prop_key}'] "
                                    f"column '{col_name}' does not exist in '{src}'."
                                )
            if metrics_file:
                for metric in metrics_file.metrics:
                    if metric.source_table not in schema_map:
                        errors.append(
                            f"Metric '{metric.name}' source_table '{metric.source_table}' "
                            "does not exist."
                        )
                    else:
                        cols = schema_map[metric.source_table]
                        for dim in metric.allowed_dimensions:
                            if dim not in cols:
                                errors.append(
                                    f"Metric '{metric.name}' allowed_dimension '{dim}' "
                                    f"does not exist in '{metric.source_table}'."
                                )

    rendered_objects_payload = (
        {
            "version": objects_file.version,
            "domain": objects_file.domain,
            "description": objects_file.description,
            "objects": [o.model_dump(exclude_none=True) for o in objects_file.objects],
        }
        if objects_file
        else objects_payload
    )
    rendered_relations_payload = (
        {
            "version": relations_file.version,
            "description": relations_file.description,
            "max_traversal_hops": relations_file.max_traversal_hops,
            "relations": [r.model_dump(exclude_none=True) for r in relations_file.relations],
        }
        if relations_file
        else relations_payload
    )
    rendered_metrics_payload = (
        {
            "version": metrics_file.version,
            "description": metrics_file.description,
            "metrics": [m.model_dump(exclude_none=True) for m in metrics_file.metrics],
        }
        if metrics_file
        else metrics_payload
    )

    new_objects_yaml = _dump_yaml(rendered_objects_payload)
    new_relations_yaml = _dump_yaml(rendered_relations_payload)
    new_metrics_yaml = _dump_yaml(rendered_metrics_payload)

    diffs = {
        "objects": _make_unified_diff(raw_objects, new_objects_yaml, "objects.yaml"),
        "relations": _make_unified_diff(raw_relations, new_relations_yaml, "relations.yaml"),
        "metrics": _make_unified_diff(raw_metrics, new_metrics_yaml, "metrics.yaml"),
    }

    dedup_errors = list(dict.fromkeys(errors))
    dedup_warnings = list(dict.fromkeys(warnings))
    result = {
        "valid": len(dedup_errors) == 0,
        "errors": dedup_errors,
        "warnings": dedup_warnings,
        "diffs": diffs,
        "summary": {
            "objects_count": len(objects_file.objects) if objects_file else len(cand_objects_raw),
            "relations_count": (
                len(relations_file.relations) if relations_file else len(cand_relations_raw)
            ),
            "metrics_count": len(metrics_file.metrics) if metrics_file else len(cand_metrics_raw),
        },
    }
    rendered_files = {
        "objects.yaml": new_objects_yaml,
        "relations.yaml": new_relations_yaml,
        "metrics.yaml": new_metrics_yaml,
    }
    return result, rendered_files


def validate_candidate_ontology(
    candidate: dict[str, Any],
    ontology_dir: Path = ONTOLOGY_DIR,
    pg_dsn: str | None = None,
    check_db: bool = True,
    db_schema_map: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Run 3-layer validation (Pydantic, sqlglot AST, live PG schema) and build YAML diffs."""
    result, _ = _prepare_candidate_validation(
        candidate=candidate,
        ontology_dir=ontology_dir,
        pg_dsn=pg_dsn,
        check_db=check_db,
        db_schema_map=db_schema_map,
    )
    return result


def _atomic_write_text(target_path: Path, content: str) -> None:
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _atomic_restore_file(backup_path: Path, target_path: Path) -> None:
    tmp_path: str | None = None
    try:
        data = backup_path.read_bytes()
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target_path.parent,
            prefix=f".{target_path.name}.restore.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            tmp_file.write(data)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def certify_and_write_ontology(
    candidate: dict[str, Any],
    ontology_dir: Path = ONTOLOGY_DIR,
    pg_dsn: str | None = None,
    backup_root: Path | None = None,
    check_db: bool = True,
    db_schema_map: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Validate candidate ontology, back up existing YAML files, and atomically write updates."""
    yaml_files = ("objects.yaml", "relations.yaml", "metrics.yaml")
    with _CERTIFY_WRITE_LOCK:
        validation, rendered_files = _prepare_candidate_validation(
            candidate=candidate,
            ontology_dir=ontology_dir,
            pg_dsn=pg_dsn,
            check_db=check_db,
            db_schema_map=db_schema_map,
        )
        if not validation["valid"]:
            raise ValueError(
                "Candidate ontology failed validation: " + "; ".join(validation["errors"])
            )

        base_backup = backup_root if backup_root is not None else (ontology_dir / ".backups")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = base_backup / stamp
        if backup_dir.exists():
            backup_dir = base_backup / f"{stamp}_{datetime.now().strftime('%f')}"
        backup_dir.mkdir(parents=True, exist_ok=True)

        written_files: list[str] = []
        for fname in yaml_files:
            src_path = ontology_dir / fname
            if src_path.exists():
                shutil.copy2(src_path, backup_dir / fname)

        try:
            for fname in yaml_files:
                target_path = ontology_dir / fname
                _atomic_write_text(target_path, rendered_files[fname])
                written_files.append(str(target_path))

            # Post-write sanity check: newly written YAML must parse cleanly
            load_ontology(ontology_dir)
        except Exception as exc:  # noqa: BLE001
            restore_errors: list[str] = []
            for fname in yaml_files:
                backup_path = backup_dir / fname
                target_path = ontology_dir / fname
                if not backup_path.exists():
                    continue
                try:
                    _atomic_restore_file(backup_path, target_path)
                except Exception as restore_exc:  # noqa: BLE001
                    try:
                        shutil.copy2(backup_path, target_path)
                    except Exception as fallback_exc:  # noqa: BLE001
                        restore_errors.append(f"{fname}: {restore_exc} / {fallback_exc}")
            if restore_errors:
                raise ValueError(
                    f"Ontology write/verification failed ({exc}); rollback from "
                    f"'{backup_dir}' encountered errors: {'; '.join(restore_errors)}"
                ) from exc
            raise ValueError(
                f"Ontology write/verification failed ({exc}); rolled back all YAML files "
                f"from backup '{backup_dir}'."
            ) from exc

        return {
            "certified": True,
            "backup_dir": str(backup_dir),
            "written_files": written_files,
            "diffs": validation["diffs"],
        }
