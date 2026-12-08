---
slug: 06-actions-streaming
order: 6
group: 核心模块指南
title: 受控动力学写回与实时 SPC 遥测流
summary: 学会安全执行 5 类工业写回提案与一键双库回滚，并掌握 Redpanda + Flink 实时遥测流与 Nelson 规则漂移预警的启停和调整。
primary_action_label: 查看审批台与写回审计
primary_action_href: /?ws=runtime&tab=actions
---

# 受控动力学写回与实时 SPC 遥测流

## 一、目的：把 AI 建议变成“安全可执行”与“事前能预警”

一个只会读数据、写分析报告的 AI 只能算半个系统；真正的工业智能决策平台必须解决后半程的两个硬问题：

1. **受控动力学写回（Kinetic Actions）**：如何让 AI 帮工程师起草隔离批次、拦截单机 SN、下线异常治具、切换二供替代料、派发维修单，**同时确保绝不越权自动执行、执行前经过前置条件门禁、执行后如果现场变化还能一键无损回滚**？
2. **事前实时预警（Stateful SPC）**：传统阈值告警只有在回流焊温度冲破 `253°C` 红线后才响，此时可能已经烤坏了几十片主板。如何结合实时流计算与统计学过程控制（`Cp/Cpk` + Nelson 规则），在温度**尚未越限但持续向一侧漂移**时提前吹哨并点亮数字孪生图谱？

## 二、动作：审批写回、双库回滚与实时流演练

### 模块 A：受控动作审批与一键回滚

:::try{label="去受控动作审批台实操 →" href="/?ws=runtime&tab=actions"}
可查看全部 `PENDING_CONFIRMATION`、`EXECUTED`、`REJECTED`、`ROLLED_BACK` 提案列表，支持一键批准、驳回写理由与双库回滚。
:::

1. **核对提案详情**：点击任意待审提案（例如 `hold_unit_sns` 或 `disable_test_fixture`），查看系统自动填充的目标对象与 JSON 参数。
2. **批准并双库写回**：点击 **「批准并双库写回」**，系统同步修改 PostgreSQL 业务表和 Neo4j 对应节点状态，并在 `audit.action_proposals` 留下审批人、时间戳与执行前状态快照。
3. **验证双库状态**：切回 **「本体图谱」** 页签，可以看到对应来料批次或治具槽位节点状态已实时更新。
4. **一键安全回滚**：点击已执行提案上的 **「一键回滚」**，PostgreSQL 与 Neo4j 会同时还原为写回前的快照状态，提案状态变为 `ROLLED_BACK`。

命令行同样完整支持全生命周期操作：

```bash
# 查看提案列表
uv run --offline dao actions

# 审批通过某条提案
uv run --offline dao approve-action ACT-LQ-XXXXXXXX --approver "pqe_zhang"

# 一键回滚已执行的提案（PG + Neo4j 双库还原）
uv run --offline dao rollback-action ACT-LQ-XXXXXXXX --reason "复测确认误报，恢复原状态"
```

### 模块 B：一键启停实时流引擎与模拟 SPC 漂移

:::try{label="去实时遥测流面板演练漂移告警 →" href="/?ws=runtime&tab=stream"}
支持先在右上角点击「实时流：已关闭 · 开启」拉起 Redpanda + Flink，也可直接点击模拟按钮注入故障与软漂移事件。
:::

1. **按需开启实时流**：在工作台顶栏右上角点击 **实时流开关**（约 5–10 秒拉起 Redpanda + Flink 集群；不用时再点一次即可关闭并释放约 2.4 GB 内存）。
2. **注入炉温漂移事件**：在「实时遥测流」页签点击模拟按钮，或在命令行执行：
   ```bash
   # 模拟回流焊温区4 连续软漂移（触发 Nelson R2/R3 预警）
   uv run --offline dao stream-sim --fault reflow_spc_drift --ticks 12
   ```
3. **观察三端联动效果**：
   - 实时流面板出现 SPC `Cpk` 下降与 Nelson 规则告警记录；
   - `gold.fact_spc_events` 持久化记录本次漂移窗口；
   - 切到「本体图谱」，可以看到回流焊机台 `SMT-L01-RF01` 节点状态动态标红报警。

## 三、原理：两阶段事务回滚与有状态 SPC 状态机

### 1. 5 类声明式动作与双库补偿回滚

在 `ontology/actions.yaml` 与 `src/dataagent_ontology/knowledge_store/action_store.py` 中，5 类工业动作采用统一的**两阶段状态机 + 前置门禁 + 快照补偿**机制：

| 动作名称 | 目标对象 | PG Gold 副作用 | Neo4j 图谱副作用 | 支持回滚 |
| :--- | :--- | :--- | :--- | :---: |
| `hold_unit_sns` | `UnitSN` | 更新 `dim_unit_sn.quality_status='HOLD'` 并写 `ops_sn_holds` | 更新对应批次/工单 Hold 审计汇总 | 是 |
| `disable_test_fixture` | `FixtureSlot` | 更新 `dim_fixture_slot.status='LOCKED'` 并写 `ops_fixture_locks` | 更新 `FixtureSlot.status='LOCKED'` | 是 |
| `activate_second_source` | `Part` | 校验 ECN 已批准 & 备料 IQC PASS，写二供切料单 | 关联替代料启用状态 | 是 |
| `quarantine_material_lot` | `MaterialLot` | 更新 `dim_material_lot.iqc_status='QUARANTINE'` | 标红批次并落库 `CONFIRMED` 归因边 | 是 |
| `create_maintenance_ticket` | `Machine` | 写入 `ops_maintenance_tickets`（`OPEN`） | 创建 `MaintenanceTicket` 节点与关联边 | 是 |

**回滚原理**：执行 `approve_proposal` 时，在修改业务表前先把受影响记录的原字段（如每个 `UnitSN` 原来的 `quality_status` 与 `current_stage`）完整写入 `rollback_snapshot_json`；触发 `rollback_proposal` 时逐条恢复 PG 原值并撤销 Neo4j 状态/边变更，实现无损补偿。

### 2. 有状态 SPC 引擎（Cp / Cpk + Nelson Rules 1/2/3）

相比简单的 `if temp > 253: alert()` 硬阈值，本项目在 `src/dataagent_ontology/streaming/spc_engine.py` 中实现了经典制造统计学过程控制（SPC）：
- **$C_p$ / $C_{pk}$ 过程能力指数**：综合评估均值偏离中心线程度与方差离散度，当 $C_{pk} < 1.20$ 时即发出过程能力预警；
- **Nelson Rule 1**：单点超出 $\mu \pm 3\sigma$；
- **Nelson Rule 2**：连续 9 个点落在中心线同一侧（即使全在规格上下限内，也说明温控已发生系统性偏移）；
- **Nelson Rule 3**：连续 6 个点呈单调递增或单调递减趋势（捕获加热棒老化或温区持续漂移）。

:::tech{name="Redpanda + Apache Flink 1.20 + Stateful SPC" role="Kafka 兼容事件总线、窗口流处理与过程能力监控" url="https://docs.redpanda.com/" repo="https://github.com/redpanda-data/redpanda" files="infra/flink/telemetry_monitor.sql, src/dataagent_ontology/streaming/spc_engine.py, src/dataagent_ontology/streaming/iot_producer.py, src/dataagent_ontology/streaming/stream_processor.py"}
Redpanda 省去了传统 Kafka 复杂的 ZooKeeper 运维负担；Flink SQL 负责 1 分钟滚动窗口计算；Python SPC 引擎补充了精细的 Nelson 趋势规则检测并写入 `gold.fact_spc_events`。
:::

## 四、调整：自定义动作规则与 SPC 阈值

### 第一层：配置级调整
- **修改动作前置校验说明与参数枚举**：编辑 `ontology/actions.yaml`（如增加维修优先级或调整说明），运行 `uv run --offline dao validate-ontology` 验证契约。
- **修改设备红线与 SPC 规格上下限（USL / LSL / Target）**：编辑 `src/dataagent_ontology/streaming/spc_engine.py` 中的设备工艺规格配置字典与 `infra/flink/telemetry_monitor.sql` 中的滚动窗口阈值。

### 第二层：源码级二次开发锚点
- **对接真实工厂 MES / WMS / 飞书审批 Webhook**：
  - 在 `src/dataagent_ontology/knowledge_store/action_store.py` 的 `approve_proposal()` 执行分支中，在本地 PG/Neo4j 双写成功后追加异步 HTTP 回调（或先调用企业 MES 写接口成功后再落库本地状态），即可把演示写回无缝升级为真实产线控制面。
- **新增第 6 类自定义动力学动作（如“调整回流焊温区设定值”）**：
  1. 在 `ontology/actions.yaml` 声明动作契约与 `preconditions`；
  2. 在 `action_store.py` 增加 `propose_xxx`、`approve` 执行分支及对应 `rollback` 补偿逻辑；
  3. 在 `semantic_mcp/tools.py` 暴露提案工具给 Agent。
