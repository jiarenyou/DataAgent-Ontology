"""Offline unit tests for Ontology Studio backend, guardrails, lossless Neo4j sync, and API."""

from __future__ import annotations

import copy
import shutil
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dataagent_ontology.config import ONTOLOGY_DIR, Settings
from dataagent_ontology.data_pipeline.declarative_neo4j_sync import (
    run_declarative_incremental_sync,
)
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.ontology_loader import (
    MetricDef,
    ObjectDef,
    PropertyDef,
    RelationDef,
    RelationMappingDef,
    load_ontology,
)
from dataagent_ontology.runtime import AppRuntime
from dataagent_ontology.studio_service import (
    certify_and_write_ontology,
    export_studio_ontology,
    generate_ai_draft,
    inspect_warehouse_schema,
    validate_candidate_ontology,
)


def _copy_ontology_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "ontology"
    shutil.copytree(ONTOLOGY_DIR, dest)
    return dest


def _sample_new_object() -> dict:
    return {
        "name": "TestFixture",
        "display_name": "测试治具",
        "primary_key": "fixture_code",
        "gold_table": "gold.dim_test_fixture",
        "neo4j_label": "TestFixture",
        "description": "FATP 功能测试工位使用的标准治具",
        "properties": [
            {"name": "fixture_code", "type": "string", "description": "治具唯一编码"},
            {"name": "fixture_name", "type": "string", "description": "治具名称"},
            {"name": "machine_id", "type": "string", "description": "绑定设备编码"},
        ],
    }


def _sample_new_relation() -> dict:
    return {
        "name": "INSTALLED_ON",
        "from_object": "TestFixture",
        "to_object": "Machine",
        "description": "治具安装于指定测试设备",
        "properties": [
            {"name": "slot_no", "type": "integer", "description": "安装槽位号"},
        ],
        "mapping": {
            "source_table": "gold.dim_test_fixture",
            "from_column": "fixture_code",
            "to_column": "machine_id",
            "property_columns": {"slot_no": "slot_no"},
        },
    }


def _full_db_schema_map() -> dict[str, set[str]]:
    """In-memory PG schema map covering all baseline objects/metrics plus TestFixture."""
    return {
        "gold.dim_production_line": {"line_id", "line_name", "workshop", "status"},
        "gold.dim_machine": {
            "machine_id",
            "machine_name",
            "machine_type",
            "line_id",
            "vendor",
            "status",
        },
        "gold.dim_alarm_code": {
            "alarm_code",
            "alarm_name",
            "severity",
            "machine_type",
            "description",
        },
        "gold.dim_failure_mode": {
            "failure_mode_id",
            "failure_name",
            "category",
            "typical_root_cause",
            "recommended_check",
        },
        "gold.dim_part_master": {
            "part_id",
            "part_name",
            "part_level",
            "category",
            "legacy_codes",
            "is_critical",
        },
        "gold.dim_material_lot": {
            "lot_id",
            "part_id",
            "supplier_id",
            "supplier_name",
            "received_date",
            "iqc_status",
            "qty_received",
        },
        "gold.dim_work_order": {
            "work_order_id",
            "product_part_id",
            "order_type",
            "planned_qty",
            "completed_qty",
            "status",
            "line_id",
            "due_date",
            "customer_priority",
        },
        "gold.dim_sop_document": {"doc_id", "title", "doc_type", "version", "summary"},
        "gold.ops_maintenance_tickets": {
            "ticket_id",
            "alarm_code",
            "priority",
            "status",
            "approved_by",
        },
        "gold.dim_fixture_slot": {
            "fixture_id",
            "fixture_name",
            "machine_id",
            "slot_no",
            "fixture_type",
            "probe_cycle_count",
            "status",
        },
        "gold.dim_placement_head": {
            "head_id",
            "machine_id",
            "nozzle_model",
            "feeder_slot",
            "head_seq",
            "status",
        },
        "gold.dim_unit_sn": {
            "unit_sn",
            "work_order_id",
            "product_part_id",
            "line_id",
            "panel_id",
            "panel_cavity",
            "pmic_lot_id",
            "current_stage",
            "quality_status",
        },
        "gold.fact_production_daily": {
            "prod_date",
            "line_id",
            "machine_id",
            "product_part_id",
            "work_order_id",
            "shift",
            "input_qty",
            "first_pass_qty",
            "order_type",
            "is_rework",
        },
        "gold.fact_equipment_oee_daily": {
            "prod_date",
            "line_id",
            "machine_id",
            "machine_type",
            "shift",
            "effective_good_minutes",
            "scheduled_production_minutes",
            "exclude_planned_downtime",
        },
        "gold.fact_equipment_downtime_daily": {
            "prod_date",
            "line_id",
            "machine_id",
            "machine_type",
            "alarm_code",
            "operating_hours",
            "unplanned_fault_count",
            "downtime_minutes",
            "downtime_category",
        },
        "gold.dim_test_fixture": {"fixture_code", "fixture_name", "machine_id", "slot_no"},
    }


# ---------------------------------------------------------------------------
# 1. Ontology loader backward compatibility & identifier regex guardrails
# ---------------------------------------------------------------------------
def test_relation_mapping_backward_compatible_and_regex_guardrails() -> None:
    rel_without_mapping = RelationDef(
        name="HAS_MACHINE",
        from_object="ProductionLine",
        to_object="Machine",
        description="Line contains machines",
    )
    assert rel_without_mapping.mapping is None

    rel_with_mapping = RelationDef(
        name="INSTALLED_ON",
        from_object="TestFixture",
        to_object="Machine",
        description="Fixture on machine",
        mapping=RelationMappingDef(
            source_table="gold.dim_test_fixture",
            from_column="fixture_code",
            to_column="machine_id",
            property_columns={"slot_no": "slot_no"},
        ),
    )
    assert rel_with_mapping.mapping is not None
    assert rel_with_mapping.mapping.source_table == "gold.dim_test_fixture"

    # Existing repository ontology still loads cleanly
    reg = load_ontology()
    assert len(reg.objects) == 12
    assert len(reg.relations) == 20

    # Invalid table names blocked (non-whitelisted schema or injection)
    for bad_table in (
        "audit.action_proposals",
        "public.dim_machine",
        "gold.dim_machine; DROP TABLE x",
        "dim_machine",
    ):
        with pytest.raises(ValidationError):
            ObjectDef(
                name="BadObj",
                display_name="Bad",
                primary_key="id",
                gold_table=bad_table,
                neo4j_label="BadObj",
                description="test",
                properties=[PropertyDef(name="id", type="string", description="pk")],
            )
        with pytest.raises(ValidationError):
            RelationMappingDef(
                source_table=bad_table,
                from_column="a",
                to_column="b",
            )
        with pytest.raises(ValidationError):
            MetricDef(
                name="bad_metric",
                display_name="Bad",
                unit="count",
                description="test",
                source_table=bad_table,
                sql_expression="COUNT(*)",
                mandatory_filters=["1 = 1"],
                allowed_dimensions=["line_id"],
                pitfall_note="none",
            )

    # Invalid identifiers blocked (Cypher/SQL injection)
    for bad_ident in ("Machine}) DETACH DELETE n //", "1bad_col", "col-name", "a.b"):
        with pytest.raises(ValidationError):
            ObjectDef(
                name="ValidObj",
                display_name="Valid",
                primary_key="id",
                gold_table="gold.dim_valid",
                neo4j_label=bad_ident,
                description="test",
                properties=[PropertyDef(name="id", type="string", description="pk")],
            )
        with pytest.raises(ValidationError):
            RelationDef(
                name=bad_ident,
                from_object="A",
                to_object="B",
                description="bad rel",
            )
        with pytest.raises(ValidationError):
            RelationMappingDef(
                source_table="gold.dim_valid",
                from_column=bad_ident,
                to_column="b",
            )
        with pytest.raises(ValidationError):
            RelationMappingDef(
                source_table="gold.dim_valid",
                from_column="a",
                to_column="b",
                property_columns={"prop": bad_ident},
            )


# ---------------------------------------------------------------------------
# 2. Warehouse schema inspection: schema whitelist & sample_limit cap
# ---------------------------------------------------------------------------
class _FakeSchemaCursor:
    def __init__(self, sample_rows: list[tuple]) -> None:
        self._sample_rows = sample_rows
        self._result: list[tuple] = []
        self.description: list[tuple[str]] | None = None
        self.executed_limits: list[int] = []

    def __enter__(self) -> _FakeSchemaCursor:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, query: object, params: tuple | None = None) -> None:
        q_str = str(query)
        if "information_schema.tables" in q_str:
            self._result = [("gold", "dim_test_fixture", "测试治具维表")]
            self.description = None
        elif "information_schema.columns" in q_str:
            self._result = [
                ("gold", "dim_test_fixture", "fixture_code", "character varying", "NO", "治具码"),
                ("gold", "dim_test_fixture", "machine_id", "character varying", "YES", "设备ID"),
                ("gold", "dim_test_fixture", "installed_on", "date", "YES", "安装日期"),
                ("gold", "dim_test_fixture", "cost", "numeric", "YES", "成本"),
                ("gold", "dim_test_fixture", "trace_uuid", "uuid", "YES", "UUID"),
                ("gold", "dim_test_fixture", "raw_blob", "bytea", "YES", "原始字节"),
            ]
            self.description = None
        elif "PRIMARY KEY" in q_str:
            self._result = [("gold", "dim_test_fixture", "fixture_code")]
            self.description = None
        elif "FOREIGN KEY" in q_str:
            self._result = [
                ("gold", "dim_test_fixture", "machine_id", "gold", "dim_machine", "machine_id")
            ]
            self.description = None
        else:
            assert params is not None
            self.executed_limits.append(int(params[0]))
            self.description = [
                ("fixture_code",),
                ("machine_id",),
                ("installed_on",),
                ("cost",),
                ("trace_uuid",),
                ("raw_blob",),
            ]
            self._result = self._sample_rows

    def fetchall(self) -> list[tuple]:
        return self._result


class _FakeSchemaConn:
    def __init__(self, cursor: _FakeSchemaCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _FakeSchemaCursor:
        return self._cursor


def test_inspect_warehouse_schema_whitelist_and_sample_limit() -> None:
    for forbidden_schema in (("audit",), ("pg_catalog",), ("gold", "public"), ()):
        with pytest.raises(ValueError):
            inspect_warehouse_schema("postgresql://unused", schemas=forbidden_schema)

    many_rows = [
        (
            f"FIX-{i:03d}",
            "FATP-L01-FCT01",
            date(2026, 11, 20),
            Decimal("1250.50"),
            UUID("12345678-1234-5678-1234-567812345678"),
            b"ok",
        )
        for i in range(12)
    ]
    fake_cur = _FakeSchemaCursor(many_rows)
    res = inspect_warehouse_schema(
        "postgresql://unused",
        schemas=("gold", "silver"),
        sample_limit=50,
        conn=_FakeSchemaConn(fake_cur),
    )

    assert res["schemas"] == ["gold", "silver"]
    assert res["sample_limit"] == 5
    assert fake_cur.executed_limits == [5]
    assert len(res["tables"]) == 1
    tbl = res["tables"][0]
    assert tbl["full_name"] == "gold.dim_test_fixture"
    assert tbl["primary_keys"] == ["fixture_code"]
    assert tbl["foreign_keys"] == [
        {"column": "machine_id", "ref_table": "gold.dim_machine", "ref_column": "machine_id"}
    ]
    assert len(tbl["sample_rows"]) == 5
    first_row = tbl["sample_rows"][0]
    assert first_row["installed_on"] == "2026-11-20"
    assert first_row["cost"] == 1250.5
    assert first_row["trace_uuid"] == "12345678-1234-5678-1234-567812345678"
    assert first_row["raw_blob"] == "ok"


# ---------------------------------------------------------------------------
# 3. Candidate validator: SQL injection, dangerous filters, missing DB tables/cols
# ---------------------------------------------------------------------------
def test_validate_candidate_ontology_guardrails_and_db_checks() -> None:
    exported = export_studio_ontology(ONTOLOGY_DIR)
    base_candidate = {
        "objects": copy.deepcopy(exported["objects"]),
        "relations": copy.deepcopy(exported["relations"]),
        "metrics": copy.deepcopy(exported["metrics"]),
    }

    # Valid with new object + mapped relation
    valid_cand = copy.deepcopy(base_candidate)
    valid_cand["objects"].append({**_sample_new_object(), "status": "DRAFT", "confidence": 0.9})
    valid_cand["relations"].append({**_sample_new_relation(), "status": "DRAFT"})
    ok_res = validate_candidate_ontology(
        valid_cand,
        ontology_dir=ONTOLOGY_DIR,
        check_db=True,
        db_schema_map=_full_db_schema_map(),
    )
    assert ok_res["valid"] is True, ok_res["errors"]
    assert ok_res["summary"]["objects_count"] == 10
    assert ok_res["summary"]["relations_count"] == 18
    assert "TestFixture" in ok_res["diffs"]["objects"]

    # Bad sql_expression (DELETE / pg_sleep / multi-statement)
    for bad_expr in (
        "DELETE FROM gold.fact_production_daily",
        "pg_sleep(10)",
        "COUNT(*); DROP TABLE gold.dim_machine",
        "SUM(;;;)",
    ):
        cand = copy.deepcopy(base_candidate)
        cand["metrics"][0]["sql_expression"] = bad_expr
        res = validate_candidate_ontology(cand, ontology_dir=ONTOLOGY_DIR, check_db=False)
        assert res["valid"] is False, f"Expected failure for sql_expression={bad_expr}"
        assert len(res["errors"]) >= 1

    # Dangerous mandatory_filters (DELETE / pg_sleep / semicolon)
    for bad_filter in (
        "DELETE FROM gold.fact_production_daily",
        "order_type = 'MP' OR pg_sleep(5) IS NULL",
        "order_type = 'MP'; DROP TABLE gold.dim_machine",
        "pg_read_file('/etc/passwd') IS NOT NULL",
    ):
        cand = copy.deepcopy(base_candidate)
        cand["metrics"][0]["mandatory_filters"] = [bad_filter]
        res = validate_candidate_ontology(cand, ontology_dir=ONTOLOGY_DIR, check_db=False)
        assert res["valid"] is False, f"Expected failure for mandatory_filter={bad_filter}"
        assert len(res["errors"]) >= 1

    # Non-existent table / missing primary_key / missing mapping column / missing metric dimension
    bad_db_cand = copy.deepcopy(base_candidate)
    bad_db_cand["objects"].append(
        {
            "name": "GhostObject",
            "display_name": "幽灵表",
            "primary_key": "ghost_id",
            "gold_table": "gold.dim_does_not_exist",
            "neo4j_label": "GhostObject",
            "description": "missing table",
            "properties": [{"name": "ghost_id", "type": "string", "description": "id"}],
        }
    )
    bad_db_cand["relations"].append(
        {
            "name": "BAD_MAP_REL",
            "from_object": "Machine",
            "to_object": "Part",
            "description": "bad col mapping",
            "properties": [],
            "mapping": {
                "source_table": "gold.dim_test_fixture",
                "from_column": "missing_from_col",
                "to_column": "machine_id",
                "property_columns": {"p": "missing_prop_col"},
            },
        }
    )
    bad_db_cand["metrics"][0]["allowed_dimensions"].append("nonexistent_dim")

    db_res = validate_candidate_ontology(
        bad_db_cand,
        ontology_dir=ONTOLOGY_DIR,
        check_db=True,
        db_schema_map=_full_db_schema_map(),
    )
    assert db_res["valid"] is False
    joined_errors = "\n".join(db_res["errors"])
    assert "gold.dim_does_not_exist" in joined_errors
    assert "missing_from_col" in joined_errors
    assert "missing_prop_col" in joined_errors
    assert "nonexistent_dim" in joined_errors


# ---------------------------------------------------------------------------
# 4. Atomic certify & backup (and zero side effects on validation failure)
# ---------------------------------------------------------------------------
def test_certify_and_write_ontology_atomic_and_rejects_invalid(tmp_path: Path) -> None:
    ont_dir = _copy_ontology_dir(tmp_path)
    backup_root = tmp_path / "backups"

    orig_bytes = {
        fname: (ont_dir / fname).read_bytes()
        for fname in ("objects.yaml", "relations.yaml", "metrics.yaml")
    }

    exported = export_studio_ontology(ont_dir)

    # Failure case: original YAML must remain byte-for-byte identical and no backup created
    bad_cand = {
        "objects": copy.deepcopy(exported["objects"]),
        "relations": copy.deepcopy(exported["relations"]),
        "metrics": copy.deepcopy(exported["metrics"]),
    }
    bad_cand["metrics"][0]["mandatory_filters"] = ["pg_sleep(5) IS NULL"]

    with pytest.raises(ValueError, match="failed validation"):
        certify_and_write_ontology(
            bad_cand,
            ontology_dir=ont_dir,
            backup_root=backup_root,
            check_db=False,
        )

    assert not backup_root.exists()
    for fname, before in orig_bytes.items():
        assert (ont_dir / fname).read_bytes() == before

    # Success case: backup created, YAML updated atomically, transient DRAFT fields stripped
    good_cand = {
        "objects": copy.deepcopy(exported["objects"])
        + [{**_sample_new_object(), "status": "DRAFT", "confidence": 0.92}],
        "relations": copy.deepcopy(exported["relations"])
        + [{**_sample_new_relation(), "status": "DRAFT"}],
        "metrics": copy.deepcopy(exported["metrics"]),
    }
    cert_res = certify_and_write_ontology(
        good_cand,
        ontology_dir=ont_dir,
        backup_root=backup_root,
        check_db=True,
        db_schema_map=_full_db_schema_map(),
    )
    assert cert_res["certified"] is True
    bdir = Path(cert_res["backup_dir"])
    assert bdir.is_dir()
    for fname, before in orig_bytes.items():
        assert (bdir / fname).read_bytes() == before

    reloaded = load_ontology(ont_dir)
    assert "TestFixture" in reloaded.objects
    assert "INSTALLED_ON" in reloaded.relations
    assert reloaded.relations["INSTALLED_ON"].mapping is not None
    assert "status: DRAFT" not in (ont_dir / "objects.yaml").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 5. AI draft generator: forces DRAFT status & handles bad JSON / errors
# ---------------------------------------------------------------------------
def _mock_llm_client(content: str | None = None, exc: Exception | None = None) -> MagicMock:
    client = MagicMock()
    if exc is not None:
        client.chat.completions.create.side_effect = exc
    else:
        msg = SimpleNamespace(content=content)
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=msg)]
        )
    return client


def test_generate_ai_draft_forces_draft_and_handles_errors() -> None:
    reg = load_ontology()
    settings = Settings(llm_api_key="test-key")
    table_schemas = [
        {
            "full_name": "gold.dim_test_fixture",
            "schema": "gold",
            "table": "dim_test_fixture",
            "comment": "测试治具表",
            "primary_keys": ["fixture_code"],
            "foreign_keys": [],
            "columns": [
                {"name": "fixture_code", "data_type": "text", "nullable": False, "is_pk": True},
                {"name": "fixture_name", "data_type": "text", "nullable": False, "is_pk": False},
                {"name": "machine_id", "data_type": "text", "nullable": True, "is_pk": False},
                {"name": "slot_no", "data_type": "integer", "nullable": True, "is_pk": False},
            ],
            "sample_rows": [],
        }
    ]

    llm_json = """```json
    {
      "objects": [
        {
          "name": "TestFixture",
          "display_name": "测试治具",
          "primary_key": "fixture_code",
          "gold_table": "gold.dim_test_fixture",
          "neo4j_label": "TestFixture",
          "description": "FATP 治具",
          "properties": [
            {"name": "fixture_code", "type": "string", "description": "编码"},
            {"name": "fixture_name", "type": "string", "description": "名称"}
          ],
          "status": "CERTIFIED",
          "confidence": 0.91,
          "rationale": "Found PK fixture_code"
        }
      ],
      "relations": [
        {
          "name": "INSTALLED_ON",
          "from_object": "TestFixture",
          "to_object": "Machine",
          "description": "治具装机关系",
          "properties": [],
          "mapping": {
            "source_table": "gold.dim_test_fixture",
            "from_column": "fixture_code",
            "to_column": "machine_id",
            "property_columns": {"slot_no": "slot_no"}
          },
          "status": "APPROVED",
          "confidence": 0.88,
          "rationale": "machine_id foreign key"
        }
      ],
      "metrics": [
        {
          "name": "active_fixture_count",
          "display_name": "治具数量",
          "unit": "count",
          "description": "统计治具数",
          "source_table": "gold.dim_test_fixture",
          "sql_expression": "COUNT(DISTINCT fixture_code)",
          "mandatory_filters": ["fixture_code IS NOT NULL"],
          "allowed_dimensions": ["machine_id"],
          "pitfall_note": "过滤空编码",
          "status": "PUBLISHED",
          "confidence": 0.82,
          "rationale": "Simple count metric"
        }
      ]
    }
    ```"""

    res = generate_ai_draft(
        settings=settings,
        table_schemas=table_schemas,
        existing_ontology=reg,
        user_hint="识别治具实体",
        client=_mock_llm_client(content=llm_json),
    )
    assert res["status"] == "DRAFT"
    assert len(res["draft"]["objects"]) == 1
    assert res["draft"]["objects"][0]["status"] == "DRAFT"
    assert res["draft"]["objects"][0]["valid"] is True
    assert res["draft"]["relations"][0]["status"] == "DRAFT"
    assert res["draft"]["relations"][0]["valid"] is True
    assert res["draft"]["metrics"][0]["status"] == "DRAFT"
    assert res["draft"]["metrics"][0]["valid"] is True

    # Malformed JSON returns graceful DRAFT error envelope
    bad_json_res = generate_ai_draft(
        settings=settings,
        table_schemas=table_schemas,
        existing_ontology=reg,
        client=_mock_llm_client(content="not valid json {{{{"),
    )
    assert bad_json_res["status"] == "DRAFT"
    assert bad_json_res["draft"] == {"objects": [], "relations": [], "metrics": []}
    assert "error" in bad_json_res
    assert bad_json_res["warnings"]

    # Client exception returns graceful DRAFT error envelope
    exc_res = generate_ai_draft(
        settings=settings,
        table_schemas=table_schemas,
        existing_ontology=reg,
        client=_mock_llm_client(exc=RuntimeError("upstream timeout")),
    )
    assert exc_res["status"] == "DRAFT"
    assert exc_res["draft"] == {"objects": [], "relations": [], "metrics": []}
    assert "upstream timeout" in exc_res["error"]


# ---------------------------------------------------------------------------
# 6. Declarative lossless Neo4j incremental sync (MERGE-only, never DELETE)
# ---------------------------------------------------------------------------
class _FakeSyncCursor:
    def __init__(self, schema_rows: list[tuple], data_by_table: dict[str, list[dict]]) -> None:
        self._schema_rows = schema_rows
        self._data_by_table = data_by_table
        self._result: list = []

    def __enter__(self) -> _FakeSyncCursor:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, query: object, params: tuple | None = None) -> None:
        q_str = str(query)
        if "information_schema.columns" in q_str:
            self._result = self._schema_rows
            return
        for table_name, rows in self._data_by_table.items():
            _, short_tbl = table_name.split(".", 1)
            if short_tbl in q_str:
                self._result = rows
                return
        self._result = []

    def fetchall(self) -> list:
        return self._result


class _FakeSyncConn:
    def __init__(self, cursor: _FakeSyncCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _FakeSyncCursor:
        return self._cursor


class _RecordingNeo4jSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __enter__(self) -> _RecordingNeo4jSession:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def run(self, cypher: str, **kwargs: object) -> list:
        self.calls.append((cypher, dict(kwargs)))
        return []


class _RecordingNeo4jDriver:
    def __init__(self, session: _RecordingNeo4jSession) -> None:
        self._session = session

    def session(self) -> _RecordingNeo4jSession:
        return self._session


def test_declarative_incremental_sync_is_lossless_merge_only(tmp_path: Path) -> None:
    ont_dir = _copy_ontology_dir(tmp_path)
    exported = export_studio_ontology(ont_dir)
    cand = {
        "objects": exported["objects"] + [_sample_new_object()],
        "relations": exported["relations"] + [_sample_new_relation()],
        "metrics": exported["metrics"],
    }
    certify_and_write_ontology(
        cand,
        ontology_dir=ont_dir,
        check_db=True,
        db_schema_map=_full_db_schema_map(),
    )
    reg = load_ontology(ont_dir)

    schema_rows = [
        ("gold", "dim_test_fixture", "fixture_code"),
        ("gold", "dim_test_fixture", "fixture_name"),
        ("gold", "dim_test_fixture", "machine_id"),
        ("gold", "dim_test_fixture", "slot_no"),
    ]
    data_by_table = {
        "gold.dim_test_fixture": [
            {
                "fixture_code": "FIX-001",
                "fixture_name": "射频治具A",
                "machine_id": "FATP-L01-FCT01",
                "slot_no": 1,
            },
            {
                "fixture_code": None,  # Must be excluded
                "fixture_name": "无效行",
                "machine_id": "FATP-L01-FCT01",
                "slot_no": 2,
            },
        ]
    }
    pg_conn = _FakeSyncConn(_FakeSyncCursor(schema_rows, data_by_table))
    neo_session = _RecordingNeo4jSession()
    neo_driver = _RecordingNeo4jDriver(neo_session)

    res = run_declarative_incremental_sync(
        settings=Settings(llm_api_key="test-key"),
        ontology=reg,
        neo4j_driver=neo_driver,
        object_names=["TestFixture"],
        relation_names=["INSTALLED_ON", "HAS_MACHINE"],
        pg_conn=pg_conn,
    )

    assert res["synced_objects"] == {"TestFixture": 1}
    assert res["synced_relations"] == {"INSTALLED_ON": 1}
    assert res["skipped_relations_without_mapping"] == ["HAS_MACHINE"]

    assert len(neo_session.calls) == 3
    for cypher, _kwargs in neo_session.calls:
        upper = cypher.upper()
        assert "DELETE" not in upper
        assert "DETACH" not in upper
        assert (
            "CREATE CONSTRAINT IF NOT EXISTS" in upper or "MERGE" in upper
        ), f"Unexpected Cypher: {cypher}"

    assert "MERGE (n:TestFixture {fixture_code: row.fixture_code})" in neo_session.calls[1][0]
    assert "MERGE (a)-[r:INSTALLED_ON]->(b)" in neo_session.calls[2][0]


# ---------------------------------------------------------------------------
# 7. AppRuntime.reload_ontology() propagation
# ---------------------------------------------------------------------------
def test_runtime_reload_ontology_updates_all_stores(tmp_path: Path) -> None:
    ont_dir = _copy_ontology_dir(tmp_path)
    initial_ont = load_ontology(ont_dir)
    pg_store = SimpleNamespace(ontology=initial_ont)
    action_store = SimpleNamespace(ontology=initial_ont)

    rt = AppRuntime(
        settings=Settings(llm_api_key="test-key"),
        ontology=initial_ont,
        pg_store=pg_store,  # type: ignore[arg-type]
        neo4j_store=MagicMock(),
        rag_store=MagicMock(),
        action_store=action_store,  # type: ignore[arg-type]
        ontology_dir=ont_dir,
    )

    exported = export_studio_ontology(ont_dir)
    certify_and_write_ontology(
        {
            "objects": exported["objects"] + [_sample_new_object()],
            "relations": exported["relations"] + [_sample_new_relation()],
            "metrics": exported["metrics"],
        },
        ontology_dir=ont_dir,
        check_db=False,
    )

    reloaded = rt.reload_ontology()
    assert "TestFixture" in reloaded.objects
    assert rt.ontology is reloaded
    assert rt.pg_store.ontology is reloaded
    assert rt.action_store.ontology is reloaded


# ---------------------------------------------------------------------------
# 8. Neo4jKnowledgeStore.get_full_graph(ontology=...) custom primary_key
# ---------------------------------------------------------------------------
def test_get_full_graph_uses_ontology_declared_primary_key(tmp_path: Path) -> None:
    ont_dir = _copy_ontology_dir(tmp_path)
    exported = export_studio_ontology(ont_dir)
    certify_and_write_ontology(
        {
            "objects": exported["objects"] + [_sample_new_object()],
            "relations": exported["relations"] + [_sample_new_relation()],
            "metrics": exported["metrics"],
        },
        ontology_dir=ont_dir,
        check_db=False,
    )
    reg = load_ontology(ont_dir)

    node_records = [
        {
            "eid": "4:abc:101",
            "labels": ["TestFixture"],
            "props": {
                "fixture_code": "FIX-RF-09",
                "fixture_name": "RF 屏蔽箱治具",
                "installed_at": datetime(2026, 11, 28, 8, 30),
            },
        },
        {
            "eid": "4:abc:102",
            "labels": ["Machine"],
            "props": {"machine_id": "FATP-L01-FCT01", "machine_name": "整机FCT测试台"},
        },
    ]
    edge_records = [
        {
            "src": "4:abc:101",
            "dst": "4:abc:102",
            "rtype": "INSTALLED_ON",
            "props": {"slot_no": 2},
        }
    ]

    class _FakeGraphSession:
        def __enter__(self) -> _FakeGraphSession:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def run(self, cypher: str) -> list[dict]:
            if "MATCH (a)-[r]->(b)" in cypher:
                return edge_records
            return node_records

    store = object.__new__(Neo4jKnowledgeStore)
    store._driver = SimpleNamespace(session=lambda: _FakeGraphSession())

    graph = store.get_full_graph(ontology=reg)
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}
    assert "FIX-RF-09" in nodes_by_id
    assert "4:abc:101" not in nodes_by_id
    assert nodes_by_id["FIX-RF-09"]["label"] == "TestFixture"
    assert "FATP-L01-FCT01" in nodes_by_id
    assert graph["edges"] == [
        {
            "id": "e-0",
            "source": "FIX-RF-09",
            "target": "FATP-L01-FCT01",
            "type": "INSTALLED_ON",
            "properties": {"slot_no": 2},
        }
    ]


# ---------------------------------------------------------------------------
# 9. FastAPI TestClient coverage for Studio endpoints
# ---------------------------------------------------------------------------
def test_fastapi_studio_endpoints(tmp_path: Path) -> None:
    project_root = str(Path(__file__).resolve().parents[1])
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from apps.api.server import create_app

    ont_dir = _copy_ontology_dir(tmp_path)
    initial_ont = load_ontology(ont_dir)
    fake_rt = AppRuntime(
        settings=Settings(llm_api_key="test-key"),
        ontology=initial_ont,
        pg_store=SimpleNamespace(ontology=initial_ont),  # type: ignore[arg-type]
        neo4j_store=MagicMock(),
        rag_store=MagicMock(),
        action_store=SimpleNamespace(ontology=initial_ont),  # type: ignore[arg-type]
        ontology_dir=ont_dir,
    )

    app = create_app(ontology_dir=ont_dir, runtime=fake_rt)
    client = TestClient(app)

    # GET /api/studio/ontology
    ont_resp = client.get("/api/studio/ontology")
    assert ont_resp.status_code == 200
    ont_data = ont_resp.json()
    assert len(ont_data["objects"]) == 12
    assert len(ont_data["relations"]) == 20
    assert len(ont_data["metrics"]) == 4
    assert "objects_meta" in ont_data
    assert "raw_yaml" in ont_data

    # GET /api/studio/schema rejects forbidden schema
    bad_schema_resp = client.get("/api/studio/schema?schemas=audit")
    assert bad_schema_resp.status_code == 400

    # POST /api/studio/validate (valid candidate, check_db=False)
    valid_payload = {
        "objects": ont_data["objects"] + [_sample_new_object()],
        "relations": ont_data["relations"] + [_sample_new_relation()],
        "metrics": ont_data["metrics"],
        "check_db": False,
    }
    val_ok = client.post("/api/studio/validate", json=valid_payload)
    assert val_ok.status_code == 200
    val_ok_body = val_ok.json()
    assert val_ok_body["valid"] is True
    assert val_ok_body["summary"]["objects_count"] == 10

    # POST /api/studio/validate (rejects dangerous SQL)
    bad_payload = copy.deepcopy(valid_payload)
    bad_payload["metrics"][0]["mandatory_filters"] = ["DELETE FROM gold.dim_machine"]
    val_bad = client.post("/api/studio/validate", json=bad_payload)
    assert val_bad.status_code == 200
    assert val_bad.json()["valid"] is False
    assert len(val_bad.json()["errors"]) >= 1

    # POST /api/studio/certify writes YAML and hot-reloads runtime
    cert_resp = client.post(
        "/api/studio/certify",
        json={**valid_payload, "sync_neo4j": False},
    )
    assert cert_resp.status_code == 200
    cert_body = cert_resp.json()
    assert cert_body["certified"] is True
    assert cert_body["ontology_counts"] == {"objects": 10, "relations": 18, "metrics": 4}
    assert "TestFixture" in fake_rt.ontology.objects
    assert fake_rt.pg_store.ontology is fake_rt.ontology
    assert fake_rt.action_store.ontology is fake_rt.ontology

    # GET / serves workbench HTML containing the 6th Studio tab
    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert 'id="tab-studio"' in index_resp.text
    assert 'data-tab="studio"' in index_resp.text

    # Static assets mounted at /static/ load cleanly
    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200
    assert "/api/studio/certify" in js_resp.text
    assert "getTypeMeta" in js_resp.text

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200
    assert ".studio-workbench" in css_resp.text


# ---------------------------------------------------------------------------
# 10. P0-1: AI draft normalization (string properties, dirty mapping, DRAFT)
# ---------------------------------------------------------------------------
def test_generate_ai_draft_normalizes_string_properties_and_dirty_mapping() -> None:
    reg = load_ontology()
    settings = Settings(llm_api_key="test-key")
    table_schemas = [
        {
            "full_name": "gold.dim_equipment_spec",
            "schema": "gold",
            "table": "dim_equipment_spec",
            "comment": "设备工艺规格维表",
            "primary_keys": ["spec_id"],
            "foreign_keys": [
                {
                    "column": "machine_id",
                    "ref_table": "gold.dim_machine",
                    "ref_column": "machine_id",
                }
            ],
            "columns": [
                {
                    "name": "spec_id",
                    "data_type": "character varying",
                    "nullable": False,
                    "comment": "规格编码",
                    "is_pk": True,
                },
                {
                    "name": "machine_id",
                    "data_type": "text",
                    "nullable": False,
                    "comment": "设备编码",
                    "is_pk": False,
                },
                {
                    "name": "upper_limit",
                    "data_type": "numeric",
                    "nullable": True,
                    "comment": "上限值",
                    "is_pk": False,
                },
                {
                    "name": "sample_count",
                    "data_type": "integer",
                    "nullable": True,
                    "comment": "样本数",
                    "is_pk": False,
                },
                {
                    "name": "is_active",
                    "data_type": "boolean",
                    "nullable": False,
                    "comment": "是否生效",
                    "is_pk": False,
                },
            ],
            "sample_rows": [],
        }
    ]

    noisy_llm_json = """
    {
      "objects": [
        {
          "name": "EquipmentSpec",
          "display_name": "设备工艺规格",
          "primary_key": "spec_id",
          "gold_table": "gold.dim_equipment_spec",
          "neo4j_label": "EquipmentSpec",
          "description": "设备工艺规格参数",
          "properties": ["spec_id", "machine_id", "upper_limit", "sample_count", "is_active"],
          "status": "CERTIFIED",
          "confidence": 0.9,
          "rationale": "String properties returned by LLM"
        }
      ],
      "relations": [
        {
          "name": "HAS_SPEC_DIRTY",
          "from_object": "Machine",
          "to_object": "EquipmentSpec",
          "description": "脏 mapping 字符串测试",
          "properties": ["machine_id"],
          "mapping": "gold.dim_equipment_spec.machine_id",
          "status": "APPROVED",
          "confidence": 0.8,
          "rationale": "Dirty string mapping"
        },
        {
          "name": "HAS_SPEC_SELF_COL",
          "from_object": "Machine",
          "to_object": "EquipmentSpec",
          "description": "同列自指映射测试",
          "properties": [],
          "mapping": {
            "source_table": "gold.dim_equipment_spec",
            "from_column": "machine_id",
            "to_column": "machine_id",
            "property_columns": {}
          },
          "status": "PUBLISHED",
          "confidence": 0.78,
          "rationale": "Same column self-ref"
        }
      ],
      "metrics": [
        {
          "name": "empty_filter_metric",
          "display_name": "空过滤指标",
          "unit": "count",
          "description": "缺少强制过滤条件",
          "source_table": "gold.dim_equipment_spec",
          "sql_expression": "COUNT(*)",
          "mandatory_filters": [],
          "allowed_dimensions": ["machine_id"],
          "pitfall_note": "test",
          "status": "CERTIFIED"
        }
      ]
    }
    """

    res = generate_ai_draft(
        settings=settings,
        table_schemas=table_schemas,
        existing_ontology=reg,
        user_hint="为设备工艺规格建对象",
        client=_mock_llm_client(content=noisy_llm_json),
    )

    assert res["status"] == "DRAFT"
    obj = res["draft"]["objects"][0]
    assert obj["status"] == "DRAFT"
    assert obj["valid"] is True
    props_by_name = {p["name"]: p for p in obj["properties"]}
    assert props_by_name["spec_id"] == {
        "name": "spec_id",
        "type": "string",
        "description": "规格编码",
    }
    assert props_by_name["upper_limit"]["type"] == "float"
    assert props_by_name["sample_count"]["type"] == "integer"
    assert props_by_name["is_active"]["type"] == "boolean"
    assert any("properties" in w for w in obj["warnings"])

    rel_dirty, rel_self_col = res["draft"]["relations"]
    assert rel_dirty["status"] == "DRAFT"
    assert rel_dirty["mapping"] is None
    assert rel_dirty["valid"] is True
    assert rel_dirty["properties"] == [
        {"name": "machine_id", "type": "string", "description": "machine_id"}
    ]
    assert any("mapping" in w for w in rel_dirty["warnings"])

    assert rel_self_col["status"] == "DRAFT"
    assert rel_self_col["mapping"] is None
    assert rel_self_col["valid"] is True
    assert any("同列自指" in w for w in rel_self_col["warnings"])

    metric = res["draft"]["metrics"][0]
    assert metric["status"] == "DRAFT"
    assert metric["valid"] is False
    assert any("mandatory_filters" in w for w in metric["warnings"])


# ---------------------------------------------------------------------------
# 11. P0-2: Atomic write rollback on mid-write failure or post-write load failure
# ---------------------------------------------------------------------------
def test_certify_and_write_ontology_rolls_back_on_partial_write_and_load_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dataagent_ontology.studio_service as studio_mod

    ont_dir = _copy_ontology_dir(tmp_path)
    backup_root = tmp_path / "backups"
    orig_bytes = {
        fname: (ont_dir / fname).read_bytes()
        for fname in ("objects.yaml", "relations.yaml", "metrics.yaml")
    }
    exported = export_studio_ontology(ont_dir)
    good_cand = {
        "objects": copy.deepcopy(exported["objects"]) + [_sample_new_object()],
        "relations": copy.deepcopy(exported["relations"]) + [_sample_new_relation()],
        "metrics": copy.deepcopy(exported["metrics"]),
    }

    # Case A: Fail while writing the 2nd YAML file (relations.yaml)
    real_atomic_write = studio_mod._atomic_write_text
    call_count = 0

    def _fail_second_write(target_path: Path, content: str) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("simulated disk full on relations.yaml")
        real_atomic_write(target_path, content)

    monkeypatch.setattr(studio_mod, "_atomic_write_text", _fail_second_write)
    with pytest.raises(ValueError, match="rolled back"):
        certify_and_write_ontology(
            good_cand,
            ontology_dir=ont_dir,
            backup_root=backup_root,
            check_db=False,
        )
    monkeypatch.setattr(studio_mod, "_atomic_write_text", real_atomic_write)

    for fname, before in orig_bytes.items():
        assert (ont_dir / fname).read_bytes() == before

    # Case B: All 3 files write, but post-write load_ontology raises an error
    def _fail_post_load(_dir: Path = ONTOLOGY_DIR) -> object:
        raise RuntimeError("simulated post-write verification failure")

    monkeypatch.setattr(studio_mod, "load_ontology", _fail_post_load)
    with pytest.raises(ValueError, match="rolled back"):
        certify_and_write_ontology(
            good_cand,
            ontology_dir=ont_dir,
            backup_root=backup_root,
            check_db=False,
        )

    for fname, before in orig_bytes.items():
        assert (ont_dir / fname).read_bytes() == before


# ---------------------------------------------------------------------------
# 12. P0-3 & P1-1: Machine ALARM protection, batch_size slicing & merged_count
# ---------------------------------------------------------------------------
class _CountingNeo4jResult:
    def __init__(self, merged_count: int) -> None:
        self._merged_count = merged_count

    def single(self) -> dict[str, int]:
        return {"merged_count": self._merged_count}


class _CountingNeo4jSession:
    def __init__(self, rel_counts: list[int]) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._rel_counts = list(rel_counts)

    def __enter__(self) -> _CountingNeo4jSession:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def run(self, cypher: str, **kwargs: object) -> object:
        self.calls.append((cypher, dict(kwargs)))
        if "RETURN count(r) AS merged_count" in cypher:
            cnt = self._rel_counts.pop(0) if self._rel_counts else 0
            return _CountingNeo4jResult(cnt)
        return []


def test_declarative_sync_machine_alarm_protection_batching_and_merged_count(
    tmp_path: Path,
) -> None:
    ont_dir = _copy_ontology_dir(tmp_path)
    exported = export_studio_ontology(ont_dir)
    cand = {
        "objects": exported["objects"] + [_sample_new_object()],
        "relations": exported["relations"] + [_sample_new_relation()],
        "metrics": exported["metrics"],
    }
    certify_and_write_ontology(
        cand,
        ontology_dir=ont_dir,
        check_db=True,
        db_schema_map=_full_db_schema_map(),
    )
    reg = load_ontology(ont_dir)

    schema_rows = [
        ("gold", "dim_machine", "machine_id"),
        ("gold", "dim_machine", "machine_name"),
        ("gold", "dim_machine", "status"),
        ("gold", "dim_test_fixture", "fixture_code"),
        ("gold", "dim_test_fixture", "fixture_name"),
        ("gold", "dim_test_fixture", "machine_id"),
        ("gold", "dim_test_fixture", "slot_no"),
    ]
    data_by_table = {
        "gold.dim_machine": [
            {"machine_id": f"M-{i:02d}", "machine_name": f"Machine {i}", "status": "ACTIVE"}
            for i in range(1, 6)
        ],
        "gold.dim_test_fixture": [
            {
                "fixture_code": f"FIX-{i:03d}",
                "fixture_name": f"Fixture {i}",
                "machine_id": f"M-{i:02d}",
                "slot_no": i,
            }
            for i in range(1, 6)
        ],
    }

    pg_conn = _FakeSyncConn(_FakeSyncCursor(schema_rows, data_by_table))
    # 5 PG relation rows split into 3 batches (2 + 2 + 1); Neo4j actually merges 1 + 1 + 1 = 3
    neo_session = _CountingNeo4jSession(rel_counts=[1, 1, 1])
    neo_driver = _RecordingNeo4jDriver(neo_session)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="batch_size"):
        run_declarative_incremental_sync(
            settings=Settings(llm_api_key="test-key"),
            ontology=reg,
            neo4j_driver=neo_driver,
            object_names=["Machine"],
            relation_names=[],
            pg_conn=pg_conn,
            batch_size=0,
        )

    res = run_declarative_incremental_sync(
        settings=Settings(llm_api_key="test-key"),
        ontology=reg,
        neo4j_driver=neo_driver,
        object_names=["Machine"],
        relation_names=["INSTALLED_ON"],
        pg_conn=pg_conn,
        batch_size=2,
    )

    assert res["synced_objects"] == {"Machine": 5}
    assert res["synced_relations"] == {"INSTALLED_ON": 3}

    machine_merge_calls = [
        (cypher, kw)
        for cypher, kw in neo_session.calls
        if "MERGE (n:Machine {machine_id: row.machine_id})" in cypher
    ]
    assert len(machine_merge_calls) == 3  # 5 rows / batch_size=2 -> 3 batches
    assert [len(kw["rows"]) for _, kw in machine_merge_calls] == [2, 2, 1]
    for cypher, _ in machine_merge_calls:
        assert "prev_status = 'ALARM'" in cypher
        assert "apoc" not in cypher.lower()
        assert "DELETE" not in cypher.upper()

    rel_merge_calls = [
        (cypher, kw)
        for cypher, kw in neo_session.calls
        if "MERGE (a)-[r:INSTALLED_ON]->(b)" in cypher
    ]
    assert len(rel_merge_calls) == 3  # 5 rows / batch_size=2 -> 3 batches
    assert [len(kw["rows"]) for _, kw in rel_merge_calls] == [2, 2, 1]
    for cypher, _ in rel_merge_calls:
        assert "RETURN count(r) AS merged_count" in cypher
        assert "apoc" not in cypher.lower()
        assert "DELETE" not in cypher.upper()


# ---------------------------------------------------------------------------
# 13. P1-2: /api/studio/certify returns HTTP 200 even if Neo4j sync raises
# ---------------------------------------------------------------------------
def test_fastapi_studio_certify_returns_200_when_neo4j_sync_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = str(Path(__file__).resolve().parents[1])
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    import apps.api.server as server_mod

    ont_dir = _copy_ontology_dir(tmp_path)
    initial_ont = load_ontology(ont_dir)
    fake_rt = AppRuntime(
        settings=Settings(llm_api_key="test-key"),
        ontology=initial_ont,
        pg_store=SimpleNamespace(ontology=initial_ont),  # type: ignore[arg-type]
        neo4j_store=MagicMock(),
        rag_store=MagicMock(),
        action_store=SimpleNamespace(ontology=initial_ont),  # type: ignore[arg-type]
        ontology_dir=ont_dir,
    )

    def _boom_sync(**_kwargs: object) -> dict:
        raise RuntimeError("Neo4j bolt connection refused")

    monkeypatch.setattr(server_mod, "run_declarative_incremental_sync", _boom_sync)

    app = server_mod.create_app(ontology_dir=ont_dir, runtime=fake_rt)
    client = TestClient(app)
    ont_data = client.get("/api/studio/ontology").json()
    payload = {
        "objects": ont_data["objects"] + [_sample_new_object()],
        "relations": ont_data["relations"] + [_sample_new_relation()],
        "metrics": ont_data["metrics"],
        "check_db": False,
        "sync_neo4j": True,
    }

    resp = client.post("/api/studio/certify", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["certified"] is True
    assert body["sync_result"]["status"] == "failed"
    assert "Neo4j bolt connection refused" in body["sync_result"]["error"]
    assert "TestFixture" in fake_rt.ontology.objects


# ---------------------------------------------------------------------------
# 14. P1-3: Strip ANSI escape sequences from sqlglot validation error strings
# ---------------------------------------------------------------------------
def test_validate_candidate_ontology_strips_ansi_from_sqlglot_errors() -> None:
    exported = export_studio_ontology(ONTOLOGY_DIR)
    for bad_sql in ("DELETE FROM gold.fact_production_daily", "SUM(;;;)"):
        cand = {
            "objects": copy.deepcopy(exported["objects"]),
            "relations": copy.deepcopy(exported["relations"]),
            "metrics": copy.deepcopy(exported["metrics"]),
        }
        cand["metrics"][0]["sql_expression"] = bad_sql
        res = validate_candidate_ontology(cand, ontology_dir=ONTOLOGY_DIR, check_db=False)
        assert res["valid"] is False
        assert res["errors"]
        for err in res["errors"]:
            assert "\x1b[" not in err, f"Found ANSI escape code in error: {err!r}"
