"""Strict loader and cross-file validator for ontology/*.yaml."""

from __future__ import annotations

from pathlib import Path

import sqlglot
import yaml
from pydantic import BaseModel, Field, model_validator

from dataagent_ontology.config import ONTOLOGY_DIR


class PropertyDef(BaseModel):
    name: str
    type: str
    description: str
    enum: list[str] | None = None


class ObjectDef(BaseModel):
    name: str
    display_name: str
    primary_key: str
    gold_table: str
    neo4j_label: str
    description: str
    properties: list[PropertyDef] = Field(min_length=1)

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


class RelationDef(BaseModel):
    name: str
    from_object: str
    to_object: str
    description: str
    properties: list[PropertyDef] = Field(default_factory=list)


class RelationsFile(BaseModel):
    version: str
    description: str
    max_traversal_hops: int = Field(ge=1, le=3)
    relations: list[RelationDef] = Field(min_length=1)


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

    @model_validator(mode="after")
    def validate_sql_expression(self) -> MetricDef:
        sqlglot.parse_one(self.sql_expression, read="postgres")
        return self


class MetricsFile(BaseModel):
    version: str
    description: str
    metrics: list[MetricDef] = Field(min_length=1)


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


class ActionsFile(BaseModel):
    version: str
    description: str
    actions: list[ActionDef] = Field(default_factory=list)


class OntologyRegistry(BaseModel):
    """Unified, cross-validated in-memory view of ontology/*.yaml."""

    domain: str
    version: str
    max_traversal_hops: int
    objects: dict[str, ObjectDef]
    relations: dict[str, RelationDef]
    metrics: dict[str, MetricDef]
    actions: dict[str, ActionDef]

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
        return self


def _read_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_ontology(ontology_dir: Path = ONTOLOGY_DIR) -> OntologyRegistry:
    """Load and strictly validate all four ontology YAML files."""
    objects_file = ObjectsFile.model_validate(_read_yaml(ontology_dir / "objects.yaml"))
    relations_file = RelationsFile.model_validate(_read_yaml(ontology_dir / "relations.yaml"))
    metrics_file = MetricsFile.model_validate(_read_yaml(ontology_dir / "metrics.yaml"))
    actions_file = ActionsFile.model_validate(_read_yaml(ontology_dir / "actions.yaml"))

    return OntologyRegistry(
        domain=objects_file.domain,
        version=objects_file.version,
        max_traversal_hops=relations_file.max_traversal_hops,
        objects={o.name: o for o in objects_file.objects},
        relations={r.name: r for r in relations_file.relations},
        metrics={m.name: m for m in metrics_file.metrics},
        actions={a.name: a for a in actions_file.actions},
    )


if __name__ == "__main__":
    registry = load_ontology()
    print(
        f"[OK] Ontology validated: domain={registry.domain}, version={registry.version}\n"
        f"     Objects   ({len(registry.objects)}): {', '.join(registry.objects)}\n"
        f"     Relations ({len(registry.relations)}): {', '.join(registry.relations)}\n"
        f"     Metrics   ({len(registry.metrics)}): {', '.join(registry.metrics)}\n"
        f"     Actions   ({len(registry.actions)}): {', '.join(registry.actions)}\n"
        f"     Max Graph Hops: {registry.max_traversal_hops}"
    )
