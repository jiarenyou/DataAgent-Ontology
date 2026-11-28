---
doc_id: SOP-PM-001
title: SMT 产线周度计划保养（PLANNED_PM）与换线作业清单
doc_type: MAINTENANCE_SOP
version: "1.6"
summary: 规范 SMT-L01 周度 60 分钟计划保养与 30 分钟计划换线标准作业，明确该时段不计入非计划停机损失。
linked_failure_modes: []
linked_machines: [SMT-L01-SPI01, SMT-L01-MNT01, SMT-L01-RF01, SMT-L01-AOI01]
linked_parts: []
linked_alarms: []
---

# SOP-PM-001：SMT 产线周度计划保养（PLANNED_PM）与换线作业清单

## 1. 计划停机时间窗口
`SMT-L01` 每 3 天安排一次 **60 分钟** 计划性预防保养（`PLANNED_PM`），每 2 天安排一次 **30 分钟** 机型换线（`PLANNED_CHANGEOVER`）。在 SCADA 报工时必须准确选择对应计划停机类别，避免污染 MTBF 与非计划停机工时指标。
