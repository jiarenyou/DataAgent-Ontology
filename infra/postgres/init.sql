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
    agent_mode        TEXT NOT NULL,  -- 'ontology' | 'baseline_text2sql' | 'baseline_vector_rag'
    tool_calls_json   JSONB DEFAULT '[]'::jsonb,
    final_answer      TEXT,
    latency_ms        INTEGER,
    human_feedback    TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Phase 3: Human-in-the-loop Kinetic Action Proposals & Operational Write-back Tables
CREATE TABLE IF NOT EXISTS audit.action_proposals (
    proposal_id       TEXT PRIMARY KEY,
    action_name       TEXT NOT NULL,
    target_object     TEXT NOT NULL,
    target_id         TEXT NOT NULL,
    status            TEXT NOT NULL,  -- 'PENDING_CONFIRMATION' | 'EXECUTED' | 'REJECTED'
    payload_json      JSONB NOT NULL,
    impact_summary    JSONB DEFAULT '{}'::jsonb,
    requested_by      TEXT NOT NULL DEFAULT 'ontology_agent',
    reviewed_by       TEXT,
    review_note       TEXT,
    execution_result  JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS gold.ops_maintenance_tickets (
    ticket_id                 TEXT PRIMARY KEY,
    proposal_id               TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    machine_id                TEXT NOT NULL,
    alarm_code                TEXT NOT NULL,
    suspected_failure_mode_id TEXT NOT NULL,
    priority                  TEXT NOT NULL,
    suggested_steps           JSONB NOT NULL,
    status                    TEXT NOT NULL DEFAULT 'OPEN',
    approved_by               TEXT NOT NULL,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.ops_lot_quarantines (
    quarantine_id           TEXT PRIMARY KEY,
    proposal_id             TEXT NOT NULL REFERENCES audit.action_proposals(proposal_id),
    lot_id                  TEXT NOT NULL,
    previous_iqc_status     TEXT NOT NULL,
    reason                  TEXT NOT NULL,
    impacted_work_order_ids TEXT[] DEFAULT ARRAY[]::TEXT[],
    approved_by             TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
