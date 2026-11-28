"""Ingest Markdown SOP documents into PostgreSQL (pgvector) and link them in Neo4j Ontology."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg
import yaml
from neo4j import GraphDatabase
from openai import OpenAI

from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.sop_corpus import SOPS_DIR, write_sop_corpus

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_HEADING_RE = re.compile(r"(?m)^##\s+(.+)$")


def _parse_sop_markdown(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw = path.read_text(encoding="utf-8").strip()
    m = _FRONTMATTER_RE.match(raw)
    if not m:
        raise ValueError(f"SOP file '{path}' is missing YAML frontmatter.")
    meta = yaml.safe_load(m.group(1))
    body = m.group(2).strip()

    # Split cleanly by level-2 Markdown headings (## ...)
    headings = list(_HEADING_RE.finditer(body))
    chunks: list[dict[str, Any]] = []
    if not headings:
        chunks.append(
            {
                "chunk_index": 0,
                "section_title": meta["title"],
                "content": body,
            }
        )
    else:
        for idx, h in enumerate(headings):
            start = h.start()
            end = headings[idx + 1].start() if idx + 1 < len(headings) else len(body)
            sec_title = h.group(1).strip()
            sec_body = body[start:end].strip()
            chunks.append(
                {
                    "chunk_index": idx,
                    "section_title": sec_title,
                    "content": f"[{meta['doc_id']} | {meta['title']}]\n{sec_body}",
                }
            )
    return meta, chunks


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def _embed_texts(client: OpenAI, settings: Settings, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    batch_size = 16
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        resp = client.embeddings.create(
            model=settings.embedding_model,
            input=batch,
            dimensions=settings.embedding_dimensions,
        )
        vectors.extend([item.embedding for item in resp.data])
    return vectors


def run_sop_ingest(settings: Settings, sops_dir: Path = SOPS_DIR, materialize: bool = True) -> dict[str, Any]:
    """Materialize (optional), chunk, embed via pgvector, and link SOPs into Neo4j."""
    if materialize or not sops_dir.exists() or not list(sops_dir.glob("*.md")):
        write_sop_corpus(sops_dir)

    md_files = [p for p in sorted(sops_dir.glob("*.md")) if not p.name.startswith("._")]
    docs: list[dict[str, Any]] = []
    all_chunks: list[dict[str, Any]] = []

    for path in md_files:
        meta, chunks = _parse_sop_markdown(path)
        docs.append(meta)
        for ch in chunks:
            all_chunks.append(
                {
                    "doc_id": meta["doc_id"],
                    "doc_title": meta["title"],
                    "doc_type": meta["doc_type"],
                    "chunk_index": ch["chunk_index"],
                    "section_title": ch["section_title"],
                    "content": ch["content"],
                    "linked_failure_modes": meta.get("linked_failure_modes", []),
                    "linked_machines": meta.get("linked_machines", []),
                    "linked_parts": meta.get("linked_parts", []),
                    "linked_alarms": meta.get("linked_alarms", []),
                }
            )

    # Generate embeddings via OpenAI-compatible embedding endpoint (Zhipu embedding-3)
    embed_client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=60.0,
    )
    embeddings = _embed_texts(embed_client, settings, [c["content"] for c in all_chunks])
    for ch, vec in zip(all_chunks, embeddings, strict=True):
        ch["embedding_literal"] = _format_pgvector(vec)

    # 1. Load into PostgreSQL Gold + pgvector
    dim = settings.embedding_dimensions
    pg_ddl = f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    DROP TABLE IF EXISTS gold.sop_chunks CASCADE;
    DROP TABLE IF EXISTS gold.dim_sop_document CASCADE;

    CREATE TABLE gold.dim_sop_document (
        doc_id               TEXT PRIMARY KEY,
        title                TEXT NOT NULL,
        doc_type             TEXT NOT NULL,
        version              TEXT NOT NULL,
        summary              TEXT NOT NULL,
        linked_failure_modes TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_machines      TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_parts         TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_alarms        TEXT[] DEFAULT ARRAY[]::TEXT[]
    );

    CREATE TABLE gold.sop_chunks (
        chunk_id             BIGSERIAL PRIMARY KEY,
        doc_id               TEXT NOT NULL REFERENCES gold.dim_sop_document(doc_id) ON DELETE CASCADE,
        doc_title            TEXT NOT NULL,
        doc_type             TEXT NOT NULL,
        chunk_index          INTEGER NOT NULL,
        section_title        TEXT NOT NULL,
        content              TEXT NOT NULL,
        linked_failure_modes TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_machines      TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_parts         TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_alarms        TEXT[] DEFAULT ARRAY[]::TEXT[],
        embedding            vector({dim}) NOT NULL
    );
    """

    with psycopg.connect(settings.postgres_dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(pg_ddl)
            for d in docs:
                cur.execute(
                    """
                    INSERT INTO gold.dim_sop_document
                        (doc_id, title, doc_type, version, summary,
                         linked_failure_modes, linked_machines, linked_parts, linked_alarms)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        d["doc_id"],
                        d["title"],
                        d["doc_type"],
                        str(d["version"]),
                        d["summary"],
                        d.get("linked_failure_modes", []),
                        d.get("linked_machines", []),
                        d.get("linked_parts", []),
                        d.get("linked_alarms", []),
                    ),
                )
            for ch in all_chunks:
                cur.execute(
                    """
                    INSERT INTO gold.sop_chunks
                        (doc_id, doc_title, doc_type, chunk_index, section_title, content,
                         linked_failure_modes, linked_machines, linked_parts, linked_alarms, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                    """,
                    (
                        ch["doc_id"],
                        ch["doc_title"],
                        ch["doc_type"],
                        ch["chunk_index"],
                        ch["section_title"],
                        ch["content"],
                        ch["linked_failure_modes"],
                        ch["linked_machines"],
                        ch["linked_parts"],
                        ch["linked_alarms"],
                        ch["embedding_literal"],
                    ),
                )
        conn.commit()

    # 2. Sync SOPDocument nodes & Ontology edges into Neo4j
    driver = GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    try:
        with driver.session() as session:
            session.run(
                "CREATE CONSTRAINT sop_doc_id_unique IF NOT EXISTS "
                "FOR (n:SOPDocument) REQUIRE n.doc_id IS UNIQUE"
            )
            session.run("MATCH (d:SOPDocument) DETACH DELETE d")

            session.run(
                """
                UNWIND $rows AS row
                MERGE (d:SOPDocument {doc_id: row.doc_id})
                SET d.title    = row.title,
                    d.doc_type = row.doc_type,
                    d.version  = row.version,
                    d.summary  = row.summary
                """,
                rows=[
                    {
                        "doc_id": d["doc_id"],
                        "title": d["title"],
                        "doc_type": d["doc_type"],
                        "version": str(d["version"]),
                        "summary": d["summary"],
                    }
                    for d in docs
                ],
            )

            # DOCUMENTED_BY: FailureMode -> SOPDocument
            fm_edges = [
                {"failure_mode_id": fm, "doc_id": d["doc_id"], "relevance": "PRIMARY"}
                for d in docs
                for fm in d.get("linked_failure_modes", [])
            ]
            session.run(
                """
                UNWIND $rows AS row
                MATCH (f:FailureMode {failure_mode_id: row.failure_mode_id})
                MATCH (d:SOPDocument {doc_id: row.doc_id})
                MERGE (f)-[r:DOCUMENTED_BY]->(d)
                SET r.relevance = row.relevance
                """,
                rows=fm_edges,
            )

            # SOP_FOR_MACHINE: SOPDocument -> Machine
            m_edges = [
                {"doc_id": d["doc_id"], "machine_id": mid, "scope": d["doc_type"]}
                for d in docs
                for mid in d.get("linked_machines", [])
            ]
            session.run(
                """
                UNWIND $rows AS row
                MATCH (d:SOPDocument {doc_id: row.doc_id})
                MATCH (m:Machine {machine_id: row.machine_id})
                MERGE (d)-[r:SOP_FOR_MACHINE]->(m)
                SET r.scope = row.scope
                """,
                rows=m_edges,
            )

            # GOVERNS_PART: SOPDocument -> Part
            p_edges = [
                {"doc_id": d["doc_id"], "part_id": pid, "scope": d["doc_type"]}
                for d in docs
                for pid in d.get("linked_parts", [])
            ]
            session.run(
                """
                UNWIND $rows AS row
                MATCH (d:SOPDocument {doc_id: row.doc_id})
                MATCH (p:Part {part_id: row.part_id})
                MERGE (d)-[r:GOVERNS_PART]->(p)
                SET r.scope = row.scope
                """,
                rows=p_edges,
            )

            neo_sop_counts = {
                "sop_nodes": session.run("MATCH (d:SOPDocument) RETURN count(d) AS c").single()["c"],
                "DOCUMENTED_BY": session.run("MATCH ()-[r:DOCUMENTED_BY]->() RETURN count(r) AS c").single()["c"],
                "SOP_FOR_MACHINE": session.run("MATCH ()-[r:SOP_FOR_MACHINE]->() RETURN count(r) AS c").single()["c"],
                "GOVERNS_PART": session.run("MATCH ()-[r:GOVERNS_PART]->() RETURN count(r) AS c").single()["c"],
            }
    finally:
        driver.close()

    return {
        "sop_files": len(docs),
        "chunks_indexed": len(all_chunks),
        "embedding_dim": dim,
        "neo4j": neo_sop_counts,
    }
