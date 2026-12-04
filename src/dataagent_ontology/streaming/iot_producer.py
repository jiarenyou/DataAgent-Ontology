"""Smartphone Factory IoT Telemetry Producer publishing to Redpanda (Kafka-compatible)."""

from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone
from typing import Any

from kafka import KafkaAdminClient, KafkaProducer
from kafka.admin import NewTopic
from kafka.errors import TopicAlreadyExistsError

from dataagent_ontology.config import Settings

SENSORS: list[dict[str, Any]] = [
    {"machine_id": "SMT-L01-RF01", "line_id": "SMT-L01", "param_name": "zone4_temp_c", "unit": "°C", "base": 245.0, "jitter": 1.2},
    {"machine_id": "SMT-L01-RF01", "line_id": "SMT-L01", "param_name": "n2_oxygen_ppm", "unit": "ppm", "base": 420.0, "jitter": 35.0},
    {"machine_id": "SMT-L01-MNT01", "line_id": "SMT-L01", "param_name": "nozzle_vacuum_kpa", "unit": "kPa", "base": -74.0, "jitter": 2.5},
    {"machine_id": "SMT-L01-SPI01", "line_id": "SMT-L01", "param_name": "solder_paste_volume_pct", "unit": "%", "base": 100.0, "jitter": 4.0},
    {"machine_id": "FATP-L01-DSP01", "line_id": "FATP-L01", "param_name": "dispense_backpressure_mpa", "unit": "MPa", "base": 0.35, "jitter": 0.01},
    {"machine_id": "FATP-L01-FCT01", "line_id": "FATP-L01", "param_name": "fct_static_current_ma", "unit": "mA", "base": 215.0, "jitter": 18.0},
]


def ensure_kafka_topics(settings: Settings) -> list[str]:
    """Ensure factory.telemetry and factory.alerts topics exist on Redpanda/Kafka."""
    admin = KafkaAdminClient(
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="dao-admin",
        request_timeout_ms=8000,
    )
    try:
        existing = set(admin.list_topics())
        wanted = [settings.kafka_telemetry_topic, settings.kafka_alerts_topic]
        to_create = [
            NewTopic(name=t, num_partitions=1, replication_factor=1)
            for t in wanted
            if t not in existing
        ]
        if to_create:
            try:
                admin.create_topics(new_topics=to_create, validate_only=False)
            except TopicAlreadyExistsError:
                pass
        return wanted
    finally:
        admin.close()


def generate_telemetry_events(ticks: int = 5, fault_type: str = "none") -> list[dict[str, Any]]:
    """Build realistic IoT telemetry events with optional fault injection scenario."""
    rng = random.Random()
    events: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)

    for tick in range(ticks):
        ts = now.isoformat(timespec="milliseconds")
        for s in SENSORS:
            val = round(s["base"] + rng.uniform(-s["jitter"], s["jitter"]), 2)

            if fault_type == "reflow_overtemp":
                if s["machine_id"] == "SMT-L01-RF01" and s["param_name"] == "zone4_temp_c":
                    val = round(251.0 + tick * 2.1 + rng.uniform(0.0, 0.8), 2)
                elif s["machine_id"] == "SMT-L01-RF01" and s["param_name"] == "n2_oxygen_ppm":
                    val = round(780.0 + tick * 42.0 + rng.uniform(0.0, 15.0), 1)
            elif fault_type == "reflow_spc_drift":
                # Subtle pre-redline SPC drift: climbs 246.2 -> 252.2C (stays below 253C hard redline!)
                # Triggers Nelson Rule 2 + Rule 3 + CPK < 1.20 before catastrophic scrap occurs.
                if s["machine_id"] == "SMT-L01-RF01" and s["param_name"] == "zone4_temp_c":
                    step = min(tick, 10)
                    val = round(246.2 + step * 0.68, 2)
            elif fault_type == "mounter_vacuum":
                if s["machine_id"] == "SMT-L01-MNT01" and s["param_name"] == "nozzle_vacuum_kpa":
                    val = round(-52.0 + tick * 3.4 + rng.uniform(0.0, 1.2), 2)
            elif fault_type == "fct_overcurrent":
                if s["machine_id"] == "FATP-L01-FCT01" and s["param_name"] == "fct_static_current_ma":
                    val = round(840.0 + tick * 32.0 + rng.uniform(0.0, 12.0), 1)

            events.append(
                {
                    "event_time": ts,
                    "machine_id": s["machine_id"],
                    "line_id": s["line_id"],
                    "param_name": s["param_name"],
                    "param_value": val,
                    "unit": s["unit"],
                    "scenario": fault_type,
                }
            )
    return events


def publish_telemetry(
    settings: Settings,
    ticks: int = 5,
    fault_type: str = "none",
    interval_sec: float = 0.0,
) -> dict[str, Any]:
    """Publish simulated telemetry JSON records to Kafka Topic factory.telemetry."""
    ensure_kafka_topics(settings)
    events = generate_telemetry_events(ticks=ticks, fault_type=fault_type)
    producer = KafkaProducer(
        bootstrap_servers=settings.kafka_bootstrap_servers,
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
        key_serializer=lambda k: k.encode("utf-8"),
        request_timeout_ms=8000,
    )
    try:
        for idx, ev in enumerate(events):
            producer.send(
                settings.kafka_telemetry_topic,
                key=ev["machine_id"],
                value=ev,
            )
            if interval_sec > 0 and (idx + 1) % len(SENSORS) == 0:
                time.sleep(interval_sec)
        producer.flush(timeout=10)
    finally:
        producer.close()

    return {
        "topic": settings.kafka_telemetry_topic,
        "fault_type": fault_type,
        "ticks": ticks,
        "published_count": len(events),
        "sample": events[-3:],
    }
