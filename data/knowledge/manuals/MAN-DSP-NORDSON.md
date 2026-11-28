---
doc_id: MAN-DSP-NORDSON
title: Nordson Spectrum II 中框点胶贴合机设备说明书
doc_type: EQUIPMENT_MANUAL
version: "2.4"
summary: 说明 FATP-L01-DSP01 压电喷射阀背压控制参数、胶路温控要求与密封圈备件型号。
linked_failure_modes: [FM-SEAL-GAP]
linked_machines: [FATP-L01-DSP01]
linked_parts: [PHONE-NOVAX-PRO, PHONE-NOVAX-STD]
linked_alarms: [ALM-DSP-04]
---

# MAN-DSP-NORDSON：Nordson Spectrum II 中框点胶贴合机设备说明书

## 1. 技术规格与控制阈值
- **资产编号**：`FATP-L01-DSP01`
- **点胶阀类型**：压电非接触式精密喷射阀，最小胶线宽度 0.35 mm
- **背压正常区间**：**0.32 – 0.38 MPa**；超出 0.27 – 0.43 MPa 触发 `ALM-DSP-04`
- **胶阀预热温度**：35°C ± 1°C

## 2. 易损备件
- `SP-SEAL-P09`：点胶阀氟橡胶密封圈（每 14 天停机保养检查，出现渗胶立即更换）；
- `SP-NOZZLE-025`：0.25 mm 碳化钨点胶喷嘴。
