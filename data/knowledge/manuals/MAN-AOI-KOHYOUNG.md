---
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
