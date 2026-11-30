"""Unified Application Runtime Container managing singleton stores and shared DB drivers.

Eliminates per-request YAML reloads, duplicate Neo4j drivers, and repeated DDL executions
across FastAPI, CLI, MCP Server, and Evaluation runners.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from dataagent_ontology.config import ONTOLOGY_DIR, Settings, get_settings
from dataagent_ontology.knowledge_store.action_store import ActionStore
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import OntologyRegistry, load_ontology


@dataclass
class AppRuntime:
    settings: Settings
    ontology: OntologyRegistry
    pg_store: PostgresKnowledgeStore
    neo4j_store: Neo4jKnowledgeStore
    rag_store: HybridGraphRAGStore
    action_store: ActionStore
    ontology_dir: Path = ONTOLOGY_DIR
    _reload_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    @classmethod
    def create(
        cls,
        ensure_action_tables: bool = True,
        ontology_dir: Path = ONTOLOGY_DIR,
    ) -> AppRuntime:
        settings = get_settings()
        ontology = load_ontology(ontology_dir)
        pg_store = PostgresKnowledgeStore(settings, ontology)
        neo4j_store = Neo4jKnowledgeStore(settings)
        # Share the single Neo4j Driver across Neo4jStore, HybridGraphRAGStore, and ActionStore
        shared_driver = neo4j_store.driver
        rag_store = HybridGraphRAGStore(settings, pg_store, neo4j_driver=shared_driver)
        action_store = ActionStore(
            settings,
            ontology,
            neo4j_driver=shared_driver,
            init_tables=ensure_action_tables,
        )
        return cls(
            settings=settings,
            ontology=ontology,
            pg_store=pg_store,
            neo4j_store=neo4j_store,
            rag_store=rag_store,
            action_store=action_store,
            ontology_dir=ontology_dir,
        )

    def reload_ontology(self, ontology_dir: Path | None = None) -> OntologyRegistry:
        """Thread-safely reload ontology YAML files and propagate across runtime stores."""
        target_dir = ontology_dir or self.ontology_dir
        with self._reload_lock:
            new_ontology = load_ontology(target_dir)
            self.ontology = new_ontology
            self.pg_store.ontology = new_ontology
            self.action_store.ontology = new_ontology
            return new_ontology

    def close(self) -> None:
        self.neo4j_store.close()
