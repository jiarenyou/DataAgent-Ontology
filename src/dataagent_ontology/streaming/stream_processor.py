"""Kafka Stream Consumer, 1-Min Window Aggregator, OEM Redline Alerter, and Live Neo4j Ontology Bridge."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from kafka import KafkaConsumer, KafkaProducer
from neo4j import GraphDatabase
from psycopg.rows import dict_row

from dataagent_ontology.config import Settings
from dataagent_ontology.streaming.iot_producer import ensure_kafka_topics, publish_telemetry
from dataagent_ontology.streaming.spc_engine import evaluate_spc_window

STREAMING_TABLES_DDL = """
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS gold;

CREATE TABLE IF NOT EXISTS bronze.raw_iot_telemetry (
    telemetry_id    BIGSERIAL PRIMARY KEY,
    event_time      TIMESTAMPTZ NOT NULL,
    machine_id      TEXT NOT NULL,
    line_id         TEXT NOT NULL,
    param_name      TEXT NOT NULL,
    param_value     DOUBLE PRECISION NOT NULL,
    unit            TEXT NOT NULL,
    kafka_partition INTEGER,
    kafka_offset    BIGINT,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.fact_iot_window_1m (
    window_start  TIMESTAMPTZ NOT NULL,
    window_end    TIMESTAMPTZ NOT NULL,
    machine_id    TEXT NOT NULL,
    param_name    TEXT NOT NULL,
    unit          TEXT NOT NULL,
    sample_count  INTEGER NOT NULL,
    avg_val       DOUBLE PRECISION NOT NULL,
    min_val       DOUBLE PRECISION NOT NULL,
    max_val       DOUBLE PRECISION NOT NULL,
    breach_count  INTEGER NOT NULL DEFAULT 0,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (window_start, machine_id, param_name)
);

CREATE TABLE IF NOT EXISTS gold.fact_realtime_alerts (
    alert_id        TEXT PRIMARY KEY,
    event_time      TIMESTAMPTZ NOT NULL,
    machine_id      TEXT NOT NULL,
    line_id         TEXT NOT NULL,
    param_name      TEXT NOT NULL,
    observed_value  DOUBLE PRECISION NOT NULL,
    threshold_value DOUBLE PRECISION NOT NULL,
    unit            TEXT NOT NULL,
    alarm_code      TEXT NOT NULL,
    severity        TEXT NOT NULL DEFAULT 'CRITICAL',
    spare_part_code TEXT,
    source_doc_id   TEXT,
    status          TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.fact_spc_events (
    spc_event_id    TEXT PRIMARY KEY,
    detected_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    machine_id      TEXT NOT NULL,
    line_id         TEXT NOT NULL,
    param_name      TEXT NOT NULL,
    sample_count    INTEGER NOT NULL,
    mean_val        DOUBLE PRECISION NOT NULL,
    std_val         DOUBLE PRECISION NOT NULL,
    cpk             DOUBLE PRECISION,
    spc_status      TEXT NOT NULL,
    violated_rules  JSONB NOT NULL,
    triggered_case  BOOLEAN NOT NULL DEFAULT FALSE
);
"""


def ensure_streaming_tables(settings: Settings) -> None:
    with psycopg.connect(settings.postgres_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(STREAMING_TABLES_DDL)


def _load_spec_rules(conn: psycopg.Connection) -> dict[tuple[str, str], dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT machine_id, param_name, unit, alarm_low, alarm_high,
                   alarm_code, spare_part_code, source_doc_id
            FROM gold.dim_equipment_spec
            """
        )
        return {(r["machine_id"], r["param_name"]): dict(r) for r in cur.fetchall()}


def _check_breach(val: float, rule: dict[str, Any] | None) -> tuple[bool, float | None]:
    if not rule:
        return False, None
    high = rule.get("alarm_high")
    low = rule.get("alarm_low")
    if high is not None and val > float(high):
        return True, float(high)
    if low is not None and val < float(low):
        return True, float(low)
    return False, None


def _floor_minute(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def process_kafka_telemetry(
    settings: Settings,
    neo4j_driver: Any | None = None,
    max_messages: int = 300,
    consumer_timeout_ms: int = 2500,
) -> dict[str, Any]:
    """Consume real Kafka telemetry from Redpanda, aggregate 1m windows, publish alerts, sync Neo4j."""
    ensure_kafka_topics(settings)
    ensure_streaming_tables(settings)

    consumer = KafkaConsumer(
        settings.kafka_telemetry_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id="dao-ontology-stream-processor",
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        consumer_timeout_ms=consumer_timeout_ms,
        value_deserializer=lambda b: json.loads(b.decode("utf-8")),
    )

    records: list[tuple[int, int, dict[str, Any]]] = []
    try:
        for msg in consumer:
            records.append((msg.partition, msg.offset, msg.value))
            if len(records) >= max_messages:
                break
    finally:
        consumer.close()

    if not records:
        return {
            "consumed_count": 0,
            "windows_upserted": 0,
            "alerts_triggered": 0,
            "alerts": [],
            "spc_drift_triggers": [],
        }

    alerts_out: list[dict[str, Any]] = []
    spc_triggers_out: list[dict[str, Any]] = []
    window_buckets: dict[tuple[datetime, str, str], dict[str, Any]] = defaultdict(
        lambda: {"vals": [], "breaches": 0, "unit": ""}
    )
    series_by_sensor: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    latest_machine_state: dict[str, dict[str, Any]] = {}

    with psycopg.connect(settings.postgres_dsn, autocommit=False) as conn:
        rules = _load_spec_rules(conn)
        with conn.cursor() as cur:
            for part, offset, ev in records:
                ts_raw = ev["event_time"]
                dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                mid = ev["machine_id"]
                lid = ev["line_id"]
                pname = ev["param_name"]
                pval = float(ev["param_value"])
                unit = ev["unit"]

                cur.execute(
                    """
                    INSERT INTO bronze.raw_iot_telemetry
                        (event_time, machine_id, line_id, param_name, param_value, unit, kafka_partition, kafka_offset)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (dt, mid, lid, pname, pval, unit, part, offset),
                )

                rule = rules.get((mid, pname))
                breached, threshold = _check_breach(pval, rule)

                w_start = _floor_minute(dt)
                b = window_buckets[(w_start, mid, pname)]
                b["vals"].append(pval)
                b["unit"] = unit
                if breached:
                    b["breaches"] += 1
                series_by_sensor[(mid, lid, pname)].append(pval)

                # Track latest live reading per machine for Neo4j Digital Twin update
                prev = latest_machine_state.get(mid, {"breached": False, "readings": {}})
                prev["readings"][pname] = f"{pval} {unit}"
                prev["updated_at"] = dt.isoformat(timespec="seconds")
                if breached:
                    prev["breached"] = True
                    prev["latest_alarm"] = rule["alarm_code"]
                latest_machine_state[mid] = prev

                if breached and rule:
                    alert = {
                        "alert_id": f"ALT-{uuid.uuid4().hex[:8].upper()}",
                        "event_time": dt.isoformat(timespec="seconds"),
                        "machine_id": mid,
                        "line_id": lid,
                        "param_name": pname,
                        "observed_value": pval,
                        "threshold_value": threshold,
                        "unit": unit,
                        "alarm_code": rule["alarm_code"],
                        "severity": "CRITICAL",
                        "spare_part_code": rule.get("spare_part_code"),
                        "source_doc_id": rule.get("source_doc_id"),
                    }
                    cur.execute(
                        """
                        INSERT INTO gold.fact_realtime_alerts
                            (alert_id, event_time, machine_id, line_id, param_name, observed_value,
                             threshold_value, unit, alarm_code, severity, spare_part_code, source_doc_id, status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ACTIVE')
                        """,
                        (
                            alert["alert_id"],
                            dt,
                            mid,
                            lid,
                            pname,
                            pval,
                            threshold,
                            unit,
                            alert["alarm_code"],
                            alert["severity"],
                            alert["spare_part_code"],
                            alert["source_doc_id"],
                        ),
                    )
                    alerts_out.append(alert)

            # Upsert 1-minute tumbling window aggregations
            for (w_start, mid, pname), b in window_buckets.items():
                vals = b["vals"]
                w_end = w_start + timedelta(minutes=1)
                cur.execute(
                    """
                    INSERT INTO gold.fact_iot_window_1m
                        (window_start, window_end, machine_id, param_name, unit,
                         sample_count, avg_val, min_val, max_val, breach_count, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (window_start, machine_id, param_name) DO UPDATE SET
                        sample_count = gold.fact_iot_window_1m.sample_count + EXCLUDED.sample_count,
                        avg_val      = ROUND(((gold.fact_iot_window_1m.avg_val * gold.fact_iot_window_1m.sample_count + EXCLUDED.avg_val * EXCLUDED.sample_count)
                                       / (gold.fact_iot_window_1m.sample_count + EXCLUDED.sample_count))::numeric, 2)::float,
                        min_val      = LEAST(gold.fact_iot_window_1m.min_val, EXCLUDED.min_val),
                        max_val      = GREATEST(gold.fact_iot_window_1m.max_val, EXCLUDED.max_val),
                        breach_count = gold.fact_iot_window_1m.breach_count + EXCLUDED.breach_count,
                        updated_at   = NOW()
                    """,
                    (
                        w_start,
                        w_end,
                        mid,
                        pname,
                        b["unit"],
                        len(vals),
                        round(sum(vals) / len(vals), 2),
                        min(vals),
                        max(vals),
                        b["breaches"],
                    ),
                )

            # Evaluate stateful SPC (CPK + Nelson Rules 1-3) per sensor series
            for (mid, lid, pname), series_vals in series_by_sensor.items():
                rule = rules.get((mid, pname))
                if not rule or len(series_vals) < 4:
                    continue
                usl = float(rule["alarm_high"]) if rule.get("alarm_high") is not None else None
                lsl = float(rule["alarm_low"]) if rule.get("alarm_low") is not None else None
                spc = evaluate_spc_window(series_vals, usl=usl, lsl=lsl)
                if spc.get("should_trigger_warroom"):
                    spc_event_id = f"SPC-{uuid.uuid4().hex[:8].upper()}"
                    cur.execute(
                        """
                        INSERT INTO gold.fact_spc_events
                            (spc_event_id, machine_id, line_id, param_name, sample_count,
                             mean_val, std_val, cpk, spc_status, violated_rules, triggered_case)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, TRUE)
                        """,
                        (
                            spc_event_id,
                            mid,
                            lid,
                            pname,
                            spc["sample_count"],
                            spc["mean"],
                            spc["std"],
                            spc["cpk"],
                            spc["spc_status"],
                            json.dumps(spc["violated_rules"], ensure_ascii=False),
                        ),
                    )
                    spc_triggers_out.append(
                        {
                            "spc_event_id": spc_event_id,
                            "machine_id": mid,
                            "line_id": lid,
                            "param_name": pname,
                            **spc,
                        }
                    )
        conn.commit()

    # Publish triggered alerts to Kafka topic `factory.alerts`
    if alerts_out:
        alert_producer = KafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8"),
            request_timeout_ms=8000,
        )
        try:
            for al in alerts_out:
                alert_producer.send(settings.kafka_alerts_topic, key=al["machine_id"], value=al)
            alert_producer.flush(timeout=8)
        finally:
            alert_producer.close()

    # Live Ontology Digital Twin Bridge: update Neo4j Machine nodes in real time!
    owns_driver = neo4j_driver is None
    driver = neo4j_driver or GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    try:
        with driver.session() as session:
            for mid, info in latest_machine_state.items():
                readings_str = ", ".join(f"{k}={v}" for k, v in info["readings"].items())
                new_status = "ALARM" if info["breached"] else "ACTIVE"
                session.run(
                    """
                    MATCH (m:Machine {machine_id: $mid})
                    SET m.live_telemetry   = $readings,
                        m.live_updated_at  = $updated_at,
                        m.status           = $status,
                        m.live_alarm_code  = $alarm_code
                    """,
                    mid=mid,
                    readings=readings_str,
                    updated_at=info["updated_at"],
                    status=new_status,
                    alarm_code=info.get("latest_alarm"),
                )
    finally:
        if owns_driver:
            driver.close()

    return {
        "consumed_count": len(records),
        "windows_upserted": len(window_buckets),
        "alerts_triggered": len(alerts_out),
        "alerts_topic": settings.kafka_alerts_topic,
        "neo4j_machines_updated": sorted(latest_machine_state.keys()),
        "alerts": alerts_out[:10],
        "spc_drift_triggers": spc_triggers_out,
    }


def simulate_end_to_end_stream(
    settings: Settings,
    neo4j_driver: Any | None = None,
    fault_type: str = "reflow_overtemp",
    ticks: int = 5,
) -> dict[str, Any]:
    """One-click end-to-end streaming simulation: Produce -> Redpanda Kafka -> Window & Alert -> PG + Neo4j."""
    pub = publish_telemetry(settings, ticks=ticks, fault_type=fault_type, interval_sec=0.0)
    proc = process_kafka_telemetry(
        settings,
        neo4j_driver=neo4j_driver,
        max_messages=max(pub["published_count"] * 2, 100),
        consumer_timeout_ms=2000,
    )
    return {"produce": pub, "process": proc}
