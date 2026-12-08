---
slug: 03-warroom
order: 3
group: 核心模块指南
title: 战情指挥舱：4M1E 因果归因与 What-If 决策
summary: 完整掌握主动战情指挥舱：3 大混淆场景演练步骤、6 阶段状态机与 Fisher 精确检验原理、成本参数与维度扩展方法。
primary_action_label: 打开战情指挥舱
primary_action_href: /?ws=warroom
---

# 战情指挥舱：4M1E 因果归因与 What-If 决策

## 一、目的：为什么要做「主动战情指挥舱」？

在真实手机工厂中，当监控发现 **FATP-L01 良率 Z-Score 跌破 -3.0** 或 **SMT 回流焊温区出现连续漂移** 时，质量总监和产线经理没时间在聊天框里一轮一轮和 AI 闲聊。他们需要一套**确定性、可复现、有统计学证据支撑的应急作战面板**：

- **先体检再分析**：如果底表数据本身有缺失或血缘断链，直接阻断误导性结论；
- **科学区分真因与假象**：同一现象（FCT 上电过流），可能是芯片来料氧化，也可能是某一台测试治具探针磨损——处置完全相反；
- **用财务和交期语言给方案**：不仅说“谁坏了”，更算出 3 套围堵方案分别亏多少钱、耽误几小时交付、是否违反 SOP；
- **人机协同闭环**：自动起草受控动作提案，由工程师一键审阅落盘。

## 二、动作：手把手演练 3 大典型场景

:::try{label="立即前往战情指挥舱实操 →" href="/?ws=warroom"}
打开后你会看到三栏布局：左栏「DQ 门禁 + 3 个演练触发器 + 案卷队列」、中栏「6 阶段溯源 + 4M1E 归因图 + What-If 沙盘 + 8D 简报」、右栏「关联受控提案审批」。
:::

### 演练步骤

1. **查看左上角「数据质量契约门禁」**：确认显示 `DQ GATE · PASS 9/9`（代表 10,400 台 UnitSN 与 24,975 条过站事件均通过完整性校验），也可点击「核验」手动重跑。
2. **保持勾选「自动起草受控 HITL Action 提案」**，依次点击左侧 3 个预设场景按钮：

| 预设案例 | 表面症状 | 系统自动判定的真因类型 | 你应该重点观察的结果 |
| :--- | :--- | :--- | :--- |
| **Case 1 · 来料杀手** | `WO-202611-108` FCT 上电过流集中爆发 | `MATERIAL_KILLER` | `LOT-PM8550-2611B` 不良率 17.22% vs 对照 0.47%（**36.33x**，p=4.85e-23）；What-If 推荐 **OPT-B**（ECN 二供 + 精准 Hold 575 SN） |
| **Case 2 · 治具防误杀** | `WO-202611-107` 同样出现 FCT 过流激增 | `FIXTURE_KILLER` | 仅 `FIX-FCT01-S3` 槽位显著异常，来料批次无统计学差异；系统**拒绝隔离来料**，仅起草 `disable_test_fixture` 锁定该槽位 |
| **Case 3 · SPC 软漂移** | `SMT-L01-RF01` 炉温未超硬红线但趋势漂移 | `CAVITY_PROCESS_KILLER` | 联动 SPC Nelson R2/R3 预警与 AOI 虚焊归因，锁定四连拼板 `CAVITY-2` 虚焊问题并起草精准 Hold 与维修派工 |

3. **阅读中部「What-If 三方案决策沙盘」**：重点对比 `OPT-A`（保守全批停线）、`OPT-B`（精准拦截 + 合规切换，绿框标明最优）与 `OPT-C`（不停线冒险放行，红标「违反 SOP」拦截）。
4. **在右侧「关联受控围堵提案（HITL）」中审阅提案**：可点击「批准并双库写回」，执行后按钮会自动变为可点击的「一键回滚」。

你也可以用命令行触发同样的战情流程：

```bash
# 运行 Case 1 真来料杀手战情并自动起草提案
uv run --offline dao warroom-trigger --preset case1_material_killer

# 仅运行 4M1E 单机共性归因（适合脚本自动化）
uv run --offline dao diagnose-4m1e --line FATP-L01 --work-order WO-202611-108 --station FCT
```

## 三、原理：为什么这样设计？底层怎么跑？

### 1. 6 阶段确定性状态机（拒绝不可控的自由 Agent 循环）

工业核心应急流程不能全靠大模型临场发挥。战情指挥舱采用参考 **Palantir AIP Automate** 与 **Anthropic Deterministic Workflow** 设计的 6 阶段确定性流水线（`src/dataagent_ontology/agent_core/warroom_workflow.py`）：

```text
Stage 1: DATA_QUALITY_GATE  ──▶ 9 条数仓契约体检，不通过直接标红预警
Stage 2: CAUSAL_4M1E        ──▶ 10k-SN 全维度 Fisher/Chi2 统计检验 + Anti-False-Kill
Stage 3: HYBRID_GRAPHRAG    ──▶ 召回对应 SOP / OEM 手册 / ECN 变更单引用
Stage 4: WHATIF_SANDBOX     ──▶ 计算 3 套围堵方案的停线成本、延误工时、齐套率与合规性
Stage 5: REPORT_8D_VERIFIER ──▶ 生成结构化 8D 战情简报 + Fact Verifier 逐条数字核验
Stage 6: AUTO_DRAFT_ACTIONS ──▶ 按最优方案起草待审提案（永不自动执行！）
```

每个案卷完整快照为 JSONB 持久化至 `audit.investigation_cases`，刷新页面或跨团队交班时随时回溯。

### 2. 零预埋答案的 4M1E 统计引擎（Anti-False-Kill）

- **真实因果底座**：v2.0 彻底移除了 v1 时期图谱里人为写死的 `SUSPECTED_CAUSE_OF` 答案边，改为由 `generator.py` 真实模拟 10,400 台 `UnitSN` 的随机独立分配（批次、贴片吸嘴、供料器、AOI 载具、FCT 治具槽位彼此独立无共线性），再注入 3 组物理失效机制。
- **统计学检验**：对每个 4M1E 因子构建 $2 \times 2$ 列联表（该因子暴露 FAIL/PASS vs 其余样本 FAIL/PASS），用纯 Python 标准库计算**精确 Fisher 单侧检验 p 值**（`math.lgamma` 对数阶乘，零 SciPy 依赖）与相对风险倍数（Risk Ratio）。
- **防误杀分类器**：根据显著因子落在 `Material`、`Measurement`（FixtureSlot）还是 `Method`（Panel Cavity）轴上，自动给出互斥判定，彻底杜绝把治具故障甩锅给供应商来料。

:::tech{name="PostgreSQL JSONB + 内置 4M1E / What-If 引擎" role="战情案卷持久化与确定性因果仿真" url="https://www.postgresql.org/docs/16/datatype-json.html" files="src/dataagent_ontology/agent_core/warroom_workflow.py, src/dataagent_ontology/functions/commonality_4m1e.py, src/dataagent_ontology/functions/whatif_simulator.py"}
战情状态机将 6 阶段证据、归因列联表、What-If 矩阵与 Fact Verifier 结果原样存盘，保证每一次产线决策都有完整审计依据。
:::

## 四、调整：如何按需修改参数或扩展维度？

### 第一层：配置与参数级调整（快速上手）
- **新增或修改战情演练预设**：编辑 `src/dataagent_ontology/agent_core/warroom_workflow.py` 中的 `WARROOM_PRESETS` 字典，可自定义产线、工单、日期区间和关联 SOP 检索词。
- **调整停线/返工/逃逸成本单价**：编辑 `src/dataagent_ontology/functions/whatif_simulator.py` 顶部的成本模型常量（如每小时产线停机成本、单台返工工时成本、市场逃逸客诉罚金权重），即可立刻改变 What-If 沙盘的财务测算口径。
- **调整显著性判定阈值**：在 `src/dataagent_ontology/functions/commonality_4m1e.py` 中调整 `p_value` 阈值（默认 `0.001`）与最小风险倍数（Risk Ratio）。

### 第二层：源码级二次开发锚点（进阶扩展）
- **新增 4M1E 分析维度（例如增加“操作员工号”或“环境温湿度”）**：
  1. 在 `gold.fact_unit_process_events` 表补充对应字段；
  2. 在 `src/dataagent_ontology/functions/commonality_4m1e.py` 的因子维度映射表 `FACTOR_DIMENSIONS` 中追加新轴定义；
  3. 同步更新 `tests/test_milestone1_causal_4m1e.py` 运行单元测试验证无共线性干扰。
- **接入自动告警触发（Webhook / Cron）**：直接调用 `POST /api/warroom/trigger` 接口（传入 `line_id`、`work_order_id`、`station_type`），即可由企业现有 MES 良率监控系统自动创建战情案卷。
