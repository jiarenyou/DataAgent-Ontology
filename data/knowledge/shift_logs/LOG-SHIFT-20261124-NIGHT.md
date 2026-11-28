---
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
