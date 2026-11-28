---
doc_id: DS-IC-PM8550
title: 旗舰电源管理芯片 PMIC-8550（MAT-IC-PM8550）元器件规格书 Datasheet
doc_type: COMPONENT_DATASHEET
version: "1.6"
summary: 定义 PMIC-8550 的封装尺寸（QFN-64）、绝对最大耐压/结温、无铅回流耐温上限与 MSL-3 湿敏管控参数。
linked_failure_modes: [FM-PMIC-DEFECT]
linked_machines: [SMT-L01-MNT01, SMT-L01-RF01]
linked_parts: [MAT-IC-PM8550, PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-AOI-09, ALM-FCT-11]
---

# DS-IC-PM8550：PMIC-8550（MAT-IC-PM8550）芯片 Datasheet

## 1. 封装与极限电气参数
- **黄金料号**：`MAT-IC-PM8550`（老 MES 别名：`MES-PM8550-V1`、`ERP-PM8550-OLD`）
- **封装形态**：**QFN-64（7.0 mm × 7.0 mm，引脚间距 0.4 mm）**
- **输入耐压绝对最大值**：**5.5 V**（推荐工作电压 3.4 V – 4.5 V）
- **最高结温（Tj_max）**：**125°C**
- **正常待机静态电流**：180 mA（含外围供电轨）

## 2. 焊接与湿敏可靠性规格
- **湿敏等级**：**MSL-3**（车间 ≤ 30°C / 60%RH 暴露上限 **168 小时**；超期烘烤 125°C × 12 小时）
- **无铅回流焊峰值耐温上限**：**260°C（持续 ≤ 30 秒）**，最多允许经过 3 次无铅回流
- **引脚镀层**：雾锡（Matte Sn），若真空防潮袋漏气受潮，焊盘极易氧化发黑导致润湿失效
