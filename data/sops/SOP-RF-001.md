---
doc_id: SOP-RF-001
title: 回流焊炉温区超温报警（ALM-TEMP-05）与 BGA 虚焊处置规范
doc_type: MAINTENANCE_SOP
version: "2.3"
summary: 针对 Heller 十温区回流焊炉温区 4 超温引发 BGA 虚焊的停机排查、炉温 Profile 复测与首件放行标准。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO, PCBA-NOVAX-STD]
linked_alarms: [ALM-TEMP-05]
---

# SOP-RF-001：回流焊炉温区超温报警（ALM-TEMP-05）与 BGA 虚焊处置规范

## 1. 适用范围与触发条件
本规范适用于 `SMT-L01` 产线十温区回流焊炉（`SMT-L01-RF01`，Heller 机型）。当温区 4 实测炉温偏离工艺设定值超过 ±8°C 触发 `ALM-TEMP-05` 严重报警时，必须立即暂停进板。

## 2. 工艺参数控制红线
- **温区 4 目标峰值温度**：245°C ± 3°C（无铅 SAC305 工艺）。
- **液相线以上时间（TAL）**：60s – 85s。
- **炉膛氮气氧含量控制**：必须严格低于 **800 ppm**，超出 1000 ppm 会显著加剧 BGA 焊球氧化与枕头效应（Head-in-Pillow, `FM-BGA-COLD-SOLDER`）。

## 3. 标准排查与恢复步骤
1. 立即执行炉内清板，对停留在回流区超过 15 秒的 `PCBA-NOVAX-PRO` / `PCBA-NOVAX-STD` 主板做全数 **X-Ray 复检**，严禁直接流入下游 FATP 组装线。
2. 检查温区 4 的 K 型热电偶接线与固态继电器（SSR）导通状态；若热电偶漂移 > 4°C，更换备件并重新零点标定。
3. 使用 6 通道测温板重测 10 温区实测炉温曲线（Profile），确认温区 4 回落至 245°C ± 3°C。
4. **复产首件放行标准**：连续试跑 **3 片首件主板**，经 X-Ray 抽检 BGA 空洞率 < 15% 且无枕头效应后，由工艺工程师签字放行恢复量产。
