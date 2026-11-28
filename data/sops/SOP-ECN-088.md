---
doc_id: SOP-ECN-088
title: 工程变更通知 ECN-2026-088：PMIC-8550 导入二供 PMIC-8550R 切换作业指导
doc_type: ECN_BULLETIN
version: "1.0"
summary: 详细说明 MAT-IC-PM8550 切换至二供替代料 MAT-IC-PM8550-ALT 的产线导入条件、免改项与 50 片首件试跑放行要求。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-RF01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: []
---

# SOP-ECN-088：PMIC-8550 导入二供 PMIC-8550R（MAT-IC-PM8550-ALT）切换作业指导

## 1. 变更结论与适用机型
经研发与可靠性验证，批准华瑞微电二供芯片 **`MAT-IC-PM8550-ALT`（PMIC-8550R）** 作为 `MAT-IC-PM8550` 的 **1 级优先替代料**，Pin-to-Pin 完全兼容，适用于 `PCBA-NOVAX-PRO`（位号 `U1401`、`U1402`，用量 2 颗）与 `PCBA-NOVAX-STD`（位号 `U1401`，用量 1 颗）。

## 2. 产线快速切料核对清单（应急切料必读）
1. **无需变更钢网，无需调整回流焊（`SMT-L01-RF01`）炉温曲线**，可实现 30 分钟内快速切料。
2. 贴片机（`SMT-L01-MNT01`）需在 MES 上料防错系统切换替代料 BOM 绑定，并核对视觉识别料号模板 `ALT-PM8550R`。
3. **小批首件验证红线**：切换首批二供来料（如 `LOT-PM8550ALT-2611A`）上机后，须先试跑 **50 片主板**，要求 AOI 首检一次良率 **≥ 98.0%** 且抽检 5 片 X-Ray 无空洞超标，即可全面切换恢复量产。
