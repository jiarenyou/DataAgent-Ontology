---
doc_id: SOP-AOI-001
title: AOI 连续检出 PMIC 焊盘立碑与虚焊（ALM-AOI-09）联合排查指南
doc_type: QUALITY_GUIDE
version: "2.5"
summary: 明确 AOI 检出 PMIC 区域批量焊接不良时，如何快速区分设备工艺故障与来料批次氧化（MaterialLot），并触发隔离与切料。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-AOI01, SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-AOI-09]
---

# SOP-AOI-001：AOI 连续检出 PMIC 焊盘立碑与虚焊（ALM-AOI-09）联合排查指南

## 1. 判定逻辑：区分“设备故障”还是“来料批次不良”
当 `SMT-L01-AOI01` 触发 `ALM-AOI-09`（连续 5 片主板在 PMIC 位号 `U1401/U1402` 检出立碑或焊锡润湿不良）时，严禁盲目调高回流焊温度，须按以下顺序判定：
1. **核对同板其他 BGA/芯片良率**：若主控 SoC（`MAT-IC-SOC9400`）与周边 0201 电容焊接正常、仅 PMIC 位号不良集中爆发，且 `SMT-L01-RF01` 炉温曲线正常，则高度怀疑为 **PMIC 来料引脚氧化或受潮（`FM-PMIC-DEFECT`）**。
2. **立即执行批次反向追溯**：通过 MES 上料防错记录核查 `SMT-L01-MNT01` 当班正在消耗的 `MaterialLot` 批次号，并对比同一料号不同来料批次的量产一次良率（FPY）。
3. **跨批次良率差红线**：一旦某来料批次的 FPY 较正常批次下跌超过 **5 个百分点**，必须立即按 `SOP-LOT-001` 启动来料批次隔离（Quarantine），并评估按 `ECN-2026-088` 切换二供替代料 `MAT-IC-PM8550-ALT`。
