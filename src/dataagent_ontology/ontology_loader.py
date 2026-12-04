"""Strict loader and cross-file validator for ontology/*.yaml."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import sqlglot
import yaml
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator
from sqlglot.errors import SqlglotError

from dataagent_ontology.config import ONTOLOGY_DIR

SAFE_TABLE_RE = re.compile(r"^(gold|silver)\.[a-zA-Z_][a-zA-Z0-9_]*$")
SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def validate_safe_table_name(value: str, field_label: str = "table") -> str:
    if not isinstance(value, str) or not SAFE_TABLE_RE.match(value):
        raise ValueError(
            f"Invalid {field_label} '{value}': must match ^(gold|silver)\\.[a-zA-Z_][a-zA-Z0-9_]*$"
        )
    return value


def validate_safe_identifier(value: str, field_label: str = "identifier") -> str:
    if not isinstance(value, str) or not SAFE_IDENT_RE.match(value):
        raise ValueError(
            f"Invalid {field_label} '{value}': must match ^[a-zA-Z_][a-zA-Z0-9_]*$"
        )
    return value


class PropertyDef(BaseModel):
    name: str
    type: str
    description: str
    enum: list[str] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_safe_identifier(v, "PropertyDef.name")


class ObjectDef(BaseModel):
    name: str
    display_name: str
    primary_key: str
    gold_table: str
    neo4j_label: str
    description: str
    properties: list[PropertyDef] = Field(min_length=1)

    @field_validator("name", "primary_key", "neo4j_label")
    @classmethod
    def validate_identifiers(cls, v: str, info: ValidationInfo) -> str:
        return validate_safe_identifier(v, f"ObjectDef.{info.field_name}")

    @field_validator("gold_table")
    @classmethod
    def validate_gold_table(cls, v: str) -> str:
        return validate_safe_table_name(v, "ObjectDef.gold_table")

    @model_validator(mode="after")
    def validate_primary_key_exists(self) -> ObjectDef:
        prop_names = {p.name for p in self.properties}
        if self.primary_key not in prop_names:
            raise ValueError(
                f"Object '{self.name}' primary_key '{self.primary_key}' "
                f"is missing from properties: {sorted(prop_names)}"
            )
        return self


class ObjectsFile(BaseModel):
    version: str
    domain: str
    description: str
    objects: list[ObjectDef] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_names(self) -> ObjectsFile:
        seen: set[str] = set()
        for obj in self.objects:
            if obj.name in seen:
                raise ValueError(f"Duplicate object name '{obj.name}'")
            seen.add(obj.name)
        return self


class RelationMappingDef(BaseModel):
    source_table: str
    from_column: str
    to_column: str
    property_columns: dict[str, str] = Field(default_factory=dict)

    @field_validator("source_table")
    @classmethod
    def validate_source_table(cls, v: str) -> str:
        return validate_safe_table_name(v, "RelationMappingDef.source_table")

    @field_validator("from_column", "to_column")
    @classmethod
    def validate_key_columns(cls, v: str, info: ValidationInfo) -> str:
        return validate_safe_identifier(v, f"RelationMappingDef.{info.field_name}")

    @field_validator("property_columns")
    @classmethod
    def validate_property_columns(cls, v: dict[str, str]) -> dict[str, str]:
        for rel_prop, col_name in v.items():
            validate_safe_identifier(rel_prop, "RelationMappingDef.property_columns key")
            validate_safe_identifier(col_name, f"RelationMappingDef.property_columns['{rel_prop}']")
        return v


class RelationDef(BaseModel):
    name: str
    from_object: str
    to_object: str
    description: str
    properties: list[PropertyDef] = Field(default_factory=list)
    mapping: RelationMappingDef | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_safe_identifier(v, "RelationDef.name")


class RelationsFile(BaseModel):
    version: str
    description: str
    max_traversal_hops: int = Field(ge=1, le=3)
    relations: list[RelationDef] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_names(self) -> RelationsFile:
        seen: set[str] = set()
        for rel in self.relations:
            if rel.name in seen:
                raise ValueError(f"Duplicate relation name '{rel.name}'")
            seen.add(rel.name)
        return self


class MetricDef(BaseModel):
    name: str
    display_name: str
    unit: str
    description: str
    source_table: str
    sql_expression: str
    mandatory_filters: list[str] = Field(min_length=1)
    allowed_dimensions: list[str] = Field(min_length=1)
    pitfall_note: str
    metric_type: Literal["atomic", "derived"] = "atomic"
    derived_expression: str | None = None
    component_metrics: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_safe_identifier(v, "MetricDef.name")

    @field_validator("source_table")
    @classmethod
    def validate_source_table(cls, v: str) -> str:
        return validate_safe_table_name(v, "MetricDef.source_table")

    @field_validator("allowed_dimensions")
    @classmethod
    def validate_allowed_dimensions(cls, v: list[str]) -> list[str]:
        for dim in v:
            validate_safe_identifier(dim, "MetricDef.allowed_dimensions")
        return v

    @model_validator(mode="after")
    def validate_sql_expression(self) -> MetricDef:
        try:
            sqlglot.parse_one(self.sql_expression, read="postgres")
        except SqlglotError as exc:
            raise ValueError(f"Invalid sql_expression '{self.sql_expression}': {exc}") from exc
        return self


class MetricsFile(BaseModel):
    version: str
    description: str
    metrics: list[MetricDef] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_names(self) -> MetricsFile:
        seen: set[str] = set()
        for metric in self.metrics:
            if metric.name in seen:
                raise ValueError(f"Duplicate metric name '{metric.name}'")
            seen.add(metric.name)
        return self


class ActionParamDef(BaseModel):
    name: str
    type: str
    required: bool = True
    enum: list[str] | None = None


class ActionDef(BaseModel):
    name: str
    display_name: str
    phase: str
    target_object: str
    requires_human_confirmation: bool = True
    description: str
    parameters: list[ActionParamDef] = Field(min_length=1)
    preconditions: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    rollback_supported: bool = True


class ActionsFile(BaseModel):
    version: str
    description: str
    actions: list[ActionDef] = Field(default_factory=list)


class FunctionParamDef(BaseModel):
    name: str
    type: str
    required: bool = False
    description: str = ""
    enum: list[str] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_safe_identifier(v, "FunctionParamDef.name")


class FunctionDef(BaseModel):
    name: str
    display_name: str
    category: str
    phase: str = "v2.0"
    entrypoint: str
    description: str
    target_objects: list[str] = Field(default_factory=list)
    parameters: list[FunctionParamDef] = Field(default_factory=list)
    returns_summary: str = ""

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return validate_safe_identifier(v, "FunctionDef.name")


class FunctionsFile(BaseModel):
    version: str
    description: str
    functions: list[FunctionDef] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_names(self) -> FunctionsFile:
        seen: set[str] = set()
        for fn in self.functions:
            if fn.name in seen:
                raise ValueError(f"Duplicate function name '{fn.name}'")
            seen.add(fn.name)
        return self


class OntologyRegistry(BaseModel):
    """Unified, cross-validated in-memory view of ontology/*.yaml."""

    domain: str
    version: str
    max_traversal_hops: int
    objects: dict[str, ObjectDef]
    relations: dict[str, RelationDef]
    metrics: dict[str, MetricDef]
    actions: dict[str, ActionDef]
    functions: dict[str, FunctionDef] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_cross_references(self) -> OntologyRegistry:
        object_names = set(self.objects.keys())
        for rel in self.relations.values():
            if rel.from_object not in object_names:
                raise ValueError(
                    f"Relation '{rel.name}' references unknown from_object '{rel.from_object}'"
                )
            if rel.to_object not in object_names:
                raise ValueError(
                    f"Relation '{rel.name}' references unknown to_object '{rel.to_object}'"
                )
        for act in self.actions.values():
            if act.target_object not in object_names:
                raise ValueError(
                    f"Action '{act.name}' references unknown target_object '{act.target_object}'"
                )
        for fn in self.functions.values():
            for obj_name in fn.target_objects:
                if obj_name not in object_names:
                    raise ValueError(
                        f"Function '{fn.name}' references unknown target_object '{obj_name}'"
                    )
        for metric in self.metrics.values():
            if metric.metric_type == "derived":
                if not metric.derived_expression or not metric.component_metrics:
                    raise ValueError(
                        f"Derived metric '{metric.name}' must define both derived_expression and component_metrics"
                    )
                for comp in metric.component_metrics:
                    ref_name = comp.get("metric_name")
                    if ref_name not in self.metrics:
                        raise ValueError(
                            f"Derived metric '{metric.name}' references unknown component metric '{ref_name}'"
                        )
        return self


def _read_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_ontology(ontology_dir: Path = ONTOLOGY_DIR) -> OntologyRegistry:
    """Load and strictly validate ontology YAML files (objects, relations, metrics, actions, optional functions)."""
    objects_file = ObjectsFile.model_validate(_read_yaml(ontology_dir / "objects.yaml"))
    relations_file = RelationsFile.model_validate(_read_yaml(ontology_dir / "relations.yaml"))
    metrics_file = MetricsFile.model_validate(_read_yaml(ontology_dir / "metrics.yaml"))
    actions_file = ActionsFile.model_validate(_read_yaml(ontology_dir / "actions.yaml"))

    functions_path = ontology_dir / "functions.yaml"
    functions_map: dict[str, FunctionDef] = {}
    if functions_path.exists():
        functions_file = FunctionsFile.model_validate(_read_yaml(functions_path))
        functions_map = {fn.name: fn for fn in functions_file.functions}

    return OntologyRegistry(
        domain=objects_file.domain,
        version=objects_file.version,
        max_traversal_hops=relations_file.max_traversal_hops,
        objects={o.name: o for o in objects_file.objects},
        relations={r.name: r for r in relations_file.relations},
        metrics={m.name: m for m in metrics_file.metrics},
        actions={a.name: a for a in actions_file.actions},
        functions=functions_map,
    )


if __name__ == "__main__":
    registry = load_ontology()
    print(
        f"[OK] Ontology validated: domain={registry.domain}, version={registry.version}\n"
        f"     Objects   ({len(registry.objects)}): {', '.join(registry.objects)}\n"
        f"     Relations ({len(registry.relations)}): {', '.join(registry.relations)}\n"
        f"     Metrics   ({len(registry.metrics)}): {', '.join(registry.metrics)}\n"
        f"     Actions   ({len(registry.actions)}): {', '.join(registry.actions)}\n"
        f"     Functions ({len(registry.functions)}): {', '.join(registry.functions)}\n"
        f"     Max Graph Hops: {registry.max_traversal_hops}"
    )
