"""Diverse smartphone manufacturing text corpus (v1.1):
- 6 OEM Equipment Manuals (.md) + 1 real PDF quick-reference manual (.pdf)
- 4 Component Datasheets (.md) + 1 plain-text safety spec (.txt)
- 4 Shift Handover Logs & 8D Quality Reports (.md)
- Structured Equipment Parameter Specifications (gold.dim_equipment_spec)
  bridging OEM manuals with Agent queries and v1.2 Flink real-time anomaly rules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dataagent_ontology.config import PROJECT_ROOT

KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge"

# Structured OEM parameter redlines (shared by Agent query_equipment_spec AND v1.2 Flink rules!)
EQUIPMENT_SPEC_ROWS: list[dict[str, Any]] = [
    {
        "spec_id": "SPEC-RF01-Z4TEMP",
        "machine_id": "SMT-L01-RF01",
        "param_name": "zone4_temp_c",
        "display_name": "回流焊温区4峰值温度",
        "unit": "°C",
        "normal_min": 242.0,
        "normal_max": 248.0,
        "alarm_low": 237.0,
        "alarm_high": 253.0,
        "alarm_code": "ALM-TEMP-05",
        "spare_part_code": "SP-TC-K104",
        "spare_part_name": "K型高温热电偶探头 / 固态继电器 SP-SSR-40A",
        "source_doc_id": "MAN-RF-HELLER1913",
    },
    {
        "spec_id": "SPEC-RF01-O2",
        "machine_id": "SMT-L01-RF01",
        "param_name": "n2_oxygen_ppm",
        "display_name": "炉膛氮气氧含量",
        "unit": "ppm",
        "normal_min": 100.0,
        "normal_max": 600.0,
        "alarm_low": None,
        "alarm_high": 800.0,
        "alarm_code": "ALM-TEMP-05",
        "spare_part_code": "SP-FLX-22",
        "spare_part_name": "氮气助焊剂冷凝滤芯",
        "source_doc_id": "MAN-RF-HELLER1913",
    },
    {
        "spec_id": "SPEC-MNT01-VAC",
        "machine_id": "SMT-L01-MNT01",
        "param_name": "nozzle_vacuum_kpa",
        "display_name": "3号贴装头空吸真空负压",
        "unit": "kPa",
        "normal_min": -85.0,
        "normal_max": -65.0,
        "alarm_low": None,
        "alarm_high": -50.0,
        "alarm_code": "ALM-VAC-03",
        "spare_part_code": "CN040",
        "spare_part_name": "CN040吸嘴与微型滤芯 / 真空电磁阀 SP-VALVE-V3",
        "source_doc_id": "MAN-MNT-ASMPT-TX",
    },
    {
        "spec_id": "SPEC-SPI01-VOL",
        "machine_id": "SMT-L01-SPI01",
        "param_name": "solder_paste_volume_pct",
        "display_name": "细间距焊盘锡膏体积占比",
        "unit": "%",
        "normal_min": 80.0,
        "normal_max": 120.0,
        "alarm_low": 65.0,
        "alarm_high": 135.0,
        "alarm_code": "ALM-SPI-02",
        "spare_part_code": "SP-WIPE-ROLL",
        "spare_part_name": "DEK 钢网无尘擦拭纸卷",
        "source_doc_id": "MAN-SPI-DEK-NEO",
    },
    {
        "spec_id": "SPEC-AOI01-SHIFT",
        "machine_id": "SMT-L01-AOI01",
        "param_name": "pmic_consecutive_defects",
        "display_name": "PMIC位号连续不良板数",
        "unit": "boards",
        "normal_min": 0.0,
        "normal_max": 1.0,
        "alarm_low": None,
        "alarm_high": 5.0,
        "alarm_code": "ALM-AOI-09",
        "spare_part_code": "SP-LED-COAX",
        "spare_part_name": "3D结构光同轴光源模组",
        "source_doc_id": "MAN-AOI-KOHYOUNG",
    },
    {
        "spec_id": "SPEC-DSP01-PRESS",
        "machine_id": "FATP-L01-DSP01",
        "param_name": "dispense_backpressure_mpa",
        "display_name": "点胶阀背压",
        "unit": "MPa",
        "normal_min": 0.32,
        "normal_max": 0.38,
        "alarm_low": 0.27,
        "alarm_high": 0.43,
        "alarm_code": "ALM-DSP-04",
        "spare_part_code": "SP-SEAL-P09",
        "spare_part_name": "Nordson 点胶阀氟橡胶密封圈",
        "source_doc_id": "MAN-DSP-NORDSON",
    },
    {
        "spec_id": "SPEC-FCT01-CURR",
        "machine_id": "FATP-L01-FCT01",
        "param_name": "fct_static_current_ma",
        "display_name": "整机首次上电静态电流",
        "unit": "mA",
        "normal_min": 120.0,
        "normal_max": 320.0,
        "alarm_low": None,
        "alarm_high": 850.0,
        "alarm_code": "ALM-FCT-11",
        "spare_part_code": "SP-PIN-FCT88",
        "spare_part_name": "Keysight 镀金测试探针模组",
        "source_doc_id": "MAN-FCT-KEYSIGHT",
    },
]

# Relative path under data/knowledge/ -> content
KNOWLEDGE_MARKDOWN_DOCS: dict[str, str] = {
    # ==================================================================
    # 1. OEM Equipment Manuals (EQUIPMENT_MANUAL)
    # ==================================================================
    "manuals/MAN-RF-HELLER1913.md": """---
doc_id: MAN-RF-HELLER1913
title: Heller 1913 MK5 十温区氮气回流焊炉设备使用说明书
doc_type: EQUIPMENT_MANUAL
version: "5.2"
summary: 完整列出 SMT-L01-RF01（Heller 1913 MK5）额定电气参数、10温区工艺窗口、安全联锁以及热电偶/固态继电器原厂备件料号。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-TEMP-05]
---

# MAN-RF-HELLER1913：Heller 1913 MK5 十温区氮气回流焊炉使用说明书

## 1. 设备铭牌与额定电气参数
- **设备型号**：Heller 1913 MK5（对应产线资产 `SMT-L01-RF01`）
- **加热温区**：上 10 / 下 10 独立热风循环温区 + 3 段水冷冷却区
- **额定总功率**：**42 kW**（稳态运行功耗约 14.5 kW），三相 380V / 50Hz
- **链速范围**：30 – 150 cm/min（NovaX 主板标准链速 **85 cm/min**）
- **最大 PCB 宽度**：508 mm，轨距自动调节精度 ±0.1 mm

## 2. 温区工艺红线与联锁报警阈值
- **温区 4（峰值回流区）正常窗口**：242°C – 248°C（目标 245°C ± 3°C）；偏离超过 ±8°C（> 253°C 或 < 237°C）硬件联锁触发 `ALM-TEMP-05` 并禁止进板。
- **炉膛氮气氧含量**：正常工作区间 100 – 600 ppm，告警红线 **800 ppm**。

## 3. 原厂关键备件清单与保养周期
| 备件编码 | 备件名称 | 适用部位 | 建议安全库存 | 更换/校准周期 |
| :--- | :--- | :--- | :---: | :--- |
| `SP-TC-K104` | K型高温铠装热电偶探头 | 温区 1–10 控温回路 | 6 支 | 每 6 个月标定，漂移 > 4°C 立即更换 |
| `SP-SSR-40A` | 40A 零交叉固态继电器 | 加热管驱动柜 | 4 只 | 每 24 个月预防性更换 |
| `SP-FLX-22` | 氮气助焊剂冷凝收集滤芯 | 助焊剂过滤箱 | 10 套 | 每 30 天清洗/更换 |
""",
    "manuals/MAN-MNT-ASMPT-TX.md": """---
doc_id: MAN-MNT-ASMPT-TX
title: ASMPT SIPLACE TX2i 高速贴片机技术参数与备件手册
doc_type: EQUIPMENT_MANUAL
version: "4.0"
summary: 说明 SMT-L01-MNT01 理论贴装速度、最小元器件尺寸（0201）、真空负压传感红线及 CN040 吸嘴/电磁阀备件清单。
linked_failure_modes: [FM-PICK-THROW]
linked_machines: [SMT-L01-MNT01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD, MAT-CAP-0201, MAT-IC-PM8550]
linked_alarms: [ALM-VAC-03]
---

# MAN-MNT-ASMPT-TX：ASMPT SIPLACE TX2i 高速贴片机技术参数与备件手册

## 1. 核心性能规格
- **资产编号**：`SMT-L01-MNT01`
- **理论最高贴装速度**：**78,000 CPH**（芯片每小时），手机主板实测产能 52,000 CPH
- **贴装精度**：±25 μm @ 3σ，支持最小 **0201 公制**（`MAT-CAP-0201`）至 QFN/BGA 芯片
- **气源要求**：干燥洁净压缩空气 0.55 MPa – 0.65 MPa

## 2. 真空系统参数与原厂备件
- **正常空吸负压**：-85 kPa 至 -65 kPa；当负压弱于 **-50 kPa** 时自动触发 `ALM-VAC-03`。
- **关键易损备件**：
  - `CN040`：3 号贴装头微型吸嘴（每 7 天或 50 万次取料更换滤芯）；
  - `CN065`：PMIC/QFN 芯片专用吸嘴；
  - `SP-VALVE-V3`：高速真空电磁阀模块（额定响应时间 ≤ 8 ms）。
""",
    "manuals/MAN-SPI-DEK-NEO.md": """---
doc_id: MAN-SPI-DEK-NEO
title: DEK NeoHorizon 锡膏印刷机操作说明与精度参数手册
doc_type: EQUIPMENT_MANUAL
version: "3.1"
summary: 说明 SMT-L01-SPI01 对位精度、刮刀压力设定范围、锡膏体积报警红线及钢网无尘擦拭耗材规格。
linked_failure_modes: [FM-SOLDER-BRIDGE]
linked_machines: [SMT-L01-SPI01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-SPI-02]
---

# MAN-SPI-DEK-NEO：DEK NeoHorizon 锡膏印刷机操作说明与精度参数手册

## 1. 核心机械与工艺参数
- **资产编号**：`SMT-L01-SPI01`
- **重复对位精度**：**±12.5 μm @ 6σ**
- **刮刀压力区间**：6.0 – 7.0 kg（标准 6.5 kg），脱模速度 1.5 mm/s
- **锡膏体积控制红线**：正常 80% – 120%，超过 **135%** 或低于 **65%** 触发 `ALM-SPI-02`。

## 2. 备件与耗材
- `SP-WIPE-ROLL`：450 mm 宽钢网专用无尘擦拭纸卷；
- `SP-SQUEEGEE-45`：45° 不锈钢刮刀片（每 100 万次印刷检查刃口磨损）。
""",
    "manuals/MAN-AOI-KOHYOUNG.md": """---
doc_id: MAN-AOI-KOHYOUNG
title: KohYoung Zenith 3D AOI 光学检测机参数说明与光源保养手册
doc_type: EQUIPMENT_MANUAL
version: "2.8"
summary: 规定 SMT-L01-AOI01 的 3D 结构光光学分辨率、PMIC 连续报警触发机制与光源标定备件。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-AOI01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD, MAT-IC-PM8550]
linked_alarms: [ALM-AOI-09]
---

# MAN-AOI-KOHYOUNG：KohYoung Zenith 3D AOI 光学检测机参数说明

## 1. 光学检测规格
- **资产编号**：`SMT-L01-AOI01`
- **光学分辨率**：**10 μm / pixel**，配备 8 方向摩尔条纹 3D 投影系统
- **连续不良联锁**：同一位号（如 PMIC `U1401`/`U1402`）连续 **5 片** 主板检出立碑、偏移或润湿高度 < 25% 时，强制触发 `ALM-AOI-09` 并暂停上游传送带。

## 2. 关键备件
- `SP-LED-COAX`：3D 结构光同轴 LED 光源模组（额定寿命 20,000 小时，每季度执行一次白平衡与高度标准块标定）。
""",
    "manuals/MAN-DSP-NORDSON.md": """---
doc_id: MAN-DSP-NORDSON
title: Nordson Spectrum II 中框点胶贴合机设备说明书
doc_type: EQUIPMENT_MANUAL
version: "2.4"
summary: 说明 FATP-L01-DSP01 压电喷射阀背压控制参数、胶路温控要求与密封圈备件型号。
linked_failure_modes: [FM-SEAL-GAP]
linked_machines: [FATP-L01-DSP01]
linked_parts: [PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: [ALM-DSP-04]
---

# MAN-DSP-NORDSON：Nordson Spectrum II 中框点胶贴合机设备说明书

## 1. 技术规格与控制阈值
- **资产编号**：`FATP-L01-DSP01`
- **点胶阀类型**：压电非接触式精密喷射阀，最小胶线宽度 0.35 mm
- **背压正常区间**：**0.32 – 0.38 MPa**；超出 0.27 – 0.43 MPa 触发 `ALM-DSP-04`
- **胶阀预热温度**：35°C ± 1°C

## 2. 易损备件
- `SP-SEAL-P09`：点胶阀氟橡胶密封圈（每 14 天停机保养检查，出现渗胶立即更换）；
- `SP-NOZZLE-025`：0.25 mm 碳化钨点胶喷嘴。
""",
    "manuals/MAN-FCT-KEYSIGHT.md": """---
doc_id: MAN-FCT-KEYSIGHT
title: Keysight 整机功能测试台（FCT-01）电气规格与保护阈值手册
doc_type: EQUIPMENT_MANUAL
version: "3.0"
summary: 明确 FATP-L01-FCT01 程控电源供电精度、静态电流分级判定区间与探针寿命管理。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [FATP-L01-FCT01]
linked_parts: [PHONE-NOVAX-PRO, PHONE-NOVAX-STD, MAT-IC-PM8550]
linked_alarms: [ALM-FCT-11]
---

# MAN-FCT-KEYSIGHT：Keysight 整机功能测试台（FCT-01）规格说明书

## 1. 供电与过流保护阈值
- **资产编号**：`FATP-L01-FCT01`
- **程控直流电源**：0 – 12V / 5A，电流采样精度 ±0.5 mA
- **首次上电静态电流判定**：
  - 正常区间：**120 – 320 mA**；
  - 软性异常（400 – 600 mA）：多为 OLED 屏幕排线扣合微短路；
  - 硬件过流保护红线：**> 850 mA** 立即切断供电并上报 `ALM-FCT-11`（指向主板 PMIC 击穿）。

## 2. 备件管理
- `SP-PIN-FCT88`：镀金弹簧测试探针模组，额定按压寿命 **100,000 次**，到期强制整排更换。
""",

    # ==================================================================
    # 2. Component Datasheets (COMPONENT_DATASHEET)
    # ==================================================================
    "datasheets/DS-IC-PM8550.md": """---
doc_id: DS-IC-PM8550
title: 旗舰电源管理芯片 PMIC-8550（MAT-IC-PM8550）元器件规格书 Datasheet
doc_type: COMPONENT_DATASHEET
version: "1.6"
summary: 定义 PMIC-8550 的封装尺寸（QFN-64）、绝对最大耐压/结温、无铅回流耐温上限与 MSL-3 湿敏管控参数。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-RF01]
linked_parts: [MAT-IC-PM8550, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# DS-IC-PM8550：PMIC-8550（MAT-IC-PM8550）芯片 Datasheet

## 1. 封装与极限电气参数
- **黄金料号**：`MAT-IC-PM8550`（老 MES 别名：`MES-PM8550-V1`、`ERP-PM8550-OLD`）
- **封装形态**：**QFN-64（7.0 mm × 7.0 mm，引脚间距 0.4 mm）**
- **输入耐压绝对最大值**：**5.5 V**（推荐工作电压 3.4 V – 4.5 V）
- **最高结温（Tj_max）**：**125°C**
- **正常待机静态电流**：180 mA（含外围供电轨）

## 2. 焊接与湿敏可靠性规格
- **湿敏等级**：**MSL-3**（车间 ≤ 30°C / 60%RH 暴露上限 **168 小时**；超期烘烤 125°C × 12 小时）
- **无铅回流焊峰值耐温上限**：**260°C（持续 ≤ 30 秒）**，最多允许经过 3 次无铅回流
- **引脚镀层**：雾锡（Matte Sn），若真空防潮袋漏气受潮，焊盘极易氧化发黑导致润湿失效
""",
    "datasheets/DS-IC-PM8550-ALT.md": """---
doc_id: DS-IC-PM8550-ALT
title: 二供电源管理芯片 PMIC-8550R（MAT-IC-PM8550-ALT）兼容规格书
doc_type: COMPONENT_DATASHEET
version: "1.0"
summary: 华瑞微电二供芯片 PMIC-8550R 与主料 PMIC-8550 的 Pin-to-Pin 电气/封装兼容对比与丝印识别差异说明。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550-ALT, MAT-IC-PM8550]
linked_alarms: []
---

# DS-IC-PM8550-ALT：二供芯片 PMIC-8550R（MAT-IC-PM8550-ALT）兼容规格书

## 1. 与主料 PMIC-8550 的兼容性对比
- **供应商**：华瑞微电（二供），获批变更单号 **`ECN-2026-088`**
- **封装与管脚**：QFN-64（7.0 mm × 7.0 mm）**100% Pin-to-Pin 兼容**，无需修改 PCB 焊盘与钢网开孔
- **湿敏与回流耐温**：同为 MSL-3 / 峰值耐温 260°C，可直接沿用现有回流焊炉温曲线
- **唯一产线识别差异**：芯片顶面激光丝印为 **`8550R`**，在 `SMT-L01-MNT01` 视觉识别程序与 MES 防错中必须切换绑定模板 `ALT-PM8550R`
""",
    "datasheets/DS-IC-SOC9400.md": """---
doc_id: DS-IC-SOC9400
title: 主控 SoC 芯片 X9400（MAT-IC-SOC9400）FCBGA 封装与焊接规格书
doc_type: COMPONENT_DATASHEET
version: "2.0"
summary: 规定旗舰机专属主控芯片 X9400 的 FCBGA-1024 封装翘曲上限、SAC305 焊球工艺与 X-Ray 空洞率红线。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [MAT-IC-SOC9400, PCBA-NOVAX-PRO]
linked_alarms: [ALM-TEMP-05]
---

# DS-IC-SOC9400：主控 SoC 芯片 X9400（MAT-IC-SOC9400）封装规格书

## 1. 封装与 BGA 焊接要求
- **封装形态**：**FCBGA-1024**（14.0 mm × 14.0 mm），焊球合金 SAC305
- **高温共面度/最大翘曲度**：在 245°C 回流峰值温度下芯片翘曲不得超过 **0.08 mm**；若回流焊温区 4 超温（> 253°C），芯片翘曲加剧极易诱发四角焊球枕头效应（`FM-BGA-COLD-SOLDER`）
- **X-Ray 验收红线**：单个焊球空洞面积占比必须 **< 15%**
""",
    "datasheets/DS-MOD-OLED67.md": """---
doc_id: DS-MOD-OLED67
title: 6.7英寸 LTPO OLED 屏幕模组（MOD-OLED-67）机械与 ESD 规格书
doc_type: COMPONENT_DATASHEET
version: "1.4"
summary: 规定 OLED 屏幕模组的刷新率功耗、FPC 排线弯折半径红线与静电防护（ESD）接触放电等级。
linked_failure_modes: []
linked_machines: [FATP-L01-DSP01, FATP-L01-FCT01]
linked_parts: [MOD-OLED-67, MAT-FPC-DISP01, PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: []
---

# DS-MOD-OLED67：6.7英寸 LTPO OLED 屏幕模组规格书

## 1. 机械装配与 ESD 防护红线
- **面板规格**：6.7 英寸 1–120Hz LTPO AMOLED，典型点亮电流 240 mA
- **FPC 排线（`MAT-FPC-DISP01`）弯折限制**：最小静态弯折半径 **1.2 mm**，严禁 180° 死折
- **ESD 静电防护等级**：接触放电 **±4 kV** / 空气放电 ±8 kV，装配工位离子风机残余电压必须 < ±50 V
- **BTB 连接器扣合力**：15 N – 20 N（须使用防静电硅胶压棒）
""",

    # ==================================================================
    # 3. Shift Handover Logs & 8D Quality Reports (SHIFT_LOG_8D)
    # ==================================================================
    "shift_logs/LOG-SHIFT-20261122-NIGHT.md": """---
doc_id: LOG-SHIFT-20261122-NIGHT
title: SMT-L01 产线 2026-11-22 夜班交接班手记（回流焊早期弱信号）
doc_type: SHIFT_LOG_8D
version: "1.0"
summary: 记录 11 月 23 日回流焊正式报警前一天夜班发现的温区4热电偶跳动早期征兆，以及备件库 SP-TC-K104 仅剩 2 支的库存预警。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO]
linked_alarms: [ALM-TEMP-05]
---

# LOG-SHIFT-20261122-NIGHT：SMT-L01 2026-11-22 夜班工程交接班手记

## 1. 设备早期异常弱信号（未触发报警）
- **记录人**：夜班 ME 工程师 王工（2026-11-23 07:45 交班）
- **异常观察**：02:30 巡检回流焊炉 `SMT-L01-RF01` 曲线监控界面时，发现**温区 4 热电偶读数偶发正向跳动 +3.5°C（最高瞬时 248.5°C）**，持续约 20 秒后自行回落，尚未达到 `ALM-TEMP-05`（±8°C）联锁停机阈值。
- **风险与备件提醒**：怀疑温区 4 的 K 型热电偶探头（`SP-TC-K104`）存在老化漂移迹象；查询线边备件柜发现 **`SP-TC-K104` 仅剩 2 支**（低于安全库存 6 支）。建议 11 月 23 日白班重点盯防温区 4 并提前向采购申请补库。
""",
    "shift_logs/LOG-SHIFT-20261124-NIGHT.md": """---
doc_id: LOG-SHIFT-20261124-NIGHT
title: SMT-L01 产线 2026-11-24 夜班切批与异常爆发交接日志
doc_type: SHIFT_LOG_8D
version: "1.0"
summary: 记录贴片机从正常批次 LOT-PM8550-2611A 切换至让步接收批次 LOT-PM8550-2611B 后 1.5 小时内爆发 AOI 报警的全过程。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-AOI01]
linked_parts: [MAT-IC-PM8550, PCBA-NOVAX-PRO]
linked_alarms: [ALM-AOI-09]
---

# LOG-SHIFT-20261124-NIGHT：SMT-L01 2026-11-24 夜班切批交接日志

## 1. 切批时间线与现场现象
- **20:00**：工单 `WO-202611-105`（`PCBA-NOVAX-PRO`）在贴片机 `SMT-L01-MNT01` 耗尽芯源批次 `LOT-PM8550-2611A`，上线切换恒泰微电子来料批次 **`LOT-PM8550-2611B`**（IQC 备注为 `CONDITIONAL` 让步接收）。
- **21:35**：切批仅 1.5 小时后，`SMT-L01-AOI01` 开始在 `U1401/U1402` 位号密集检出 PMIC 立碑与虚焊，连续触发 `ALM-AOI-09`；同期主控 SoC 焊接良率保持 99.4% 无异常，初步排除炉温问题，锁定来料批次异常。
""",
    "shift_logs/RPT-8D-202611-PMIC.md": """---
doc_id: RPT-8D-202611-PMIC
title: 8D 质量改进报告（8D-202611-009）：PMIC-8550 批量虚焊与整机过流根因复盘
doc_type: SHIFT_LOG_8D
version: "1.1"
summary: 系统记录恒泰微电子批次 LOT-PM8550-2611B 导致主板虚焊和 FCT 过流的 8D 调查结论：D4 真空袋热封不良致受潮氧化，D5 强制 100% 润湿天平抽检并导入二供。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-AOI01, FATP-L01-FCT01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT, PCBA-NOVAX-PRO, PHONE-NOVAX-PRO]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# RPT-8D-202611-PMIC：8D 质量改进报告（报告号：8D-202611-009）

## 1. D3 临时围堵措施（Containment）
对恒泰微电子异常批次 `LOT-PM8550-2611B` 执行 WMS 冻结隔离（`QUARANTINE`），拦截在制工单 `WO-202611-105`、`WO-202611-106`、`WO-202611-108`，并按 `ECN-2026-088` 紧急切入华瑞微电二供批次 `LOT-PM8550ALT-2611A`。

## 2. D4 根本原因（Root Cause）与 D5 永久纠正措施
- **D4 根本原因**：供应商恒泰微电子（`SUP-A02`）出货包装线真空铝箔袋热封温度不足，导致该批次 30% 料盘微漏气，引发 MSL-3 器件受潮且雾锡引脚氧化发黑（50× 显微镜与润湿天平复测不合格）。
- **D5 永久纠正措施（PCA）**：
  1. 取消 `SUP-A02` 该料号的 `CONDITIONAL` IQC 免检让步通道，升级为 **每批 100% 真空度查验 + 润湿天平可焊性抽检**；
  2. 将二供 `MAT-IC-PM8550-ALT` 常规配额从 20% 提升至 **50%**，降低单一供应商断供风险。
""",
    "shift_logs/LOG-PM-CALIBRATION-202611.md": """---
doc_id: LOG-PM-CALIBRATION-202611
title: 2026年11月手机产线核心设备季度校准与计量台账
doc_type: SHIFT_LOG_8D
version: "1.0"
summary: 记录 SMT-L01 与 FATP-L01 共 6 台关键设备的计量校准到期日，标注 SMT-L01-RF01 热电偶校准即将到期。
linked_failure_modes: []
linked_machines: [SMT-L01-SPI01, SMT-L01-MNT01, SMT-L01-RF01, SMT-L01-AOI01, FATP-L01-DSP01, FATP-L01-FCT01]
linked_parts: []
linked_alarms: []
---

# LOG-PM-CALIBRATION-202611：2026年11月核心设备计量校准台账

## 1. 设备校准到期清单
- `SMT-L01-RF01`：上次热电偶标定 2026-05-25，**下次到期日 2026-11-25（已临期/逾期，需优先复校）**
- `SMT-L01-MNT01`：上次视觉与负压标定 2026-09-10，下次到期日 2027-03-10（正常）
- `SMT-L01-SPI01`：上次 3D 高度标定 2026-10-01，下次到期日 2027-01-01（正常）
- `SMT-L01-AOI01`：上次同轴光源白平衡标定 2026-10-15，下次到期日 2027-01-15（正常）
- `FATP-L01-DSP01`：上次背压传感标定 2026-09-20，下次到期日 2026-12-20（正常）
- `FATP-L01-FCT01`：上次程控电源精度标定 2026-08-15，下次到期日 2027-02-15（正常）
""",
}

# Plain-text (.txt) example demonstrating non-Markdown file ingestion
PLAIN_TEXT_DOCS: dict[str, str] = {
    "datasheets/DS-MOD-BAT5500.txt": """DOC_ID: DS-MOD-BAT5500
TITLE: 5500mAh 硅碳高密度电池模组（MOD-BAT-5500）安全装配与仓储参数
DOC_TYPE: COMPONENT_DATASHEET
LINKED_PARTS: MOD-BAT-5500, PHONE-NOVAX-PRO, PHONE-NOVAX-STD
LINKED_MACHINES: FATP-L01-DSP01, FATP-L01-FCT01

1. 电气与安全红线
- 标称电压：3.91 V，充电截止电压：4.50 V，额定容量：5500 mAh。
- 出厂仓储荷电状态（SOC）：严格控制在 35% - 45%，严禁满电长期存放。

2. FATP 产线装配防护规范
- 装配环境温度：15°C - 30°C，相对湿度 ≤ 65%RH。
- 严禁金属工具直接撬动电芯铝塑膜；单颗电芯跌落高度超过 50 cm 必须强制隔离报废，禁止流入整机工单。
"""
}


def _build_minimal_valid_pdf(lines: list[str]) -> bytes:
    """Create a real, minimal, standards-compliant PDF 1.4 document readable by pypdf."""
    # Escape PDF literal string chars
    escaped = [
        ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for ln in lines
    ]
    stream_cmds = ["BT", "/F1 11 Tf", "50 760 Td", "16 TL"]
    for idx, ln in enumerate(escaped):
        if idx == 0:
            stream_cmds.append(f"({ln}) Tj")
        else:
            stream_cmds.append(f"T* ({ln}) Tj")
    stream_cmds.append("ET")
    stream_data = ("\n".join(stream_cmds) + "\n").encode("ascii")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(stream_data)).encode("ascii") + b" >>\nstream\n" + stream_data + b"endstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def write_knowledge_corpus(target_dir: Path = KNOWLEDGE_DIR) -> list[Path]:
    """Write all 16 diverse industrial documents (.md, .txt, and real .pdf) to data/knowledge/."""
    written: list[Path] = []
    for rel_path, content in KNOWLEDGE_MARKDOWN_DOCS.items():
        path = target_dir / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.strip() + "\n", encoding="utf-8")
        written.append(path)

    for rel_path, content in PLAIN_TEXT_DOCS.items():
        path = target_dir / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.strip() + "\n", encoding="utf-8")
        written.append(path)

    # Real PDF Quick Reference Card for Heller 1913 MK5 Reflow Oven (parsed via pypdf!)
    pdf_path = target_dir / "manuals" / "MAN-RF-HELLER1913-QUICKREF.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = _build_minimal_valid_pdf(
        [
            "DOC_ID: MAN-RF-HELLER1913-QUICKREF",
            "TITLE: Heller 1913 MK5 Reflow Oven Emergency Quick Reference Card (PDF)",
            "DOC_TYPE: EQUIPMENT_MANUAL",
            "LINKED_MACHINES: SMT-L01-RF01",
            "LINKED_PARTS: PCBA-NOVAX-PRO, PCBA-NOVAX-STD",
            "LINKED_ALARMS: ALM-TEMP-05",
            "----------------------------------------------------------------",
            "1. Emergency Over-Temp Interlock (ALM-TEMP-05):",
            "   Zone 4 Peak Target: 245 C (+/- 3 C). Hard Alarm High: 253 C.",
            "   Max N2 Oxygen Limit: 800 ppm. Rated Power: 42 kW (380V 3-Phase).",
            "2. Certified OEM Spare Parts:",
            "   - K-Type Thermocouple Probe: SP-TC-K104 (min safety stock: 6 pcs)",
            "   - Solid State Relay 40A: SP-SSR-40A (replace every 24 months)",
            "   - Flux Condenser Filter: SP-FLX-22 (service every 30 days)",
            "3. Conveyor Belt Standard Speed for NovaX PCBA: 85 cm/min.",
        ]
    )
    pdf_path.write_bytes(pdf_bytes)
    written.append(pdf_path)

    return written
