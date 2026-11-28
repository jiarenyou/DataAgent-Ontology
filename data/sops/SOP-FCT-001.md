---
doc_id: SOP-FCT-001
title: 整机 FCT 上电过流保护（ALM-FCT-11）故障定位与上游追溯规范
doc_type: MAINTENANCE_SOP
version: "2.2"
summary: 规范 FATP 整机测试台触发上电过流保护时的静态电流特征判定，区分屏幕排线短路与主板 PMIC 击穿并联动上游批次追溯。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [FATP-L01-FCT01]
linked_parts: [PHONE-NOVAX-PRO, PCBA-NOVAX-PRO, MAT-IC-PM8550]
linked_alarms: [ALM-FCT-11]
---

# SOP-FCT-001：整机 FCT 上电过流保护（ALM-FCT-11）故障定位与上游追溯规范

## 1. 故障电流特征快速区分
当 `FATP-L01-FCT01` 整机测试台报 `ALM-FCT-11` 上电过流保护时，根据测试仪抓取的静态电流曲线快速定位：
- **电流 400 mA – 600 mA 波动**：多为 `MOD-OLED-67` 屏幕排线（`MAT-FPC-DISP01`）扣合歪斜导致的局部微短路，拆机重扣排线即可复测。
- **电流瞬间飙升 > 850 mA 并触发硬件锁死保护**：高度指向主板电源管理芯片 `MAT-IC-PM8550` 焊接短路或上电击穿（`FM-PMIC-DEFECT`）。

## 2. 上游联动止损要求
若单班因 > 850 mA 过流导致 `FATP-L01` 良率跌破 **92%**，测试工程师必须立刻查询当前整机工单（如 `WO-202611-108`）消耗的来料批次，并通知 SMT 产线与 SQE 联合冻结同批次芯片，严防不良品继续流出。
