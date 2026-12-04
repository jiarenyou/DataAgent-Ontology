-- =====================================================================
-- DataAgent-Ontology (v2.0): Apache Flink SQL Real-Time Telemetry & SPC Job
-- Source : Redpanda (Kafka-compatible) Topic `factory.telemetry`
-- Sinks  : Kafka Topic `factory.alerts` + PostgreSQL JDBC Gold Tables
-- Rules  : Aligned with gold.dim_equipment_spec + v2.0 SPC CPK/Drift Monitoring
-- =====================================================================

-- 1. Kafka Source Table (Smartphone Factory UNS Telemetry Stream)
CREATE TABLE kafka_factory_telemetry (
    event_time   TIMESTAMP_LTZ(3),
    machine_id   STRING,
    line_id      STRING,
    param_name   STRING,
    param_value  DOUBLE,
    unit         STRING,
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka',
    'topic' = 'factory.telemetry',
    'properties.bootstrap.servers' = 'redpanda:9092',
    'properties.group.id' = 'flink-ontology-monitor',
    'scan.startup.mode' = 'latest-offset',
    'format' = 'json'
);

-- 2. Kafka Sink Table for Real-Time Threshold Breach Alerts
CREATE TABLE kafka_factory_alerts (
    event_time      TIMESTAMP_LTZ(3),
    machine_id      STRING,
    line_id         STRING,
    param_name      STRING,
    observed_value  DOUBLE,
    threshold_value DOUBLE,
    alarm_code      STRING,
    severity        STRING,
    spare_part_code STRING,
    source_doc_id   STRING
) WITH (
    'connector' = 'kafka',
    'topic' = 'factory.alerts',
    'properties.bootstrap.servers' = 'redpanda:9092',
    'format' = 'json'
);

-- 3. PostgreSQL JDBC Sink for 1-Minute Tumbling Window Aggregations
CREATE TABLE pg_iot_window_1m (
    window_start  TIMESTAMP(3),
    window_end    TIMESTAMP(3),
    machine_id    STRING,
    param_name    STRING,
    unit          STRING,
    sample_count  BIGINT,
    avg_val       DOUBLE,
    min_val       DOUBLE,
    max_val       DOUBLE,
    breach_count  BIGINT,
    PRIMARY KEY (window_start, machine_id, param_name) NOT ENFORCED
) WITH (
    'connector' = 'jdbc',
    'url' = 'jdbc:postgresql://postgres:5432/dataagent_ontology',
    'table-name' = 'gold.fact_iot_window_1m',
    'username' = 'dao_user',
    'password' = 'dao_password'
);

-- 4. Continuous Statement Set: 1-Minute Window Aggregation + Redline Alerting
EXECUTE STATEMENT SET
BEGIN
    INSERT INTO pg_iot_window_1m
    SELECT
        window_start,
        window_end,
        machine_id,
        param_name,
        MAX(unit)        AS unit,
        COUNT(*)         AS sample_count,
        AVG(param_value) AS avg_val,
        MIN(param_value) AS min_val,
        MAX(param_value) AS max_val,
        SUM(
            CASE
                WHEN (param_name = 'zone4_temp_c' AND (param_value > 253.0 OR param_value < 237.0))
                  OR (param_name = 'n2_oxygen_ppm' AND param_value > 800.0)
                  OR (param_name = 'nozzle_vacuum_kpa' AND param_value > -50.0)
                  OR (param_name = 'dispense_backpressure_mpa' AND (param_value > 0.43 OR param_value < 0.27))
                  OR (param_name = 'fct_static_current_ma' AND param_value > 850.0)
                THEN 1 ELSE 0
            END
        ) AS breach_count
    FROM TABLE(
        TUMBLE(TABLE kafka_factory_telemetry, DESCRIPTOR(event_time), INTERVAL '1' MINUTE)
    )
    GROUP BY window_start, window_end, machine_id, param_name;

    INSERT INTO kafka_factory_alerts
    SELECT
        event_time,
        machine_id,
        line_id,
        param_name,
        param_value AS observed_value,
        CASE
            WHEN param_name = 'zone4_temp_c' THEN 253.0
            WHEN param_name = 'n2_oxygen_ppm' THEN 800.0
            WHEN param_name = 'nozzle_vacuum_kpa' THEN -50.0
            WHEN param_name = 'dispense_backpressure_mpa' THEN 0.43
            WHEN param_name = 'fct_static_current_ma' THEN 850.0
        END AS threshold_value,
        CASE
            WHEN param_name IN ('zone4_temp_c', 'n2_oxygen_ppm') THEN 'ALM-TEMP-05'
            WHEN param_name = 'nozzle_vacuum_kpa' THEN 'ALM-VAC-03'
            WHEN param_name = 'dispense_backpressure_mpa' THEN 'ALM-DSP-04'
            WHEN param_name = 'fct_static_current_ma' THEN 'ALM-FCT-11'
        END AS alarm_code,
        'CRITICAL' AS severity,
        CASE
            WHEN param_name = 'zone4_temp_c' THEN 'SP-TC-K104'
            WHEN param_name = 'n2_oxygen_ppm' THEN 'SP-FLX-22'
            WHEN param_name = 'nozzle_vacuum_kpa' THEN 'CN040'
            WHEN param_name = 'dispense_backpressure_mpa' THEN 'SP-SEAL-P09'
            WHEN param_name = 'fct_static_current_ma' THEN 'SP-PIN-FCT88'
        END AS spare_part_code,
        CASE
            WHEN param_name IN ('zone4_temp_c', 'n2_oxygen_ppm') THEN 'MAN-RF-HELLER1913'
            WHEN param_name = 'nozzle_vacuum_kpa' THEN 'MAN-MNT-ASMPT-TX'
            WHEN param_name = 'dispense_backpressure_mpa' THEN 'MAN-DSP-NORDSON'
            WHEN param_name = 'fct_static_current_ma' THEN 'MAN-FCT-KEYSIGHT'
        END AS source_doc_id
    FROM kafka_factory_telemetry
    WHERE (param_name = 'zone4_temp_c' AND (param_value > 253.0 OR param_value < 237.0))
       OR (param_name = 'n2_oxygen_ppm' AND param_value > 800.0)
       OR (param_name = 'nozzle_vacuum_kpa' AND param_value > -50.0)
       OR (param_name = 'dispense_backpressure_mpa' AND (param_value > 0.43 OR param_value < 0.27))
       OR (param_name = 'fct_static_current_ma' AND param_value > 850.0);
END;
