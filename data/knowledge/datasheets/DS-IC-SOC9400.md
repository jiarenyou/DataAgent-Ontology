---
doc_id: DS-IC-SOC9400
title: 主控 SoC 芯片 X9400（MAT-IC-SOC9400）FCBGA 封装与焊接规格书
doc_type: COMPONENT_DATASHEET
version: "2.0"
summary: 规定旗舰机专属主控芯片 X9400 的 FCBGA-1024 封装翘曲上限、SAC305 焊球工艺与 X-Ray 空洞率红线。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [MAT-IC-SOC9400, PCBA-NOVAX-PRO]
linked_alarms: [ALM-TEMP-05]
---

# DS-IC-SOC9400：主控 SoC 芯片 X9400（MAT-IC-SOC9400）封装规格书

## 1. 封装与 BGA 焊接要求
- **封装形态**：**FCBGA-1024**（14.0 mm × 14.0 mm），焊球合金 SAC305
- **高温共面度/最大翘曲度**：在 245°C 回流峰值温度下芯片翘曲不得超过 **0.08 mm**；若回流焊温区 4 超温（> 253°C），芯片翘曲加剧极易诱发四角焊球枕头效应（`FM-BGA-COLD-SOLDER`）
- **X-Ray 验收红线**：单个焊球空洞面积占比必须 **< 15%**
