---
doc_id: LOG-SHIFT-20261122-NIGHT
title: SMT-L01 产线 2026-11-22 夜班交接班手记（回流焊早期弱信号）
doc_type: SHIFT_LOG_8D
version: "1.0"
summary: 记录 11 月 23 日回流焊正式报警前一天夜班发现的温区4热电偶跳动早期征兆，以及备件库 SP-TC-K104 仅剩 2 支的库存预警。
linked_failure_modes: [FM-BGA-COLD-SOLDER]
linked_machines: [SMT-L01-RF01]
linked_parts: [PCBA-NOVAX-PRO]
linked_alarms: [ALM-TEMP-05]
---

# LOG-SHIFT-20261122-NIGHT：SMT-L01 2026-11-22 夜班工程交接班手记

## 1. 设备早期异常弱信号（未触发报警）
- **记录人**：夜班 ME 工程师 王工（2026-11-23 07:45 交班）
- **异常观察**：02:30 巡检回流焊炉 `SMT-L01-RF01` 曲线监控界面时，发现**温区 4 热电偶读数偶发正向跳动 +3.5°C（最高瞬时 248.5°C）**，持续约 20 秒后自行回落，尚未达到 `ALM-TEMP-05`（±8°C）联锁停机阈值。
- **风险与备件提醒**：怀疑温区 4 的 K 型热电偶探头（`SP-TC-K104`）存在老化漂移迹象；查询线边备件柜发现 **`SP-TC-K104` 仅剩 2 支**（低于安全库存 6 支）。建议 11 月 23 日白班重点盯防温区 4 并提前向采购申请补库。
