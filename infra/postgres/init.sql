-- =====================================================================
-- DataAgent-Ontology: PostgreSQL (pgvector) Medallion + Audit Bootstrap
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS vector;

-- Medallion layers for smartphone manufacturing data
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

-- Audit & Evaluation traces (used across Phase 1 - Phase 3)
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS audit.interaction_trace (
    trace_id          BIGSERIAL PRIMARY KEY,
    session_id        TEXT NOT NULL,
    question          TEXT NOT NULL,
    agent_mode        TEXT NOT NULL,  -- 'ontology' | 'baseline_text2sql' | 'baseline_rag'
    tool_calls_json   JSONB DEFAULT '[]'::jsonb,
    final_answer      TEXT,
    latency_ms        INTEGER,
    human_feedback    TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
