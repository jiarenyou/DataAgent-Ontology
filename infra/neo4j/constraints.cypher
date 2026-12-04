// =====================================================================
// DataAgent-Ontology: Neo4j 5 Community Constraints & Indexes
// Matches ontology/objects.yaml (7 Core Smartphone Manufacturing Objects)
// =====================================================================

CREATE CONSTRAINT production_line_id_unique IF NOT EXISTS
FOR (n:ProductionLine) REQUIRE n.line_id IS UNIQUE;

CREATE CONSTRAINT machine_id_unique IF NOT EXISTS
FOR (n:Machine) REQUIRE n.machine_id IS UNIQUE;

CREATE CONSTRAINT alarm_code_unique IF NOT EXISTS
FOR (n:AlarmCode) REQUIRE n.alarm_code IS UNIQUE;

CREATE CONSTRAINT failure_mode_id_unique IF NOT EXISTS
FOR (n:FailureMode) REQUIRE n.failure_mode_id IS UNIQUE;

CREATE CONSTRAINT part_id_unique IF NOT EXISTS
FOR (n:Part) REQUIRE n.part_id IS UNIQUE;

CREATE CONSTRAINT material_lot_id_unique IF NOT EXISTS
FOR (n:MaterialLot) REQUIRE n.lot_id IS UNIQUE;

CREATE CONSTRAINT work_order_id_unique IF NOT EXISTS
FOR (n:WorkOrder) REQUIRE n.work_order_id IS UNIQUE;

CREATE CONSTRAINT sop_doc_id_unique IF NOT EXISTS
FOR (n:SOPDocument) REQUIRE n.doc_id IS UNIQUE;

CREATE CONSTRAINT maintenance_ticket_id_unique IF NOT EXISTS
FOR (n:MaintenanceTicket) REQUIRE n.ticket_id IS UNIQUE;

CREATE CONSTRAINT fixture_slot_id_unique IF NOT EXISTS
FOR (n:FixtureSlot) REQUIRE n.fixture_id IS UNIQUE;

CREATE CONSTRAINT placement_head_id_unique IF NOT EXISTS
FOR (n:PlacementHead) REQUIRE n.head_id IS UNIQUE;

CREATE CONSTRAINT unit_sn_unique IF NOT EXISTS
FOR (n:UnitSN) REQUIRE n.unit_sn IS UNIQUE;

// Lookup indexes for high-frequency filtering during 2-3 hop traversals
CREATE INDEX part_level_idx IF NOT EXISTS FOR (p:Part) ON (p.part_level);
CREATE INDEX work_order_type_status_idx IF NOT EXISTS FOR (w:WorkOrder) ON (w.order_type, w.status);
CREATE INDEX material_lot_status_idx IF NOT EXISTS FOR (l:MaterialLot) ON (l.iqc_status);
CREATE INDEX machine_type_idx IF NOT EXISTS FOR (m:Machine) ON (m.machine_type);
CREATE INDEX sop_doc_type_idx IF NOT EXISTS FOR (d:SOPDocument) ON (d.doc_type);
CREATE INDEX fixture_slot_status_idx IF NOT EXISTS FOR (f:FixtureSlot) ON (f.status);
CREATE INDEX unit_sn_quality_idx IF NOT EXISTS FOR (u:UnitSN) ON (u.quality_status);
