---
doc_id: SOP-PMIC-001
title: 电源管理芯片 PMIC-8550（MAT-IC-PM8550）湿敏管控与引脚氧化烘烤规程
doc_type: PROCESS_SPEC
version: "2.1"
summary: 规定 PMIC-8550 的 MSL-3 湿敏暴露时限、除湿烘烤温度时长，以及引脚氧化后的判定与报废红线。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01]
linked_parts: [MAT-IC-PM8550, MAT-IC-PM8550-ALT]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# SOP-PMIC-001：电源管理芯片 PMIC-8550 湿敏管控与引脚氧化烘烤规程

## 1. 湿敏等级与车间暴露红线
`MAT-IC-PM8550`（含老车间编码 `MES-PM8550-V1`）属于 **MSL-3（湿敏等级 3 级）** 关键器件：
- 真空防潮袋拆封后，在温度 ≤ 30°C、湿度 ≤ 60%RH 车间内的最大暴露寿命为 **168 小时**。
- 若湿度指示卡（HIC）10% 指示点变粉红，或车间暴露超时，上机前必须在防静电烤箱内执行 **125°C × 12 小时** 低温除湿烘烤。

## 2. 引脚氧化不可逆判定
如果来料批次经显微镜（50×）检查发现焊盘引脚发黑氧化或可焊性测试（润湿天平）不达标，**烘烤无法修复氧化层**，该批次（例如异常来料批次）必须判定为 `QUARANTINE` 隔离退供应商，严禁继续投产。
