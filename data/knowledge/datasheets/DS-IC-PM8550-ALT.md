---
doc_id: DS-IC-PM8550-ALT
title: 二供电源管理芯片 PMIC-8550R（MAT-IC-PM8550-ALT）兼容规格书
doc_type: COMPONENT_DATASHEET
version: "1.0"
summary: 华瑞微电二供芯片 PMIC-8550R 与主料 PMIC-8550 的 Pin-to-Pin 电气/封装兼容对比与丝印识别差异说明。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550-ALT, MAT-IC-PM8550]
linked_alarms: []
---

# DS-IC-PM8550-ALT：二供芯片 PMIC-8550R（MAT-IC-PM8550-ALT）兼容规格书

## 1. 与主料 PMIC-8550 的兼容性对比
- **供应商**：华瑞微电（二供），获批变更单号 **`ECN-2026-088`**
- **封装与管脚**：QFN-64（7.0 mm × 7.0 mm）**100% Pin-to-Pin 兼容**，无需修改 PCB 焊盘与钢网开孔
- **湿敏与回流耐温**：同为 MSL-3 / 峰值耐温 260°C，可直接沿用现有回流焊炉温曲线
- **唯一产线识别差异**：芯片顶面激光丝印为 **`8550R`**，在 `SMT-L01-MNT01` 视觉识别程序与 MES 防错中必须切换绑定模板 `ALT-PM8550R`
