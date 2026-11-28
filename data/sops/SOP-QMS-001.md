---
doc_id: SOP-QMS-001
title: 智能手机工厂经营良率（FPY）与 OEE 指标口径治理规范
doc_type: QUALITY_GUIDE
version: "3.0"
summary: 正式发布全厂经营指标治理红线：FPY 必须仅统计正式量产 MP 且剔除 EVT/DVT/REWORK；OEE 与 MTBF 剔除计划保养和换线。
linked_failure_modes: []
linked_machines: []
linked_parts: []
linked_alarms: []
---

# SOP-QMS-001：智能手机工厂经营良率（FPY）与 OEE 指标口径治理规范

## 1. 一次良率（FPY）统计口径
全厂正式考核的一次良率（First Pass Yield）仅纳入 **正式量产工单（`order_type = 'MP'`）** 且必须排除 **返工单（`is_rework = TRUE`）**。工程验证阶段（`EVT`/`DVT`）因设计未冻结，其良率单独归档，严禁并入产线量产良率报表。

## 2. OEE 与非计划停机口径
计算设备综合效率（OEE）、MTBF 与非计划停机工时时，必须严格剔除周度计划保养（`PLANNED_PM`）和计划换线调机（`PLANNED_CHANGEOVER`），仅将突发异常故障（`UNPLANNED_FAULT`）计入设备停机损失。
