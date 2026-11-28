"""Hybrid GraphRAG Retrieval Store: pgvector cosine search + Neo4j 2-hop Ontology expansion + RRF fusion."""

from __future__ import annotations

import re
from typing import Any

import psycopg
from neo4j import GraphDatabase
from openai import OpenAI
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore

_ENTITY_TOKEN_RE = re.compile(
    r"\b(?:SMT-L\d+-[A-Z0-9]+|FATP-L\d+-[A-Z0-9]+|ALM-[A-Z]+-\d+|FM-[A-Z0-9-]+|"
    r"MAT-[A-Z0-9-]+|PCBA-[A-Z0-9-]+|PHONE-[A-Z0-9-]+|MOD-[A-Z0-9-]+|"
    r"LOT-[A-Z0-9-]+|WO-\d+-[A-Z0-9]+|MES-[A-Z0-9-]+|MB-[A-Z0-9-]+|FG-[A-Z0-9-]+|"
    r"ECN-\d+-\d+|SOP-[A-Z]+-\d+)\b",
    re.IGNORECASE,
)


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


class HybridGraphRAGStore:
    """Combines pgvector semantic recall with Neo4j bounded 1-2 hop SOP graph recall via RRF."""

    def __init__(
        self,
        settings: Settings,
        pg_store: PostgresKnowledgeStore,
        neo4j_driver: Any | None = None,
    ) -> None:
        self.settings = settings
        self.pg = pg_store
        self._embed_client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=60.0,
        )
        self._owns_driver = neo4j_driver is None
        self._neo4j = neo4j_driver or GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )

    def close(self) -> None:
        if self._owns_driver:
            self._neo4j.close()

    def _embed_query(self, text: str) -> str:
        resp = self._embed_client.embeddings.create(
            model=self.settings.embedding_model,
            input=[text],
            dimensions=self.settings.embedding_dimensions,
        )
        return _format_pgvector(resp.data[0].embedding)

    def vector_search(
        self,
        query: str,
        top_k: int = 5,
        qvec: str | None = None,
        doc_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Pure pgvector cosine similarity search over gold.sop_chunks with optional doc_type filter."""
        vec_literal = qvec or self._embed_query(query)
        where_sql = "WHERE doc_type = %s" if doc_type else ""
        params: list[Any] = [vec_literal]
        if doc_type:
            params.append(doc_type.strip().upper())
        params.extend([vec_literal, top_k])

        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        chunk_id,
                        doc_id,
                        doc_title,
                        doc_type,
                        section_title,
                        content,
                        linked_failure_modes,
                        linked_machines,
                        linked_parts,
                        ROUND((1 - (embedding <=> %s::vector))::numeric, 4)::float AS vector_score
                    FROM gold.sop_chunks
                    {where_sql}
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    params,
                )
                return [dict(r) for r in cur.fetchall()]

    def _graph_expand_doc_ids(self, seed_ids: list[str]) -> list[dict[str, Any]]:
        """Bounded 1-2 hop Neo4j traversal from any Ontology entity to linked SOPDocuments."""
        if not seed_ids:
            return []
        upper_seeds = [s.upper() for s in seed_ids]
        with self._neo4j.session() as session:
            recs = session.run(
                """
                MATCH (n)
                WHERE toUpper(coalesce(n.machine_id, '')) IN $seeds
                   OR toUpper(coalesce(n.alarm_code, '')) IN $seeds
                   OR toUpper(coalesce(n.failure_mode_id, '')) IN $seeds
                   OR toUpper(coalesce(n.part_id, '')) IN $seeds
                   OR toUpper(coalesce(n.lot_id, '')) IN $seeds
                   OR toUpper(coalesce(n.work_order_id, '')) IN $seeds
                   OR toUpper(coalesce(n.doc_id, '')) IN $seeds
                MATCH p = (n)-[*0..2]-(d:SOPDocument)
                RETURN
                    d.doc_id AS doc_id,
                    d.title  AS title,
                    min(length(p)) AS min_hops,
                    collect(DISTINCT labels(n)[0] + ':' + coalesce(
                        n.machine_id, n.alarm_code, n.failure_mode_id,
                        n.part_id, n.lot_id, n.work_order_id, n.doc_id
                    )) AS matched_anchors
                ORDER BY min_hops ASC, d.doc_id ASC
                LIMIT 8
                """,
                seeds=upper_seeds,
            )
            return [dict(r) for r in recs]

    def _fetch_chunks_by_doc_ids(
        self,
        doc_ids: list[str],
        qvec: str,
        limit: int = 8,
        doc_type: str | None = None,
    ) -> list[dict[str, Any]]:
        if not doc_ids:
            return []
        type_clause = "AND doc_type = %s" if doc_type else ""
        params: list[Any] = [qvec, doc_ids]
        if doc_type:
            params.append(doc_type.strip().upper())
        params.extend([qvec, limit])
        with psycopg.connect(self.settings.postgres_dsn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        chunk_id,
                        doc_id,
                        doc_title,
                        doc_type,
                        section_title,
                        content,
                        linked_failure_modes,
                        linked_machines,
                        linked_parts,
                        ROUND((1 - (embedding <=> %s::vector))::numeric, 4)::float AS vector_score
                    FROM gold.sop_chunks
                    WHERE doc_id = ANY(%s)
                    {type_clause}
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    params,
                )
                return [dict(r) for r in cur.fetchall()]

    def hybrid_search(
        self,
        query: str,
        entity_id: str | None = None,
        doc_type: str | None = None,
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Hybrid GraphRAG: pgvector recall + Neo4j 2-hop graph expansion fused via RRF (k=60)."""
        qvec = self._embed_query(query)

        raw_seeds = list(_ENTITY_TOKEN_RE.findall(query))
        if entity_id:
            raw_seeds.append(entity_id.strip())

        resolved_seeds: list[str] = []
        resolution_notes: list[str] = []
        for token in dict.fromkeys(raw_seeds):
            golden, src = self.pg.resolve_part_id(token)
            resolved_seeds.append(golden)
            if golden != token.upper():
                resolution_notes.append(f"Resolved legacy code '{token}' -> '{golden}' ({src})")
            elif token.upper() not in resolved_seeds:
                resolved_seeds.append(token.upper())

        # Channel 1: Vector Recall (reuses qvec -> strictly 1 embedding API call per hybrid search!)
        vec_hits = self.vector_search(query, top_k=max(top_k * 2, 8), qvec=qvec, doc_type=doc_type)

        # Channel 2: Ontology Graph 2-Hop Recall
        graph_docs = self._graph_expand_doc_ids(resolved_seeds)
        graph_doc_ids = [g["doc_id"] for g in graph_docs]
        graph_doc_meta = {g["doc_id"]: g for g in graph_docs}
        graph_hits = self._fetch_chunks_by_doc_ids(
            graph_doc_ids, qvec, limit=max(top_k * 2, 8), doc_type=doc_type
        )

        # Reciprocal Rank Fusion (RRF, k=60)
        k_rrf = 60.0
        fused: dict[int, dict[str, Any]] = {}

        for rank, item in enumerate(vec_hits, start=1):
            cid = item["chunk_id"]
            fused[cid] = {
                **item,
                "rrf_score": 1.0 / (k_rrf + rank),
                "retrieval_channels": ["pgvector"],
                "graph_anchors": [],
            }

        for rank, item in enumerate(graph_hits, start=1):
            cid = item["chunk_id"]
            gmeta = graph_doc_meta.get(item["doc_id"], {})
            # Slight graph boost for directly anchored ontology SOPs
            graph_score = 1.2 / (k_rrf + rank)
            if cid in fused:
                fused[cid]["rrf_score"] += graph_score
                fused[cid]["retrieval_channels"].append("neo4j_ontology_graph")
                fused[cid]["graph_anchors"] = gmeta.get("matched_anchors", [])
            else:
                fused[cid] = {
                    **item,
                    "rrf_score": graph_score,
                    "retrieval_channels": ["neo4j_ontology_graph"],
                    "graph_anchors": gmeta.get("matched_anchors", []),
                }

        ranked = sorted(fused.values(), key=lambda x: x["rrf_score"], reverse=True)[:top_k]
        for r in ranked:
            r["rrf_score"] = round(r["rrf_score"], 5)

        return {
            "query": query,
            "seed_entities": resolved_seeds,
            "entity_resolution_notes": resolution_notes,
            "graph_expanded_docs": graph_docs,
            "results": ranked,
        }
