"""Unified Application Runtime Container managing singleton stores and shared DB drivers.

Eliminates per-request YAML reloads, duplicate Neo4j drivers, and repeated DDL executions
across FastAPI, CLI, MCP Server, and Evaluation runners.
"""

from __future__ import annotations

from dataclasses import dataclass

from dataagent_ontology.config import Settings, get_settings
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

    @classmethod
    def create(cls, ensure_action_tables: bool = True) -> AppRuntime:
        settings = get_settings()
        ontology = load_ontology()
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
        )

    def close(self) -> None:
        self.neo4j_store.close()
