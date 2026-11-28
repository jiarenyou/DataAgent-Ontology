---
doc_id: SOP-LOT-001
title: 来料批次质量异常紧急隔离（Quarantine）与在制工单拦截规程
doc_type: QUALITY_GUIDE
version: "2.0"
summary: 定义发现问题来料批次时的 4 步止损闭环：WMS 锁库、产线清尾、全量在制工单拦截与二供切料评估。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, FATP-L01-FCT01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# SOP-LOT-001：来料批次质量异常紧急隔离与在制工单拦截规程

## 1. 四步紧急止损闭环（SLA ≤ 2 小时）
一旦确认某一 `MaterialLot` 为批量不良根因，质量（PQE）与生产计划（PMC）须在 **2 小时内** 完成以下四步闭环：
1. **WMS 冻结锁库**：在仓储系统中将该批次状态更新为 `QUARANTINE`，禁止一切领料出库。
2. **产线清尾撤料**：立即暂停消耗该批次的贴片机台并撤下剩余料盘，贴红色隔离标签移入 MRB 隔离区。
3. **正向追溯拦截在制工单**：调取批次正向血缘，识别所有已消耗该批次且状态为 `IN_PROGRESS` 的 SMT 主板工单与下游 FATP 整机工单，按优先级（先 `P0` 后 `P1`）执行 100% 全检筛选或返工隔离。
4. **二供切料评估**：核查是否存在 `APPROVED` 状态的二供替代料及 `IQC = PASS` 备料库存，优先保障 `P0` 旗舰机型交期。
