---
doc_id: SOP-MNT-001
title: ASMPT 高速贴片机吸嘴真空负压异常（ALM-VAC-03）处置 SOP
doc_type: MAINTENANCE_SOP
version: "3.1"
summary: 规定高速贴片机吸嘴负压不足、抛料率飙升的负压阈值校验、CN040 吸嘴滤芯更换与真空电磁阀排查流程。
linked_failure_modes: [FM-PICK-THROW]
linked_machines: [SMT-L01-MNT01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD, MAT-CAP-0201]
linked_alarms: [ALM-VAC-03]
---

# SOP-MNT-001：ASMPT 高速贴片机吸嘴真空负压异常（ALM-VAC-03）处置 SOP

## 1. 触发标准
当 `SMT-L01-MNT01`（ASMPT 高速贴片机）任意贴装头触发 `ALM-VAC-03` 或单班抛料率超过 **0.35%** 时，启动本 SOP 排查 `FM-PICK-THROW`。

## 2. 核心检测阈值与耗材规格
- **标准真空负压阈值**：空吸状态下不弱于 **-65 kPa**；若负压弱于 -50 kPa 判定为气路堵塞或漏气。
- **易损吸嘴与滤芯型号**：3 号贴装头对应 **CN040 吸嘴**，内置微型海绵滤芯要求每 **7 天或 50 万次取料** 强制更换。

## 3. 排查步骤
1. 在设备维护界面运行真空自检（Vacuum Self-Test），定位负压跌落的吸嘴编号。
2. 拆卸对应吸嘴并放入超声波清洗机使用异丙醇清洗 **10 分钟**，吹干后更换全新滤芯。
3. 若更换吸嘴后负压仍高于 -50 kPa，检查对应通道真空电磁阀响应时间（标准 ≤ 8 ms），超标则更换阀组模块。
4. 恢复贴片后连续监控 20 片主板，确认抛料率回落至 **0.15% 以下**。
