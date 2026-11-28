---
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
