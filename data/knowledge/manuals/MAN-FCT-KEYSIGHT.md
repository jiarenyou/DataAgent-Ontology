---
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
