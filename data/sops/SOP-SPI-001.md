---
doc_id: SOP-SPI-001
title: 锡膏印刷厚度偏移（ALM-SPI-02）与细间距连锡短路处置 SOP
doc_type: MAINTENANCE_SOP
version: "2.0"
summary: 规定 DEK 锡膏印刷机刮刀压力、钢网清洗周期及锡膏回温时效标准，防止细间距引脚连锡短路。
linked_failure_modes: [FM-SOLDER-BRIDGE]
linked_machines: [SMT-L01-SPI01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-SPI-02]
---

# SOP-SPI-001：锡膏印刷厚度偏移（ALM-SPI-02）与细间距连锡短路处置 SOP

## 1. 工艺窗口与异常特征
当 `SMT-L01-SPI01` 连续 3 板检测到锡膏体积超过标准值 **135%** 或偏移超限触发 `ALM-SPI-02`，将直接引发细间距 IC 引脚连锡短路（`FM-SOLDER-BRIDGE`）。

## 2. 关键参数与调整动作
- **刮刀压力**：标准设定 **6.5 kg**（允许范围 6.0 – 7.0 kg），印刷速度 35 mm/s。
- **钢网底部自动擦拭频率**：发生连锡预警时，将擦拭周期从每 10 板缩短至 **每 5 板执行一次“干擦+湿擦+真空吸”**。
- **锡膏开封与回温管控**：冷藏锡膏使用前须在室温回温 **4 小时**，开封上机后的有效印刷寿命不得超过 **8 小时**，超时必须强制报废更换新批次锡膏。
