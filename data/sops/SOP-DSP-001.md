---
doc_id: SOP-DSP-001
title: 中框点胶机背压波动（ALM-DSP-04）与 IP68 气密性断胶处置 SOP
doc_type: MAINTENANCE_SOP
version: "1.9"
summary: 规定 Nordson 中框点胶机背压窗口、胶筒脱泡时长与 IP68 气密性抽检保压标准。
linked_failure_modes: [FM-SEAL-GAP]
linked_machines: [FATP-L01-DSP01]
linked_parts: [PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: [ALM-DSP-04]
---

# SOP-DSP-001：中框点胶机背压波动（ALM-DSP-04）与 IP68 气密性断胶处置 SOP

## 1. 点胶工艺窗口
`FATP-L01-DSP01`（Nordson 点胶贴合机）背压正常控制区间为 **0.32 MPa – 0.38 MPa**。当背压波动超过 ±0.05 MPa 触发 `ALM-DSP-04` 时，极易造成中框胶线断胶（`FM-SEAL-GAP`）。

## 2. 处置与气密性放行标准
1. 更换新胶筒后必须在离心脱泡机脱泡，并静置 **30 分钟** 消除微气泡。
2. 重新标定背压传感器，执行空打排胶 15 秒。
3. 恢复生产后随机抽检 **5 台整机** 执行 IP68 气密性测试：充气压力 **18 kPa**、保压 **30 秒**，压降 ≤ 15 Pa 方可放行。
