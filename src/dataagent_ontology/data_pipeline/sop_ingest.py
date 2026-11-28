"""Multi-format Industrial Knowledge Ingestion Engine (v1.1):
Ingests Markdown (.md), plain text (.txt), and PDF (.pdf via pypdf) from BOTH
data/sops/ and data/knowledge/** into PostgreSQL (pgvector) + Neo4j Ontology,
and populates structured gold.dim_equipment_spec for Agent & v1.2 Flink rules.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg
import yaml
from neo4j import GraphDatabase
from openai import OpenAI
from pypdf import PdfReader

from dataagent_ontology.config import Settings
from dataagent_ontology.data_pipeline.knowledge_corpus import (
    EQUIPMENT_SPEC_ROWS,
    KNOWLEDGE_DIR,
    write_knowledge_corpus,
)
from dataagent_ontology.data_pipeline.sop_corpus import SOPS_DIR, write_sop_corpus

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_HEADING_RE = re.compile(r"(?m)^##\s+(.+)$")

_MACHINE_RE = re.compile(r"\b(?:SMT|FATP)-L\d+-[A-Z0-9]+\b")
_ALARM_RE = re.compile(r"\bALM-[A-Z]+-\d+\b")
_FM_RE = re.compile(r"\bFM-[A-Z0-9-]+\b")
_PART_RE = re.compile(r"\b(?:MAT|PCBA|PHONE|MOD)-[A-Z0-9-]+\b")


def _infer_doc_type_from_path(path: Path) -> str:
    parts = {p.lower() for p in path.parts}
    if "manuals" in parts:
        return "EQUIPMENT_MANUAL"
    if "datasheets" in parts:
        return "COMPONENT_DATASHEET"
    if "shift_logs" in parts:
        return "SHIFT_LOG_8D"
    return "MAINTENANCE_SOP"


def _extract_kv_header_and_entities(text: str, path: Path) -> dict[str, Any]:
    """Parse optional KEY: VALUE header lines from .txt/.pdf and auto-extract Ontology anchors."""
    kv: dict[str, str] = {}
    for line in text.splitlines()[:12]:
        if ":" in line:
            k, v = line.split(":", 1)
            ku = k.strip().upper()
            if ku in ("DOC_ID", "TITLE", "DOC_TYPE", "LINKED_MACHINES", "LINKED_PARTS", "LINKED_ALARMS", "LINKED_FAILURE_MODES"):
                kv[ku] = v.strip()

    def _split_list(val: str | None) -> list[str]:
        if not val:
            return []
        return [x.strip() for x in val.split(",") if x.strip()]

    machines = sorted(set(_split_list(kv.get("LINKED_MACHINES")) + _MACHINE_RE.findall(text)))
    parts = sorted(set(_split_list(kv.get("LINKED_PARTS")) + _PART_RE.findall(text)))
    alarms = sorted(set(_split_list(kv.get("LINKED_ALARMS")) + _ALARM_RE.findall(text)))
    fms = sorted(set(_split_list(kv.get("LINKED_FAILURE_MODES")) + _FM_RE.findall(text)))

    return {
        "doc_id": kv.get("DOC_ID", path.stem.upper()),
        "title": kv.get("TITLE", path.stem),
        "doc_type": kv.get("DOC_TYPE", _infer_doc_type_from_path(path)),
        "version": "1.0",
        "summary": text.strip().replace("\n", " ")[:180],
        "source_format": path.suffix.lstrip(".").lower(),
        "linked_machines": machines,
        "linked_parts": parts,
        "linked_alarms": alarms,
        "linked_failure_modes": fms,
    }


def _chunk_plain_text(doc_id: str, title: str, text: str, max_chars: int = 900) -> list[dict[str, Any]]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    chunks: list[dict[str, Any]] = []
    buf = ""
    idx = 0
    for para in paragraphs:
        if buf and len(buf) + len(para) > max_chars:
            chunks.append(
                {"chunk_index": idx, "section_title": f"{title} (Part {idx + 1})", "content": f"[{doc_id} | {title}]\n{buf}"}
            )
            idx += 1
            buf = para
        else:
            buf = f"{buf}\n\n{para}".strip()
    if buf:
        chunks.append(
            {"chunk_index": idx, "section_title": f"{title} (Part {idx + 1})" if idx > 0 else title, "content": f"[{doc_id} | {title}]\n{buf}"}
        )
    return chunks


def _parse_document(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
        meta = _extract_kv_header_and_entities(text, path)
        return meta, _chunk_plain_text(meta["doc_id"], meta["title"], text)

    raw = path.read_text(encoding="utf-8").strip()
    if suffix == ".md":
        m = _FRONTMATTER_RE.match(raw)
        if m:
            meta = yaml.safe_load(m.group(1))
            meta["source_format"] = "md"
            body = m.group(2).strip()
            headings = list(_HEADING_RE.finditer(body))
            chunks: list[dict[str, Any]] = []
            if not headings:
                chunks.append(
                    {
                        "chunk_index": 0,
                        "section_title": meta["title"],
                        "content": f"[{meta['doc_id']} | {meta['title']}]\n{body}",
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

    # Fallback for .txt or frontmatter-free .md dropped by user
    meta = _extract_kv_header_and_entities(raw, path)
    return meta, _chunk_plain_text(meta["doc_id"], meta["title"], raw)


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


def run_sop_ingest(
    settings: Settings,
    sops_dir: Path = SOPS_DIR,
    knowledge_dir: Path = KNOWLEDGE_DIR,
    materialize: bool = True,
) -> dict[str, Any]:
    """Ingest all .md/.txt/.pdf knowledge docs + equipment specs into PG (pgvector) and Neo4j."""
    if materialize or not sops_dir.exists() or not list(sops_dir.glob("*.md")):
        write_sop_corpus(sops_dir)
    if materialize or not knowledge_dir.exists():
        write_knowledge_corpus(knowledge_dir)

    allowed_ext = {".md", ".txt", ".pdf"}
    doc_files: list[Path] = []
    for root_dir in (sops_dir, knowledge_dir):
        if root_dir.exists():
            for p in sorted(root_dir.rglob("*")):
                if p.is_file() and not p.name.startswith("._") and p.suffix.lower() in allowed_ext:
                    doc_files.append(p)

    docs: list[dict[str, Any]] = []
    all_chunks: list[dict[str, Any]] = []
    format_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}

    for path in doc_files:
        meta, chunks = _parse_document(path)
        docs.append(meta)
        fmt = meta.get("source_format", path.suffix.lstrip(".").lower())
        format_counts[fmt] = format_counts.get(fmt, 0) + 1
        dtype = meta["doc_type"]
        type_counts[dtype] = type_counts.get(dtype, 0) + 1

        for ch in chunks:
            all_chunks.append(
                {
                    "doc_id": meta["doc_id"],
                    "doc_title": meta["title"],
                    "doc_type": meta["doc_type"],
                    "source_format": fmt,
                    "chunk_index": ch["chunk_index"],
                    "section_title": ch["section_title"],
                    "content": ch["content"],
                    "linked_failure_modes": meta.get("linked_failure_modes", []),
                    "linked_machines": meta.get("linked_machines", []),
                    "linked_parts": meta.get("linked_parts", []),
                    "linked_alarms": meta.get("linked_alarms", []),
                }
            )

    embed_client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=60.0,
    )
    embeddings = _embed_texts(embed_client, settings, [c["content"] for c in all_chunks])
    for ch, vec in zip(all_chunks, embeddings, strict=True):
        ch["embedding_literal"] = _format_pgvector(vec)

    # 1. Load into PostgreSQL Gold + pgvector + Structured Equipment Specs
    dim = settings.embedding_dimensions
    pg_ddl = f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    DROP TABLE IF EXISTS gold.sop_chunks CASCADE;
    DROP TABLE IF EXISTS gold.dim_sop_document CASCADE;
    DROP TABLE IF EXISTS gold.dim_equipment_spec CASCADE;

    CREATE TABLE gold.dim_sop_document (
        doc_id               TEXT PRIMARY KEY,
        title                TEXT NOT NULL,
        doc_type             TEXT NOT NULL,
        version              TEXT NOT NULL,
        source_format        TEXT NOT NULL DEFAULT 'md',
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
        source_format        TEXT NOT NULL DEFAULT 'md',
        chunk_index          INTEGER NOT NULL,
        section_title        TEXT NOT NULL,
        content              TEXT NOT NULL,
        linked_failure_modes TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_machines      TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_parts         TEXT[] DEFAULT ARRAY[]::TEXT[],
        linked_alarms        TEXT[] DEFAULT ARRAY[]::TEXT[],
        embedding            vector({dim}) NOT NULL
    );

    CREATE TABLE gold.dim_equipment_spec (
        spec_id         TEXT PRIMARY KEY,
        machine_id      TEXT NOT NULL,
        param_name      TEXT NOT NULL,
        display_name    TEXT NOT NULL,
        unit            TEXT NOT NULL,
        normal_min      DOUBLE PRECISION,
        normal_max      DOUBLE PRECISION,
        alarm_low       DOUBLE PRECISION,
        alarm_high      DOUBLE PRECISION,
        alarm_code      TEXT,
        spare_part_code TEXT,
        spare_part_name TEXT,
        source_doc_id   TEXT NOT NULL
    );
    """

    with psycopg.connect(settings.postgres_dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(pg_ddl)
            for d in docs:
                cur.execute(
                    """
                    INSERT INTO gold.dim_sop_document
                        (doc_id, title, doc_type, version, source_format, summary,
                         linked_failure_modes, linked_machines, linked_parts, linked_alarms)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        d["doc_id"],
                        d["title"],
                        d["doc_type"],
                        str(d.get("version", "1.0")),
                        d.get("source_format", "md"),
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
                        (doc_id, doc_title, doc_type, source_format, chunk_index, section_title, content,
                         linked_failure_modes, linked_machines, linked_parts, linked_alarms, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                    """,
                    (
                        ch["doc_id"],
                        ch["doc_title"],
                        ch["doc_type"],
                        ch["source_format"],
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
            for sp in EQUIPMENT_SPEC_ROWS:
                cur.execute(
                    """
                    INSERT INTO gold.dim_equipment_spec
                        (spec_id, machine_id, param_name, display_name, unit,
                         normal_min, normal_max, alarm_low, alarm_high,
                         alarm_code, spare_part_code, spare_part_name, source_doc_id)
                    VALUES (%(spec_id)s, %(machine_id)s, %(param_name)s, %(display_name)s, %(unit)s,
                            %(normal_min)s, %(normal_max)s, %(alarm_low)s, %(alarm_high)s,
                            %(alarm_code)s, %(spare_part_code)s, %(spare_part_name)s, %(source_doc_id)s)
                    """,
                    sp,
                )
        conn.commit()

    # 2. Sync all SOPDocument nodes & Ontology anchor edges into Neo4j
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
                SET d.title         = row.title,
                    d.doc_type      = row.doc_type,
                    d.version       = row.version,
                    d.source_format = row.source_format,
                    d.summary       = row.summary
                """,
                rows=[
                    {
                        "doc_id": d["doc_id"],
                        "title": d["title"],
                        "doc_type": d["doc_type"],
                        "version": str(d.get("version", "1.0")),
                        "source_format": d.get("source_format", "md"),
                        "summary": d["summary"],
                    }
                    for d in docs
                ],
            )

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
        "equipment_specs": len(EQUIPMENT_SPEC_ROWS),
        "embedding_dim": dim,
        "formats": format_counts,
        "doc_types": type_counts,
        "neo4j": neo_sop_counts,
    }
