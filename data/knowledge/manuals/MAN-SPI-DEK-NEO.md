---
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
