"""Three-Way Hybrid GraphRAG Store (v2.0):
1. pgvector dense semantic recall
2. PostgreSQL lexical exact/keyword recall (tsvector + industrial code matching)
3. Dynamic Ontology entity-linking + bounded 1-2 hop Neo4j graph expansion
Fused via Weighted RRF (k=60) + deterministic cross-signal Reranker + grounded citation tags.
"""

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
    r"FIX-[A-Z0-9-]+|MNT\d+-NOZ\d+|SP-[A-Z0-9-]+|CN\d{3}|MSL-\d|"
    r"ECN-\d+-\d+|SOP-[A-Z]+-\d+|MAN-[A-Z0-9-]+|DS-[A-Z0-9-]+|LOG-[A-Z0-9-]+|RPT-[A-Z0-9-]+)\b",
    re.IGNORECASE,
)

# Domain phrase hints for dynamic Chinese/alias entity linking when user omits raw IDs
_CHINESE_ALIAS_HINTS: tuple[str, ...] = (
    "回流焊",
    "贴片机",
    "印刷机",
    "点胶机",
    "功能测试",
    "恒泰微电子",
    "芯源半导体",
    "华瑞微电",
    "虚焊",
    "抛料",
    "连锡",
    "过流",
)


def extract_lexical_tokens(query: str) -> list[str]:
    """Extract high-signal technical codes and keywords for exact lexical matching."""
    codes = [m.upper() for m in _ENTITY_TOKEN_RE.findall(query)]
    alnum = [
        t for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}|\d+(?:\.\d+)?\s*(?:mA|ppm|kPa|°C|mAh|h)", query)
        if t.upper() not in codes
    ]
    cjk_hints = [h for h in _CHINESE_ALIAS_HINTS if h in query]
    return list(dict.fromkeys(codes + alnum + cjk_hints))[:12]


def rerank_fused_chunks(
    fused_items: list[dict[str, Any]],
    lexical_tokens: list[str],
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Deterministic cross-signal reranker: RRF + multi-channel consensus + exact token hit + citation tag."""
    scored: list[dict[str, Any]] = []
    upper_tokens = [t.upper() for t in lexical_tokens if len(t) >= 2]

    for item in fused_items:
        channels = item.get("retrieval_channels") or []
        content_upper = f"{item.get('doc_id', '')} {item.get('section_title', '')} {item.get('content', '')}".upper()
        exact_hits = sum(1 for tok in upper_tokens if tok in content_upper)
        token_bonus = min(exact_hits * 0.004, 0.016)
        consensus_bonus = 0.006 * max(len(channels) - 1, 0)
        final_score = float(item.get("rrf_score", 0.0)) + token_bonus + consensus_bonus

        enriched = dict(item)
        enriched["exact_token_hits"] = exact_hits
        enriched["rerank_score"] = round(final_score, 5)
        enriched["rrf_score"] = round(float(item.get("rrf_score", 0.0)), 5)
        sec = (item.get("section_title") or "正文").strip()
        enriched["citation_tag"] = f"[{item.get('doc_id', 'DOC')} § {sec}]"
        scored.append(enriched)

    scored.sort(key=lambda x: (x["rerank_score"], x["rrf_score"]), reverse=True)
    return scored[:top_k]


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

    def lexical_search(
        self,
        query: str,
        top_k: int = 8,
        doc_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Channel 2: PostgreSQL exact/keyword lexical recall (industrial codes + keyword ILIKE)."""
        tokens = extract_lexical_tokens(query)
        if not tokens:
            return []

        like_clauses: list[str] = []
        score_parts: list[str] = []
        params: list[Any] = []
        for tok in tokens[:8]:
            pat = f"%{tok}%"
            like_clauses.append("(content ILIKE %s OR doc_title ILIKE %s OR doc_id ILIKE %s)")
            params.extend([pat, pat, pat])
            score_parts.append(
                "(CASE WHEN doc_id ILIKE %s THEN 3.0 WHEN content ILIKE %s THEN 1.5 ELSE 0.0 END)"
            )
            params.extend([pat, pat])

        type_clause = "AND doc_type = %s" if doc_type else ""
        if doc_type:
            params.append(doc_type.strip().upper())
        params.append(top_k)

        score_expr = " + ".join(score_parts)
        match_expr = " OR ".join(like_clauses)
        try:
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
                            ROUND(({score_expr})::numeric, 4)::float AS lexical_score
                        FROM gold.sop_chunks
                        WHERE ({match_expr})
                        {type_clause}
                        ORDER BY lexical_score DESC, chunk_id ASC
                        LIMIT %s
                        """,
                        params,
                    )
                    return [dict(r) for r in cur.fetchall()]
        except Exception:  # noqa: BLE001
            return []

    def _dynamic_entity_link(self, query: str, entity_id: str | None) -> tuple[list[str], list[str]]:
        """Resolve explicit IDs, legacy aliases, and Chinese equipment/defect hints into golden anchors."""
        raw_seeds = list(_ENTITY_TOKEN_RE.findall(query))
        if entity_id:
            raw_seeds.append(entity_id.strip())

        resolved_seeds: list[str] = []
        resolution_notes: list[str] = []
        for token in dict.fromkeys(raw_seeds):
            golden, src = self.pg.resolve_part_id(token)
            if golden not in resolved_seeds:
                resolved_seeds.append(golden)
            if golden != token.upper():
                resolution_notes.append(f"Resolved legacy code '{token}' -> '{golden}' ({src})")
            elif token.upper() not in resolved_seeds:
                resolved_seeds.append(token.upper())

        for hint in _CHINESE_ALIAS_HINTS:
            if hint in query:
                try:
                    found = self.pg.resolve_entity(hint)
                    if isinstance(found, dict):
                        matched = found.get("matched_entities") or {}
                        for m in (matched.get("machines") or [])[:2]:
                            mid = m.get("machine_id")
                            if mid and mid not in resolved_seeds:
                                resolved_seeds.append(mid)
                                resolution_notes.append(f"Dynamic Chinese link '{hint}' -> '{mid}'")
                        for fm in (matched.get("failure_modes") or [])[:2]:
                            fmid = fm.get("failure_mode_id")
                            if fmid and fmid not in resolved_seeds:
                                resolved_seeds.append(fmid)
                                resolution_notes.append(f"Dynamic Chinese link '{hint}' -> '{fmid}'")
                except Exception:  # noqa: BLE001
                    pass

        return resolved_seeds, resolution_notes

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
        """3-Way Hybrid GraphRAG: pgvector + PG lexical + Neo4j 2-hop graph fused via RRF + Rerank."""
        qvec = self._embed_query(query)
        lexical_tokens = extract_lexical_tokens(query)
        resolved_seeds, resolution_notes = self._dynamic_entity_link(query, entity_id)

        # Channel 1: Dense Vector Recall (strictly 1 embedding API call per hybrid search!)
        vec_hits = self.vector_search(query, top_k=max(top_k * 2, 8), qvec=qvec, doc_type=doc_type)

        # Channel 2: Exact/Keyword Lexical Recall (spare parts, alarm codes, ECNs, thresholds)
        lex_hits = self.lexical_search(query, top_k=max(top_k * 2, 8), doc_type=doc_type)

        # Channel 3: Dynamic Ontology Graph 2-Hop Recall
        graph_docs = self._graph_expand_doc_ids(resolved_seeds)
        graph_doc_ids = [g["doc_id"] for g in graph_docs]
        graph_doc_meta = {g["doc_id"]: g for g in graph_docs}
        graph_hits = self._fetch_chunks_by_doc_ids(
            graph_doc_ids, qvec, limit=max(top_k * 2, 8), doc_type=doc_type
        )

        # 3-Way Weighted Reciprocal Rank Fusion (RRF, k=60)
        k_rrf = 60.0
        fused: dict[int, dict[str, Any]] = {}

        def _merge(hits: list[dict[str, Any]], channel: str, weight: float, is_graph: bool = False) -> None:
            for rank, item in enumerate(hits, start=1):
                cid = item["chunk_id"]
                score = weight / (k_rrf + rank)
                gmeta = graph_doc_meta.get(item["doc_id"], {}) if is_graph else {}
                if cid in fused:
                    fused[cid]["rrf_score"] += score
                    if channel not in fused[cid]["retrieval_channels"]:
                        fused[cid]["retrieval_channels"].append(channel)
                    if is_graph:
                        fused[cid]["graph_anchors"] = gmeta.get("matched_anchors", [])
                else:
                    fused[cid] = {
                        **item,
                        "rrf_score": score,
                        "retrieval_channels": [channel],
                        "graph_anchors": gmeta.get("matched_anchors", []) if is_graph else [],
                    }

        _merge(vec_hits, "pgvector", 1.0)
        _merge(lex_hits, "pg_lexical", 1.15)
        _merge(graph_hits, "neo4j_ontology_graph", 1.25, is_graph=True)

        ranked = rerank_fused_chunks(list(fused.values()), lexical_tokens=lexical_tokens, top_k=top_k)

        return {
            "query": query,
            "retrieval_mode": "3way_hybrid_graphrag_rerank",
            "lexical_tokens": lexical_tokens,
            "seed_entities": resolved_seeds,
            "entity_resolution_notes": resolution_notes,
            "graph_expanded_docs": graph_docs,
            "results": ranked,
        }
