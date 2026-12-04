"""Deterministic smartphone manufacturing synthetic dataset generator (SMT + FATP).

Intentionally embeds four real-world manufacturing pitfalls for EDD evaluation:
1. Entity Resolution conflict: legacy MES/workshop codes vs golden ERP part_ids.
2. Metric governance pitfalls: EVT/DVT trial orders, REWORK orders, and PLANNED_PM /
   PLANNED_CHANGEOVER downtime mixed into raw logs.
3. 3-level BOM propagation + approved 2nd-source substitute (MAT-IC-PM8550-ALT).
4. Forward & backward MaterialLot traceability (defective lot LOT-PM8550-2611B).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta


@dataclass
class SyntheticDataset:
    production_lines: list[dict] = field(default_factory=list)
    machines: list[dict] = field(default_factory=list)
    machine_part_maps: list[dict] = field(default_factory=list)
    fixture_slots: list[dict] = field(default_factory=list)
    placement_heads: list[dict] = field(default_factory=list)
    alarm_codes: list[dict] = field(default_factory=list)
    failure_modes: list[dict] = field(default_factory=list)
    alarm_failure_maps: list[dict] = field(default_factory=list)
    parts: list[dict] = field(default_factory=list)
    part_aliases: list[dict] = field(default_factory=list)
    bom_edges: list[dict] = field(default_factory=list)
    part_substitutes: list[dict] = field(default_factory=list)
    material_lots: list[dict] = field(default_factory=list)
    raw_work_orders: list[dict] = field(default_factory=list)
    raw_production_logs: list[dict] = field(default_factory=list)
    raw_equipment_events: list[dict] = field(default_factory=list)
    raw_lot_consumption: list[dict] = field(default_factory=list)
    # v2.0: intentionally empty at seed time — causal links are computed dynamically by 4M1E engine
    suspected_lot_causes: list[dict] = field(default_factory=list)
    raw_unit_sns: list[dict] = field(default_factory=list)
    raw_unit_process_events: list[dict] = field(default_factory=list)


def generate_smartphone_factory_data(seed: int = 20261128) -> SyntheticDataset:
    """Build a deterministic 14-day dataset (2026-11-14 .. 2026-11-27)."""
    rng = random.Random(seed)
    ds = SyntheticDataset()

    # ------------------------------------------------------------------
    # 1. Production Lines (SMT + FATP)
    # ------------------------------------------------------------------
    ds.production_lines = [
        {
            "line_id": "SMT-L01",
            "line_name": "SMT 主板贴片 1 线",
            "workshop": "SMT",
            "status": "RUNNING",
        },
        {
            "line_id": "FATP-L01",
            "line_name": "FATP 整机组装测试 1 线",
            "workshop": "FATP",
            "status": "RUNNING",
        },
    ]

    # ------------------------------------------------------------------
    # 2. Critical Machines (6 stations across 2 lines)
    # ------------------------------------------------------------------
    ds.machines = [
        {
            "machine_id": "SMT-L01-SPI01",
            "machine_name": "锡膏印刷机 SPI-01",
            "machine_type": "SPI",
            "line_id": "SMT-L01",
            "station_seq": 1,
            "vendor": "DEK",
            "status": "ACTIVE",
        },
        {
            "machine_id": "SMT-L01-MNT01",
            "machine_name": "高速贴片机 Mounter-01",
            "machine_type": "MOUNTER",
            "line_id": "SMT-L01",
            "station_seq": 2,
            "vendor": "ASMPT",
            "status": "ALARM",
        },
        {
            "machine_id": "SMT-L01-RF01",
            "machine_name": "十温区回流焊炉 Reflow-01",
            "machine_type": "REFLOW",
            "line_id": "SMT-L01",
            "station_seq": 3,
            "vendor": "Heller",
            "status": "ALARM",
        },
        {
            "machine_id": "SMT-L01-AOI01",
            "machine_name": "在线光学检测机 AOI-01",
            "machine_type": "AOI",
            "line_id": "SMT-L01",
            "station_seq": 4,
            "vendor": "KohYoung",
            "status": "ACTIVE",
        },
        {
            "machine_id": "FATP-L01-DSP01",
            "machine_name": "中框点胶贴合机 Dispenser-01",
            "machine_type": "DISPENSER",
            "line_id": "FATP-L01",
            "station_seq": 1,
            "vendor": "Nordson",
            "status": "ACTIVE",
        },
        {
            "machine_id": "FATP-L01-FCT01",
            "machine_name": "整机功能测试台 FCT-01",
            "machine_type": "FCT",
            "line_id": "FATP-L01",
            "station_seq": 2,
            "vendor": "Keysight",
            "status": "ACTIVE",
        },
    ]

    ds.machine_part_maps = [
        {"machine_id": "SMT-L01-SPI01", "part_id": "PCBA-NOVAX-PRO", "process_step": "SOLDER_PASTE_PRINT"},
        {"machine_id": "SMT-L01-SPI01", "part_id": "PCBA-NOVAX-STD", "process_step": "SOLDER_PASTE_PRINT"},
        {"machine_id": "SMT-L01-MNT01", "part_id": "PCBA-NOVAX-PRO", "process_step": "IC_PLACEMENT"},
        {"machine_id": "SMT-L01-MNT01", "part_id": "PCBA-NOVAX-STD", "process_step": "IC_PLACEMENT"},
        {"machine_id": "SMT-L01-RF01", "part_id": "PCBA-NOVAX-PRO", "process_step": "REFLOW_SOLDERING"},
        {"machine_id": "SMT-L01-RF01", "part_id": "PCBA-NOVAX-STD", "process_step": "REFLOW_SOLDERING"},
        {"machine_id": "SMT-L01-AOI01", "part_id": "PCBA-NOVAX-PRO", "process_step": "OPTICAL_INSPECTION"},
        {"machine_id": "SMT-L01-AOI01", "part_id": "PCBA-NOVAX-STD", "process_step": "OPTICAL_INSPECTION"},
        {"machine_id": "FATP-L01-DSP01", "part_id": "PHONE-NOVAX-PRO", "process_step": "FRAME_DISPENSING"},
        {"machine_id": "FATP-L01-DSP01", "part_id": "PHONE-NOVAX-STD", "process_step": "FRAME_DISPENSING"},
        {"machine_id": "FATP-L01-FCT01", "part_id": "PHONE-NOVAX-PRO", "process_step": "FUNCTIONAL_TEST"},
        {"machine_id": "FATP-L01-FCT01", "part_id": "PHONE-NOVAX-STD", "process_step": "FUNCTIONAL_TEST"},
    ]

    # ------------------------------------------------------------------
    # 3. Alarm Codes & Failure Modes
    # ------------------------------------------------------------------
    ds.alarm_codes = [
        {
            "alarm_code": "ALM-TEMP-05",
            "alarm_name": "回流焊温区4超温偏移",
            "severity": "CRITICAL",
            "machine_type": "REFLOW",
            "description": "回流焊第 4 峰值温区实测温度超出工艺窗口 ±8°C，易引发 BGA 焊球枕头效应与虚焊。",
        },
        {
            "alarm_code": "ALM-VAC-03",
            "alarm_name": "贴片机吸嘴真空负压异常",
            "severity": "CRITICAL",
            "machine_type": "MOUNTER",
            "description": "贴片头吸嘴真空传感器读数低于阈值，导致取料失败与高抛料率。",
        },
        {
            "alarm_code": "ALM-SPI-02",
            "alarm_name": "锡膏印刷厚度偏移超限",
            "severity": "WARNING",
            "machine_type": "SPI",
            "description": "钢网脱模不良或刮刀压力偏移导致细间距焊盘锡膏量超标。",
        },
        {
            "alarm_code": "ALM-AOI-09",
            "alarm_name": "AOI 连续检出 PMIC 焊盘立碑与虚焊",
            "severity": "CRITICAL",
            "machine_type": "AOI",
            "description": "AOI 连续 5 片主板在 PMIC 区域检出焊锡润湿不良、立碑或引脚偏移。",
        },
        {
            "alarm_code": "ALM-DSP-04",
            "alarm_name": "点胶阀背压波动超标",
            "severity": "WARNING",
            "machine_type": "DISPENSER",
            "description": "防水胶胶阀背压不稳，造成中框边缘胶线断续。",
        },
        {
            "alarm_code": "ALM-FCT-11",
            "alarm_name": "整机 FCT 上电过流保护触发",
            "severity": "CRITICAL",
            "machine_type": "FCT",
            "description": "整机首次上电静态电流异常飙升并触发 PMIC 过流保护。",
        },
    ]

    ds.failure_modes = [
        {
            "failure_mode_id": "FM-BGA-COLD-SOLDER",
            "failure_name": "BGA 焊球虚焊/枕头效应",
            "category": "SOLDERING",
            "typical_root_cause": "回流焊峰值温区热电偶漂移或氮气流量不足导致炉温曲线偏离。",
            "recommended_check": "使用炉温测试仪重测 10 温区 Profile，校验温区 4 加热模块与热电偶。",
        },
        {
            "failure_mode_id": "FM-PICK-THROW",
            "failure_name": "贴片吸嘴堵塞导致抛料率飙升",
            "category": "PLACEMENT",
            "typical_root_cause": "吸嘴滤芯积灰堵塞或真空电磁阀响应迟缓。",
            "recommended_check": "停机清洗或更换 3 号吸嘴与真空滤芯，执行吸嘴真空自检。",
        },
        {
            "failure_mode_id": "FM-SOLDER-BRIDGE",
            "failure_name": "细间距引脚连锡短路",
            "category": "SOLDERING",
            "typical_root_cause": "钢网底部擦拭周期过长或锡膏粘度下降。",
            "recommended_check": "立即清洗钢网并复核锡膏回温开封时效。",
        },
        {
            "failure_mode_id": "FM-PMIC-DEFECT",
            "failure_name": "PMIC 来料焊盘氧化致虚焊与上电击穿",
            "category": "MATERIAL",
            "typical_root_cause": "特定来料批次 PMIC 引脚氧化或 MSL 湿敏等级受潮，引发批量润湿不良与 FCT 上电过流。",
            "recommended_check": "立即核查当班贴片机上料批次 Lot，对异常批次执行隔离并评估切换二供替代料。",
        },
        {
            "failure_mode_id": "FM-SEAL-GAP",
            "failure_name": "中框点胶断胶致气密性不良",
            "category": "MECHANICAL",
            "typical_root_cause": "胶筒气泡或点胶阀背压传感器漂移。",
            "recommended_check": "排空胶路气泡，重新标定点胶压力曲线并抽检 IP68 气密性。",
        },
    ]

    ds.alarm_failure_maps = [
        {"alarm_code": "ALM-TEMP-05", "failure_mode_id": "FM-BGA-COLD-SOLDER", "confidence": 0.92, "evidence_source": "structured_history"},
        {"alarm_code": "ALM-VAC-03", "failure_mode_id": "FM-PICK-THROW", "confidence": 0.89, "evidence_source": "structured_history"},
        {"alarm_code": "ALM-SPI-02", "failure_mode_id": "FM-SOLDER-BRIDGE", "confidence": 0.85, "evidence_source": "structured_history"},
        {"alarm_code": "ALM-AOI-09", "failure_mode_id": "FM-PMIC-DEFECT", "confidence": 0.91, "evidence_source": "structured_history"},
        {"alarm_code": "ALM-DSP-04", "failure_mode_id": "FM-SEAL-GAP", "confidence": 0.88, "evidence_source": "structured_history"},
        {"alarm_code": "ALM-FCT-11", "failure_mode_id": "FM-PMIC-DEFECT", "confidence": 0.87, "evidence_source": "structured_history"},
    ]

    # ------------------------------------------------------------------
    # 4. 3-Level Smartphone BOM Parts + Legacy Alias Map + Substitutes
    # ------------------------------------------------------------------
    ds.parts = [
        # Level 0: Finished Goods
        {"part_id": "PHONE-NOVAX-PRO", "part_name": "NovaX-Pro 旗舰智能手机", "part_level": "FINISHED_GOOD", "category": "PHONE", "is_critical": True},
        {"part_id": "PHONE-NOVAX-STD", "part_name": "NovaX-Std 标准版智能手机", "part_level": "FINISHED_GOOD", "category": "PHONE", "is_critical": True},
        # Level 1: Assemblies / Modules
        {"part_id": "PCBA-NOVAX-PRO", "part_name": "NovaX-Pro 主板总成", "part_level": "ASSEMBLY", "category": "PCBA", "is_critical": True},
        {"part_id": "PCBA-NOVAX-STD", "part_name": "NovaX-Std 主板总成", "part_level": "ASSEMBLY", "category": "PCBA", "is_critical": True},
        {"part_id": "MOD-OLED-67", "part_name": "6.7英寸 LTPO OLED 屏幕模组", "part_level": "ASSEMBLY", "category": "DISPLAY", "is_critical": True},
        {"part_id": "MOD-CAM-PERI", "part_name": "潜望式长焦摄像头模组", "part_level": "ASSEMBLY", "category": "CAMERA", "is_critical": True},
        {"part_id": "MOD-BAT-5500", "part_name": "5500mAh 高密度硅碳电池模组", "part_level": "ASSEMBLY", "category": "BATTERY", "is_critical": False},
        # Level 2: Components (Chips / Passives / FPC)
        {"part_id": "MAT-IC-PM8550", "part_name": "旗舰电源管理芯片 PMIC-8550", "part_level": "COMPONENT", "category": "PMIC", "is_critical": True},
        {"part_id": "MAT-IC-PM8550-ALT", "part_name": "二供电源管理芯片 PMIC-8550R", "part_level": "COMPONENT", "category": "PMIC", "is_critical": True},
        {"part_id": "MAT-IC-SOC9400", "part_name": "主控 SoC 芯片 X9400", "part_level": "COMPONENT", "category": "SOC", "is_critical": True},
        {"part_id": "MAT-FPC-DISP01", "part_name": "屏幕柔性排线 FPC-01", "part_level": "COMPONENT", "category": "FPC", "is_critical": False},
        {"part_id": "MAT-CAP-0201", "part_name": "车规级 0201 贴片陶瓷电容", "part_level": "COMPONENT", "category": "PASSIVE", "is_critical": False},
    ]

    # Legacy MES / workshop aliases -> golden part_id (Entity Resolution Pitfall)
    ds.part_aliases = [
        {"legacy_code": "FG-NX16P", "golden_part_id": "PHONE-NOVAX-PRO", "source_system": "OLD_MES"},
        {"legacy_code": "FG-NX16S", "golden_part_id": "PHONE-NOVAX-STD", "source_system": "OLD_MES"},
        {"legacy_code": "MB-PRO-V2", "golden_part_id": "PCBA-NOVAX-PRO", "source_system": "OLD_MES"},
        {"legacy_code": "MES-PCBA-16P", "golden_part_id": "PCBA-NOVAX-PRO", "source_system": "SMT_LINE"},
        {"legacy_code": "MB-STD-V2", "golden_part_id": "PCBA-NOVAX-STD", "source_system": "OLD_MES"},
        {"legacy_code": "SCR-OLED67-OLD", "golden_part_id": "MOD-OLED-67", "source_system": "WMS"},
        {"legacy_code": "CAM-PERI-01", "golden_part_id": "MOD-CAM-PERI", "source_system": "WMS"},
        {"legacy_code": "MES-PM8550-V1", "golden_part_id": "MAT-IC-PM8550", "source_system": "SMT_LINE"},
        {"legacy_code": "ERP-PM8550-OLD", "golden_part_id": "MAT-IC-PM8550", "source_system": "LEGACY_ERP"},
        {"legacy_code": "ALT-PM8550R", "golden_part_id": "MAT-IC-PM8550-ALT", "source_system": "SMT_LINE"},
        {"legacy_code": "MES-SOC9400", "golden_part_id": "MAT-IC-SOC9400", "source_system": "SMT_LINE"},
        {"legacy_code": "FPC-SCR-01-OLD", "golden_part_id": "MAT-FPC-DISP01", "source_system": "WMS"},
    ]

    ds.bom_edges = [
        # Level 1 (Finished Phone -> Assemblies)
        {"parent_part_id": "PHONE-NOVAX-PRO", "child_part_id": "PCBA-NOVAX-PRO", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-PRO", "child_part_id": "MOD-OLED-67", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-PRO", "child_part_id": "MOD-CAM-PERI", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-PRO", "child_part_id": "MOD-BAT-5500", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-STD", "child_part_id": "PCBA-NOVAX-STD", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-STD", "child_part_id": "MOD-OLED-67", "qty_per_parent": 1, "bom_level": 1},
        {"parent_part_id": "PHONE-NOVAX-STD", "child_part_id": "MOD-BAT-5500", "qty_per_parent": 1, "bom_level": 1},
        # Level 2 (Assemblies -> Components)
        {"parent_part_id": "PCBA-NOVAX-PRO", "child_part_id": "MAT-IC-PM8550", "qty_per_parent": 2, "bom_level": 2},
        {"parent_part_id": "PCBA-NOVAX-PRO", "child_part_id": "MAT-IC-SOC9400", "qty_per_parent": 1, "bom_level": 2},
        {"parent_part_id": "PCBA-NOVAX-PRO", "child_part_id": "MAT-CAP-0201", "qty_per_parent": 40, "bom_level": 2},
        {"parent_part_id": "PCBA-NOVAX-STD", "child_part_id": "MAT-IC-PM8550", "qty_per_parent": 1, "bom_level": 2},
        {"parent_part_id": "PCBA-NOVAX-STD", "child_part_id": "MAT-CAP-0201", "qty_per_parent": 28, "bom_level": 2},
        {"parent_part_id": "MOD-OLED-67", "child_part_id": "MAT-FPC-DISP01", "qty_per_parent": 1, "bom_level": 2},
    ]

    ds.part_substitutes = [
        {
            "alt_part_id": "MAT-IC-PM8550-ALT",
            "primary_part_id": "MAT-IC-PM8550",
            "ecn_no": "ECN-2026-088",
            "qualification_status": "APPROVED",
            "priority": 1,
        }
    ]

    # ------------------------------------------------------------------
    # 5. Material Lots (Including Defective Lot LOT-PM8550-2611B)
    # ------------------------------------------------------------------
    ds.material_lots = [
        {
            "lot_id": "LOT-PM8550-2611A",
            "part_id": "MAT-IC-PM8550",
            "supplier_id": "SUP-A01",
            "supplier_name": "芯源半导体",
            "received_date": "2026-11-12",
            "iqc_status": "PASS",
            "qty_received": 20000,
        },
        {
            "lot_id": "LOT-PM8550-2611B",
            "part_id": "MAT-IC-PM8550",
            "supplier_id": "SUP-A02",
            "supplier_name": "恒泰微电子",
            "received_date": "2026-11-22",
            "iqc_status": "CONDITIONAL",
            "qty_received": 12000,
        },
        {
            "lot_id": "LOT-PM8550ALT-2611A",
            "part_id": "MAT-IC-PM8550-ALT",
            "supplier_id": "SUP-B01",
            "supplier_name": "华瑞微电（二供）",
            "received_date": "2026-11-20",
            "iqc_status": "PASS",
            "qty_received": 15000,
        },
        {
            "lot_id": "LOT-SOC9400-2611A",
            "part_id": "MAT-IC-SOC9400",
            "supplier_id": "SUP-C01",
            "supplier_name": "天玑微电子",
            "received_date": "2026-11-10",
            "iqc_status": "PASS",
            "qty_received": 10000,
        },
        {
            "lot_id": "LOT-OLED67-2611A",
            "part_id": "MOD-OLED-67",
            "supplier_id": "SUP-D01",
            "supplier_name": "京耀光电",
            "received_date": "2026-11-13",
            "iqc_status": "PASS",
            "qty_received": 8000,
        },
        {
            "lot_id": "LOT-CAMPERI-2611A",
            "part_id": "MOD-CAM-PERI",
            "supplier_id": "SUP-E01",
            "supplier_name": "舜宇光学",
            "received_date": "2026-11-14",
            "iqc_status": "PASS",
            "qty_received": 5000,
        },
        {
            "lot_id": "LOT-FPC01-2611A",
            "part_id": "MAT-FPC-DISP01",
            "supplier_id": "SUP-F01",
            "supplier_name": "鹏鼎精密",
            "received_date": "2026-11-11",
            "iqc_status": "PASS",
            "qty_received": 18000,
        },
        {
            "lot_id": "LOT-CAP0201-2611A",
            "part_id": "MAT-CAP-0201",
            "supplier_id": "SUP-G01",
            "supplier_name": "风华高科",
            "received_date": "2026-11-08",
            "iqc_status": "PASS",
            "qty_received": 500000,
        },
    ]

    # v2.0: NO pre-baked SUSPECTED_CAUSE_OF answer cheat!
    # Causal attribution is computed dynamically from 10k+ UnitSN station events via 4M1E statistics.
    ds.suspected_lot_causes = []

    # ------------------------------------------------------------------
    # 5b. v2.0 Equipment Sub-Components: FixtureSlots & PlacementHeads
    # ------------------------------------------------------------------
    ds.fixture_slots = [
        {
            "fixture_id": f"FIX-FCT01-S{slot}",
            "fixture_name": f"FCT-01 整机测试治具 {slot} 号槽",
            "machine_id": "FATP-L01-FCT01",
            "slot_no": slot,
            "fixture_type": "FCT_BED",
            # Slot 3 has worn pogo-pins past 80,000 cycle OEM maintenance threshold (Case 2 killer!)
            "probe_cycle_count": 94200 if slot == 3 else (22000 + slot * 3100),
            "status": "ACTIVE",
        }
        for slot in range(1, 9)
    ] + [
        {
            "fixture_id": "FIX-AOI01-C1",
            "fixture_name": "AOI-01 在线载具通道 1",
            "machine_id": "SMT-L01-AOI01",
            "slot_no": 1,
            "fixture_type": "AOI_CARRIER",
            "probe_cycle_count": 15400,
            "status": "ACTIVE",
        },
        {
            "fixture_id": "FIX-AOI01-C2",
            "fixture_name": "AOI-01 在线载具通道 2",
            "machine_id": "SMT-L01-AOI01",
            "slot_no": 2,
            "fixture_type": "AOI_CARRIER",
            "probe_cycle_count": 16100,
            "status": "ACTIVE",
        },
    ]

    ds.placement_heads = [
        {
            "head_id": "MNT01-NOZ01",
            "machine_id": "SMT-L01-MNT01",
            "nozzle_model": "CN065",
            "feeder_slot": "FDR-01",
            "head_seq": 1,
            "status": "ACTIVE",
        },
        {
            "head_id": "MNT01-NOZ02",
            "machine_id": "SMT-L01-MNT01",
            "nozzle_model": "CN065",
            "feeder_slot": "FDR-02",
            "head_seq": 2,
            "status": "ACTIVE",
        },
        {
            "head_id": "MNT01-NOZ03",
            "machine_id": "SMT-L01-MNT01",
            "nozzle_model": "CN040",
            "feeder_slot": "FDR-03",
            "head_seq": 3,
            "status": "ACTIVE",
        },
        {
            "head_id": "MNT01-NOZ04",
            "machine_id": "SMT-L01-MNT01",
            "nozzle_model": "CN040",
            "feeder_slot": "FDR-04",
            "head_seq": 4,
            "status": "ACTIVE",
        },
    ]

    # ------------------------------------------------------------------
    # 6. Work Orders (8 MP + 2 EVT/DVT + 2 REWORK, plus dirty legacy codes & dupes)
    # ------------------------------------------------------------------
    work_orders = [
        # Completed MP orders (early window)
        {"work_order_id": "WO-202611-101", "raw_product_code": "PCBA-NOVAX-PRO", "order_type": "MP", "planned_qty": 3000, "completed_qty": 3000, "status": "COMPLETED", "line_id": "SMT-L01", "due_date": "2026-11-19", "customer_priority": "P1"},
        {"work_order_id": "WO-202611-102", "raw_product_code": "MB-STD-V2", "order_type": "MP", "planned_qty": 2500, "completed_qty": 2500, "status": "COMPLETED", "line_id": "SMT-L01", "due_date": "2026-11-21", "customer_priority": "P2"},
        {"work_order_id": "WO-202611-103", "raw_product_code": "MES-PCBA-16P", "order_type": "MP", "planned_qty": 2800, "completed_qty": 2800, "status": "COMPLETED", "line_id": "SMT-L01", "due_date": "2026-11-24", "customer_priority": "P0"},
        {"work_order_id": "WO-202611-104", "raw_product_code": "PHONE-NOVAX-PRO", "order_type": "MP", "planned_qty": 2600, "completed_qty": 2600, "status": "COMPLETED", "line_id": "FATP-L01", "due_date": "2026-11-23", "customer_priority": "P0"},
        # Active IN_PROGRESS / PLANNED MP orders (impacted by Reflow / LOT-PM8550-2611B / BOM)
        {"work_order_id": "WO-202611-105", "raw_product_code": "MB-PRO-V2", "order_type": "MP", "planned_qty": 3200, "completed_qty": 1950, "status": "IN_PROGRESS", "line_id": "SMT-L01", "due_date": "2026-11-30", "customer_priority": "P0"},
        {"work_order_id": "WO-202611-106", "raw_product_code": "PCBA-NOVAX-STD", "order_type": "MP", "planned_qty": 2400, "completed_qty": 1400, "status": "IN_PROGRESS", "line_id": "SMT-L01", "due_date": "2026-12-01", "customer_priority": "P1"},
        {"work_order_id": "WO-202611-107", "raw_product_code": "FG-NX16S", "order_type": "MP", "planned_qty": 2000, "completed_qty": 600, "status": "IN_PROGRESS", "line_id": "FATP-L01", "due_date": "2026-12-02", "customer_priority": "P1"},
        {"work_order_id": "WO-202611-108", "raw_product_code": "FG-NX16P", "order_type": "MP", "planned_qty": 3000, "completed_qty": 1100, "status": "IN_PROGRESS", "line_id": "FATP-L01", "due_date": "2026-12-01", "customer_priority": "P0"},
        # Engineering Trial Orders (EVT / DVT) -> MUST be excluded from FPY!
        {"work_order_id": "WO-202611-EVT01", "raw_product_code": "PCBA-NOVAX-PRO", "order_type": "EVT", "planned_qty": 400, "completed_qty": 400, "status": "COMPLETED", "line_id": "SMT-L01", "due_date": "2026-11-18", "customer_priority": "P2"},
        {"work_order_id": "WO-202611-DVT02", "raw_product_code": "PHONE-NOVAX-PRO", "order_type": "DVT", "planned_qty": 350, "completed_qty": 350, "status": "COMPLETED", "line_id": "FATP-L01", "due_date": "2026-11-22", "customer_priority": "P2"},
        # Rework Orders -> MUST be excluded from FPY!
        {"work_order_id": "WO-202611-RW01", "raw_product_code": "PCBA-NOVAX-PRO", "order_type": "REWORK", "planned_qty": 220, "completed_qty": 220, "status": "COMPLETED", "line_id": "SMT-L01", "due_date": "2026-11-26", "customer_priority": "P1"},
        {"work_order_id": "WO-202611-RW02", "raw_product_code": "PHONE-NOVAX-PRO", "order_type": "REWORK", "planned_qty": 180, "completed_qty": 180, "status": "COMPLETED", "line_id": "FATP-L01", "due_date": "2026-11-27", "customer_priority": "P1"},
    ]
    # Intentionally inject 2 duplicate raw rows in Bronze to test Silver deduplication
    ds.raw_work_orders = list(work_orders) + [dict(work_orders[0]), dict(work_orders[4])]

    # ------------------------------------------------------------------
    # 7. Lot Consumption (Forward & Backward Traceability)
    # ------------------------------------------------------------------
    ds.raw_lot_consumption = [
        # Normal PMIC lot LOT-PM8550-2611A used on earlier healthy MP orders
        {"lot_id": "LOT-PM8550-2611A", "raw_part_code": "MES-PM8550-V1", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-101", "shift": "DAY", "start_time": "2026-11-15T08:00:00", "end_time": "2026-11-18T20:00:00", "usage_date": "2026-11-15", "qty_loaded": 6200, "qty_used": 6000},
        {"lot_id": "LOT-PM8550-2611A", "raw_part_code": "ERP-PM8550-OLD", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-102", "shift": "DAY", "start_time": "2026-11-19T08:00:00", "end_time": "2026-11-21T20:00:00", "usage_date": "2026-11-19", "qty_loaded": 2600, "qty_used": 2500},
        {"lot_id": "LOT-PM8550-2611A", "raw_part_code": "MAT-IC-PM8550", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-103", "shift": "DAY", "start_time": "2026-11-22T08:00:00", "end_time": "2026-11-24T19:00:00", "usage_date": "2026-11-22", "qty_loaded": 5800, "qty_used": 5600},
        # DEFECTIVE PMIC lot LOT-PM8550-2611B loaded on 2026-11-24 NIGHT & 2026-11-25 DAY!
        {"lot_id": "LOT-PM8550-2611B", "raw_part_code": "MES-PM8550-V1", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-105", "shift": "NIGHT", "start_time": "2026-11-24T20:00:00", "end_time": "2026-11-25T08:00:00", "usage_date": "2026-11-24", "qty_loaded": 4200, "qty_used": 3900},
        {"lot_id": "LOT-PM8550-2611B", "raw_part_code": "MES-PM8550-V1", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-106", "shift": "DAY", "start_time": "2026-11-25T08:00:00", "end_time": "2026-11-25T20:00:00", "usage_date": "2026-11-25", "qty_loaded": 1600, "qty_used": 1400},
        # Downstream FATP order WO-202611-108 already consumed PCBAs built with LOT-PM8550-2611B
        {"lot_id": "LOT-PM8550-2611B", "raw_part_code": "ERP-PM8550-OLD", "machine_id": "FATP-L01-FCT01", "work_order_id": "WO-202611-108", "shift": "DAY", "start_time": "2026-11-26T08:00:00", "end_time": "2026-11-26T20:00:00", "usage_date": "2026-11-26", "qty_loaded": 2200, "qty_used": 2200},
        # Other healthy component lots
        {"lot_id": "LOT-SOC9400-2611A", "raw_part_code": "MES-SOC9400", "machine_id": "SMT-L01-MNT01", "work_order_id": "WO-202611-105", "shift": "NIGHT", "start_time": "2026-11-24T20:00:00", "end_time": "2026-11-25T08:00:00", "usage_date": "2026-11-24", "qty_loaded": 2100, "qty_used": 1950},
        {"lot_id": "LOT-OLED67-2611A", "raw_part_code": "SCR-OLED67-OLD", "machine_id": "FATP-L01-DSP01", "work_order_id": "WO-202611-108", "shift": "DAY", "start_time": "2026-11-26T08:00:00", "end_time": "2026-11-26T20:00:00", "usage_date": "2026-11-26", "qty_loaded": 1200, "qty_used": 1100},
        {"lot_id": "LOT-CAMPERI-2611A", "raw_part_code": "CAM-PERI-01", "machine_id": "FATP-L01-DSP01", "work_order_id": "WO-202611-108", "shift": "DAY", "start_time": "2026-11-26T08:00:00", "end_time": "2026-11-26T20:00:00", "usage_date": "2026-11-26", "qty_loaded": 1200, "qty_used": 1100},
        {"lot_id": "LOT-OLED67-2611A", "raw_part_code": "MOD-OLED-67", "machine_id": "FATP-L01-DSP01", "work_order_id": "WO-202611-107", "shift": "DAY", "start_time": "2026-11-26T08:00:00", "end_time": "2026-11-27T18:00:00", "usage_date": "2026-11-26", "qty_loaded": 650, "qty_used": 600},
    ]

    # ------------------------------------------------------------------
    # 8. Daily/Shift Production Logs & Equipment OEE/Downtime Events (14 days)
    # ------------------------------------------------------------------
    start_day = date(2026, 11, 14)
    for offset in range(14):
        curr = start_day + timedelta(days=offset)
        curr_str = curr.isoformat()

        # Choose active MP work order for SMT-L01 and FATP-L01 by date
        if offset <= 4:
            smt_wo, smt_part_raw = "WO-202611-101", "MB-PRO-V2"
            fatp_wo, fatp_part_raw = "WO-202611-104", "PHONE-NOVAX-PRO"
        elif offset <= 7:
            smt_wo, smt_part_raw = "WO-202611-102", "MB-STD-V2"
            fatp_wo, fatp_part_raw = "WO-202611-104", "FG-NX16P"
        elif offset <= 9:
            smt_wo, smt_part_raw = "WO-202611-103", "MES-PCBA-16P"
            fatp_wo, fatp_part_raw = "WO-202611-104", "PHONE-NOVAX-PRO"
        elif offset == 10:
            # 2026-11-24: NIGHT switches to defective LOT-PM8550-2611B on WO-202611-105
            smt_wo, smt_part_raw = "WO-202611-105", "MB-PRO-V2"
            fatp_wo, fatp_part_raw = "WO-202611-107", "FG-NX16S"
        elif offset == 11:
            # 2026-11-25: LOT-PM8550-2611B runs on WO-202611-106
            smt_wo, smt_part_raw = "WO-202611-106", "PCBA-NOVAX-STD"
            fatp_wo, fatp_part_raw = "WO-202611-107", "FG-NX16S"
        else:
            smt_wo, smt_part_raw = "WO-202611-105", "PCBA-NOVAX-PRO"
            fatp_wo, fatp_part_raw = "WO-202611-108", "FG-NX16P"

        for shift in ("DAY", "NIGHT"):
            # --- SMT-L01 Production Log ---
            smt_input = 500
            smt_fpy = rng.uniform(0.982, 0.990)
            # Curated anomaly #1: 2026-11-23 Reflow oven ALM-TEMP-05 causes BGA solder dip
            if curr_str == "2026-11-23" and shift == "DAY":
                smt_fpy = 0.896
            # Curated anomaly #2: LOT-PM8550-2611B causes sharp yield plunge!
            if (curr_str == "2026-11-24" and shift == "NIGHT") or (
                curr_str == "2026-11-25" and shift == "DAY"
            ):
                smt_fpy = 0.840
            smt_pass = int(round(smt_input * smt_fpy))
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-SMT-{curr_str}-{shift}",
                    "prod_date": curr_str,
                    "line_id": "SMT-L01",
                    "machine_id": "SMT-L01-AOI01",
                    "raw_product_code": smt_part_raw,
                    "work_order_id": smt_wo,
                    "order_type": "MP",
                    "is_rework": False,
                    "shift": shift,
                    "input_qty": smt_input,
                    "first_pass_qty": smt_pass,
                }
            )

            # --- FATP-L01 Production Log ---
            fatp_input = 450
            fatp_fpy = rng.uniform(0.978, 0.988)
            # Downstream impact of LOT-PM8550-2611B hitting FCT on 2026-11-26 DAY!
            if curr_str == "2026-11-26" and shift == "DAY":
                fatp_fpy = 0.858
            fatp_pass = int(round(fatp_input * fatp_fpy))
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-FATP-{curr_str}-{shift}",
                    "prod_date": curr_str,
                    "line_id": "FATP-L01",
                    "machine_id": "FATP-L01-FCT01",
                    "raw_product_code": fatp_part_raw,
                    "work_order_id": fatp_wo,
                    "order_type": "MP",
                    "is_rework": False,
                    "shift": shift,
                    "input_qty": fatp_input,
                    "first_pass_qty": fatp_pass,
                }
            )

        # Inject EVT / DVT / REWORK pitfall rows on specific dates
        if curr_str in ("2026-11-17", "2026-11-18"):
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-EVT-{curr_str}",
                    "prod_date": curr_str,
                    "line_id": "SMT-L01",
                    "machine_id": "SMT-L01-AOI01",
                    "raw_product_code": "PCBA-NOVAX-PRO",
                    "work_order_id": "WO-202611-EVT01",
                    "order_type": "EVT",
                    "is_rework": False,
                    "shift": "DAY",
                    "input_qty": 200,
                    "first_pass_qty": 134,  # 67% trial yield -> drags down naive FPY!
                }
            )
        if curr_str in ("2026-11-21", "2026-11-22"):
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-DVT-{curr_str}",
                    "prod_date": curr_str,
                    "line_id": "FATP-L01",
                    "machine_id": "FATP-L01-FCT01",
                    "raw_product_code": "PHONE-NOVAX-PRO",
                    "work_order_id": "WO-202611-DVT02",
                    "order_type": "DVT",
                    "is_rework": False,
                    "shift": "DAY",
                    "input_qty": 175,
                    "first_pass_qty": 122,  # 69.7% trial yield
                }
            )
        if curr_str == "2026-11-26":
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-RW-SMT-{curr_str}",
                    "prod_date": curr_str,
                    "line_id": "SMT-L01",
                    "machine_id": "SMT-L01-AOI01",
                    "raw_product_code": "PCBA-NOVAX-PRO",
                    "work_order_id": "WO-202611-RW01",
                    "order_type": "REWORK",
                    "is_rework": True,
                    "shift": "NIGHT",
                    "input_qty": 220,
                    "first_pass_qty": 198,
                }
            )
        if curr_str == "2026-11-27":
            ds.raw_production_logs.append(
                {
                    "log_id": f"PL-RW-FATP-{curr_str}",
                    "prod_date": curr_str,
                    "line_id": "FATP-L01",
                    "machine_id": "FATP-L01-FCT01",
                    "raw_product_code": "PHONE-NOVAX-PRO",
                    "work_order_id": "WO-202611-RW02",
                    "order_type": "REWORK",
                    "is_rework": True,
                    "shift": "DAY",
                    "input_qty": 180,
                    "first_pass_qty": 164,
                }
            )

        # --- Equipment OEE & Downtime Events across all 6 machines ---
        for m in ds.machines:
            mid = m["machine_id"]
            mtype = m["machine_type"]
            lid = m["line_id"]

            # Baseline daily shift metrics (720 min total per shift -> 660 scheduled if 60 min planned PM)
            planned_pm = 60 if offset % 3 == 0 else 0
            planned_changeover = 30 if offset % 2 == 0 else 0
            planned_total = planned_pm + planned_changeover
            scheduled_min = 720 - planned_total

            # Determine curated unplanned fault events
            unplanned_min = 0
            fault_count = 0
            alarm_code = None

            if mid == "SMT-L01-RF01" and curr_str in ("2026-11-20", "2026-11-23", "2026-11-26"):
                unplanned_min = 95 if curr_str == "2026-11-23" else 45
                fault_count = 2 if curr_str == "2026-11-23" else 1
                alarm_code = "ALM-TEMP-05"
            elif mid == "SMT-L01-MNT01" and curr_str in ("2026-11-18", "2026-11-24", "2026-11-25"):
                unplanned_min = 60 if curr_str == "2026-11-24" else 35
                fault_count = 1
                alarm_code = "ALM-VAC-03"
            elif mid == "SMT-L01-SPI01" and curr_str == "2026-11-19":
                unplanned_min = 25
                fault_count = 1
                alarm_code = "ALM-SPI-02"
            elif mid == "SMT-L01-AOI01" and curr_str in ("2026-11-24", "2026-11-25"):
                unplanned_min = 40
                fault_count = 2
                alarm_code = "ALM-AOI-09"
            elif mid == "FATP-L01-DSP01" and curr_str == "2026-11-22":
                unplanned_min = 30
                fault_count = 1
                alarm_code = "ALM-DSP-04"
            elif mid == "FATP-L01-FCT01" and curr_str == "2026-11-26":
                unplanned_min = 50
                fault_count = 2
                alarm_code = "ALM-FCT-11"

            operating_min = max(scheduled_min - unplanned_min, 0)
            perf_qual_factor = 0.93 if unplanned_min == 0 else 0.86
            effective_good_min = round(operating_min * perf_qual_factor, 2)

            # Emit main OEE/operating event row
            ds.raw_equipment_events.append(
                {
                    "event_id": f"EVT-OP-{mid}-{curr_str}",
                    "prod_date": curr_str,
                    "line_id": lid,
                    "machine_id": mid,
                    "machine_type": mtype,
                    "shift": "DAY",
                    "downtime_category": "UNPLANNED_FAULT" if fault_count > 0 else "RUNNING",
                    "alarm_code": alarm_code,
                    "scheduled_production_minutes": scheduled_min,
                    "effective_good_minutes": effective_good_min,
                    "planned_downtime_minutes": planned_total,
                    "downtime_minutes": unplanned_min,
                    "operating_hours": round(operating_min / 60.0, 2),
                    "unplanned_fault_count": fault_count,
                }
            )

            # Emit explicit PLANNED_PM / PLANNED_CHANGEOVER pitfall rows
            if planned_pm > 0:
                ds.raw_equipment_events.append(
                    {
                        "event_id": f"EVT-PM-{mid}-{curr_str}",
                        "prod_date": curr_str,
                        "line_id": lid,
                        "machine_id": mid,
                        "machine_type": mtype,
                        "shift": "DAY",
                        "downtime_category": "PLANNED_PM",
                        "alarm_code": None,
                        "scheduled_production_minutes": 0,
                        "effective_good_minutes": 0,
                        "planned_downtime_minutes": planned_pm,
                        "downtime_minutes": planned_pm,
                        "operating_hours": 0.0,
                        "unplanned_fault_count": 0,
                    }
                )
            if planned_changeover > 0:
                ds.raw_equipment_events.append(
                    {
                        "event_id": f"EVT-CO-{mid}-{curr_str}",
                        "prod_date": curr_str,
                        "line_id": lid,
                        "machine_id": mid,
                        "machine_type": mtype,
                        "shift": "DAY",
                        "downtime_category": "PLANNED_CHANGEOVER",
                        "alarm_code": None,
                        "scheduled_production_minutes": 0,
                        "effective_good_minutes": 0,
                        "planned_downtime_minutes": planned_changeover,
                        "downtime_minutes": planned_changeover,
                        "operating_hours": 0.0,
                        "unplanned_fault_count": 0,
                    }
                )

    # Inject 3 duplicate SCADA heartbeat rows into Bronze to prove Silver deduplication
    ds.raw_equipment_events.extend(
        [
            dict(ds.raw_equipment_events[0]),
            dict(ds.raw_equipment_events[1]),
            dict(ds.raw_equipment_events[2]),
        ]
    )

    # ------------------------------------------------------------------
    # 9. v2.0 10k-Scale Unit/SN Temporal Station Events (3 Confounding Cases)
    #    Uses an isolated RNG so existing Phase 1/2 daily metrics stay 100% identical.
    # ------------------------------------------------------------------
    _populate_unit_sn_events(ds, seed=seed + 2026)

    return ds


def _populate_unit_sn_events(ds: SyntheticDataset, seed: int) -> None:
    """Generate 10,400 deterministic UnitSN records & ~26,400 temporal station events.

    Embeds three realistic smartphone manufacturing confounding failure cases
    without any pre-baked answer edge:
      - Case 1 (Material Killer): LOT-PM8550-2611B causes ~14.8% PMIC_OVERCURRENT /
        PMIC_SOLDER_DEFECT evenly across all fixtures, cavities, and nozzles
        (2026-11-24 NIGHT WO-105, 2026-11-25 DAY WO-106, 2026-11-26 DAY WO-108).
      - Case 2 (Fixture False-Kill Trap): FIX-FCT01-S3 worn pogo-pins cause ~32%
        false FCT_OVERCURRENT on 2026-11-27 DAY (WO-107/108), while the exact same
        material lots pass at ~99.1% across the other 7 FCT fixture slots.
      - Case 3 (SPC Drift + Panel Cavity #2 Killer): On 2026-11-23 DAY (WO-103),
        SMT-L01-RF01 Zone 4 drifts upward toward redline, driving ~14.5%
        BGA_COLD_SOLDER specifically on 4-up panel edge CAVITY-2.
    """
    urng = random.Random(seed)
    nozzles = ["MNT01-NOZ01", "MNT01-NOZ02", "MNT01-NOZ03", "MNT01-NOZ04"]
    feeders = {"MNT01-NOZ01": "FDR-01", "MNT01-NOZ02": "FDR-02", "MNT01-NOZ03": "FDR-03", "MNT01-NOZ04": "FDR-04"}
    fct_fixtures = [f"FIX-FCT01-S{i}" for i in range(1, 9)]
    aoi_carriers = ["FIX-AOI01-C1", "FIX-AOI01-C2"]

    sn_seq = 0
    evt_seq = 0

    def _emit_cohort(
        *,
        cohort_tag: str,
        prod_date: str,
        shift: str,
        work_order_id: str,
        raw_part_code: str,
        line_id: str,
        count: int,
        lot_weights: list[tuple[str, float]],
        include_fatp: bool,
        case_mode: str,
    ) -> None:
        nonlocal sn_seq, evt_seq
        base_hour = 8 if shift == "DAY" else 20
        base_dt = datetime.fromisoformat(f"{prod_date}T{base_hour:02d}:00:00")
        date_compact = prod_date.replace("-", "")[2:]

        lots = [lw[0] for lw in lot_weights]
        weights = [lw[1] for lw in lot_weights]

        for idx in range(count):
            sn_seq += 1
            unit_sn = f"SN-{date_compact}-{sn_seq:05d}"
            panel_idx = idx // 4
            panel_id = f"PNL-{date_compact}-{cohort_tag}-{panel_idx:04d}"
            cavity = (idx % 4) + 1
            # Assign nozzle, AOI carrier, and post-depanel FCT fixture independently
            # to avoid artificial modulo collinearity across 4M1E dimensions!
            nozzle_id = urng.choice(nozzles)
            feeder_slot = feeders[nozzle_id]
            pmic_lot_id = urng.choices(lots, weights=weights, k=1)[0]
            aoi_carrier = urng.choice(aoi_carriers)
            fct_fixture = urng.choice(fct_fixtures)

            # Spread timestamps across the 11-hour shift
            t_mnt = base_dt + timedelta(seconds=int(idx * (36000 / max(count, 1))))
            t_rf = t_mnt + timedelta(minutes=6)
            t_aoi = t_rf + timedelta(minutes=5)
            t_fct = t_aoi + timedelta(minutes=45)

            # --- Stage 1: SMT Mounter ---
            evt_seq += 1
            ds.raw_unit_process_events.append(
                {
                    "event_id": f"UE-{evt_seq:06d}",
                    "unit_sn": unit_sn,
                    "work_order_id": work_order_id,
                    "raw_product_code": raw_part_code,
                    "line_id": "SMT-L01",
                    "machine_id": "SMT-L01-MNT01",
                    "station_type": "MOUNTER",
                    "prod_date": prod_date,
                    "shift": shift,
                    "event_time": t_mnt.isoformat(),
                    "panel_id": panel_id,
                    "panel_cavity": cavity,
                    "pmic_lot_id": pmic_lot_id,
                    "nozzle_id": nozzle_id,
                    "feeder_slot": feeder_slot,
                    "fixture_id": None,
                    "measured_param": "vacuum_kpa",
                    "measured_value": round(urng.uniform(-76.0, -68.0), 2),
                    "test_result": "PASS",
                    "defect_code": None,
                }
            )

            # --- Stage 2: SMT Reflow + AOI Inspection ---
            # Case 3 simulates gradual Zone 4 drift (246C -> 252.6C) causing Cavity #2 cold solder
            if case_mode == "case3_cavity_drift":
                progress = idx / max(count - 1, 1)
                rf_temp = round(246.0 + 6.4 * progress + urng.uniform(-0.6, 0.6), 2)
                aoi_fail_prob = 0.145 if cavity == 2 else 0.009
                aoi_defect = "BGA_COLD_SOLDER"
            elif case_mode == "case1_bad_lot_smt":
                rf_temp = round(urng.uniform(243.5, 247.5), 2)
                aoi_fail_prob = 0.148 if pmic_lot_id == "LOT-PM8550-2611B" else 0.008
                aoi_defect = "PMIC_SOLDER_DEFECT"
            else:
                rf_temp = round(urng.uniform(243.5, 247.5), 2)
                aoi_fail_prob = 0.007
                aoi_defect = "AOI_MINOR_SHIFT"

            aoi_failed = urng.random() < aoi_fail_prob
            evt_seq += 1
            ds.raw_unit_process_events.append(
                {
                    "event_id": f"UE-{evt_seq:06d}",
                    "unit_sn": unit_sn,
                    "work_order_id": work_order_id,
                    "raw_product_code": raw_part_code,
                    "line_id": "SMT-L01",
                    "machine_id": "SMT-L01-AOI01",
                    "station_type": "AOI",
                    "prod_date": prod_date,
                    "shift": shift,
                    "event_time": t_aoi.isoformat(),
                    "panel_id": panel_id,
                    "panel_cavity": cavity,
                    "pmic_lot_id": pmic_lot_id,
                    "nozzle_id": nozzle_id,
                    "feeder_slot": feeder_slot,
                    "fixture_id": aoi_carrier,
                    "measured_param": "reflow_zone4_temp_c",
                    "measured_value": rf_temp,
                    "test_result": "FAIL" if aoi_failed else "PASS",
                    "defect_code": aoi_defect if aoi_failed else None,
                }
            )

            final_stage = "SMT_AOI"
            final_status = "FAIL" if aoi_failed else "PASS"

            # --- Stage 3: FATP FCT Functional Test (for FATP orders or downstream assemblies) ---
            if include_fatp and not aoi_failed:
                if case_mode == "case1_bad_lot_fatp":
                    fct_fail_prob = 0.150 if pmic_lot_id == "LOT-PM8550-2611B" else 0.008
                elif case_mode == "case2_fixture_killer":
                    # FIX-FCT01-S3 worn probe pins cause 32% false-fail regardless of material lot!
                    fct_fail_prob = 0.320 if fct_fixture == "FIX-FCT01-S3" else 0.009
                else:
                    fct_fail_prob = 0.008

                fct_failed = urng.random() < fct_fail_prob
                if fct_failed:
                    current_ma = round(
                        urng.uniform(890.0, 1180.0)
                        if case_mode == "case1_bad_lot_fatp"
                        else urng.uniform(865.0, 995.0),
                        1,
                    )
                else:
                    current_ma = round(urng.uniform(410.0, 560.0), 1)

                evt_seq += 1
                ds.raw_unit_process_events.append(
                    {
                        "event_id": f"UE-{evt_seq:06d}",
                        "unit_sn": unit_sn,
                        "work_order_id": work_order_id,
                        "raw_product_code": raw_part_code,
                        "line_id": "FATP-L01",
                        "machine_id": "FATP-L01-FCT01",
                        "station_type": "FCT",
                        "prod_date": prod_date,
                        "shift": shift,
                        "event_time": t_fct.isoformat(),
                        "panel_id": panel_id,
                        "panel_cavity": cavity,
                        "pmic_lot_id": pmic_lot_id,
                        "nozzle_id": nozzle_id,
                        "feeder_slot": feeder_slot,
                        "fixture_id": fct_fixture,
                        "measured_param": "fct_boot_current_ma",
                        "measured_value": current_ma,
                        "test_result": "FAIL" if fct_failed else "PASS",
                        "defect_code": "FCT_OVERCURRENT" if fct_failed else None,
                    }
                )
                final_stage = "FATP_FCT" if fct_failed else "OQC_PACK"
                final_status = "FAIL" if fct_failed else "PASS"

            ds.raw_unit_sns.append(
                {
                    "unit_sn": unit_sn,
                    "work_order_id": work_order_id,
                    "raw_product_code": raw_part_code,
                    "line_id": line_id,
                    "panel_id": panel_id,
                    "panel_cavity": cavity,
                    "pmic_lot_id": pmic_lot_id,
                    "current_stage": final_stage,
                    "quality_status": final_status,
                }
            )

    # Cohort 0: Healthy baseline (4,800 units across WO-101, WO-102, WO-104)
    _emit_cohort(
        cohort_tag="B1",
        prod_date="2026-11-16",
        shift="DAY",
        work_order_id="WO-202611-101",
        raw_part_code="MB-PRO-V2",
        line_id="SMT-L01",
        count=1600,
        lot_weights=[("LOT-PM8550-2611A", 1.0)],
        include_fatp=False,
        case_mode="healthy",
    )
    _emit_cohort(
        cohort_tag="B2",
        prod_date="2026-11-20",
        shift="DAY",
        work_order_id="WO-202611-102",
        raw_part_code="MB-STD-V2",
        line_id="SMT-L01",
        count=1600,
        lot_weights=[("LOT-PM8550-2611A", 1.0)],
        include_fatp=False,
        case_mode="healthy",
    )
    _emit_cohort(
        cohort_tag="B3",
        prod_date="2026-11-22",
        shift="DAY",
        work_order_id="WO-202611-104",
        raw_part_code="FG-NX16P",
        line_id="FATP-L01",
        count=1600,
        lot_weights=[("LOT-PM8550-2611A", 1.0)],
        include_fatp=True,
        case_mode="healthy",
    )

    # Case 3: SPC Drift + Panel Cavity #2 Killer (1,600 units on 2026-11-23 DAY)
    _emit_cohort(
        cohort_tag="C3",
        prod_date="2026-11-23",
        shift="DAY",
        work_order_id="WO-202611-103",
        raw_part_code="MES-PCBA-16P",
        line_id="SMT-L01",
        count=1600,
        lot_weights=[("LOT-PM8550-2611A", 1.0)],
        include_fatp=False,
        case_mode="case3_cavity_drift",
    )

    # Case 1: True Material Killer — mixed control LOT-A (40%) vs defective LOT-B (60%)
    _emit_cohort(
        cohort_tag="C1S1",
        prod_date="2026-11-24",
        shift="NIGHT",
        work_order_id="WO-202611-105",
        raw_part_code="MB-PRO-V2",
        line_id="SMT-L01",
        count=1000,
        lot_weights=[("LOT-PM8550-2611A", 0.40), ("LOT-PM8550-2611B", 0.60)],
        include_fatp=False,
        case_mode="case1_bad_lot_smt",
    )
    _emit_cohort(
        cohort_tag="C1S2",
        prod_date="2026-11-25",
        shift="DAY",
        work_order_id="WO-202611-106",
        raw_part_code="PCBA-NOVAX-STD",
        line_id="SMT-L01",
        count=400,
        lot_weights=[("LOT-PM8550-2611A", 0.35), ("LOT-PM8550-2611B", 0.65)],
        include_fatp=False,
        case_mode="case1_bad_lot_smt",
    )
    _emit_cohort(
        cohort_tag="C1F",
        prod_date="2026-11-26",
        shift="DAY",
        work_order_id="WO-202611-108",
        raw_part_code="FG-NX16P",
        line_id="FATP-L01",
        count=1000,
        lot_weights=[("LOT-PM8550-2611A", 0.40), ("LOT-PM8550-2611B", 0.60)],
        include_fatp=True,
        case_mode="case1_bad_lot_fatp",
    )

    # Case 2: Measurement / Fixture False-Kill Trap (1,600 units on 2026-11-27 DAY)
    _emit_cohort(
        cohort_tag="C2F",
        prod_date="2026-11-27",
        shift="DAY",
        work_order_id="WO-202611-107",
        raw_part_code="FG-NX16S",
        line_id="FATP-L01",
        count=1600,
        lot_weights=[("LOT-PM8550-2611A", 0.55), ("LOT-PM8550ALT-2611A", 0.45)],
        include_fatp=True,
        case_mode="case2_fixture_killer",
    )
