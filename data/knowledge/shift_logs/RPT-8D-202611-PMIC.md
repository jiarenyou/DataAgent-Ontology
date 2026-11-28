---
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
