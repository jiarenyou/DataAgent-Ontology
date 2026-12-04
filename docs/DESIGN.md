# DataAgent-Ontology 架构设计与演进路线图

> **业务场景**：智能手机制造（SMT 主板贴片 + FATP 整机组装）——设备故障根因追溯、3 级 BOM 影响分析、来料批次（Lot）双向追溯与受控制造指标问数。  
> **架构理念**：单仓库（Monorepo）+ 分层插件化契约 + 版本化渐进演进（`v0.1` → `v1.0`），以 `ontology/*.yaml` 作为整个系统的唯一真相源（Single Source of Truth）。

---

## 1. 为什么做这个项目（问题与核心价值）

在制造业推进 AI + Data（智能问数与决策 Agent）的过程中，单纯把物理表交给 Text2SQL 或把文档塞进 Vector RAG，准确率往往卡在 30%–50%，核心痛点有四类：

1. **隐性指标口径缺失**：手机厂生产记录混杂 `MP`（量产）、`EVT/DVT`（工程试产）、`REWORK`（返工）以及计划换线/计划保养停机。裸表 Text2SQL 极易漏掉强制过滤条件，算错 OEE 和一次良率（FPY）。
2. **主数据编码割裂（Entity Resolution）**：同一颗核心芯片在 ERP 中叫 `MAT-IC-PM8550`，在车间老 MES 或维修记录里可能叫 `MES-PM8550-V1`，且存在工程变更批准的二供替代料 `MAT-IC-PM8550-ALT`。
3. **多跳因果与批次追溯断裂**：从“回流焊超温报警 → 故障模式 → 受损主板 → 3 级 BOM → 波及的在制量产工单”，以及“某异常来料批次（Lot）→ 上料设备 → 消耗工单 → 需拦截整机”的双向追溯，依赖显式实体关系，纯 SQL 自连接或纯向量检索极易产生幻觉。
4. **结构化与非结构化知识割裂**：设备台账、工单、BOM 在关系库中，而故障排查经验沉淀在维修 SOP 文档中，需要通过本体节点（如 `FailureMode`）将两者锚定在一起。

本项目的核心工程原则：
- **Agents in Dev, Artifacts in Prod**：探索期可用大模型辅助，生产/查询期通过确定性 YAML 本体 + `sqlglot` AST 校验 + 受限 2–3 跳图查询保证稳定与可解释。
- **禁止 Agent 直连裸表**：Agent 不直接拼接物理表 SQL 或自由 Cypher，只通过 `semantic_mcp` 暴露的受控语义工具交互。
- **评估驱动开发（EDD）**：从 `v0.1` 开始即建立制造业多跳评测集，每一期迭代用量化跑分验证“本体+图谱”相对 Baseline（裸表 Text2SQL / 纯 Vector RAG）的真实增益。

---

## 2. 总体分层架构

```text
┌──────────────────────────────────────────────────────────────────────┐
│  Apps 交互层 (apps/)                                                 │
│  [v0.1] CLI 终端问数   |   [v1.0] FastAPI + 本体子图可视化前端工作台   │
└─────────────────────────────────┬────────────────────────────────────┘
                                  │
┌─────────────────────────────────▼────────────────────────────────────┐
│  Agent 推理编排层 (src/dataagent_ontology/agent_core/)                │
│  DeepSeek (OpenAI-compatible) Function Calling 显式编排 + Baseline对比│
└─────────────────────────────────┬────────────────────────────────────┘
                                  │ 只调用受控工具，禁止直连裸表
┌─────────────────────────────────▼────────────────────────────────────┐
│  Semantic & Action 代理层 (src/dataagent_ontology/semantic_mcp/)      │
│  resolve_entity | query_metric | trace_alarm | analyze_bom | trace_lot│
│  [v0.3] 标准化暴露为 MCP Server + Palantir 风格受控 Action 写回       │
└───────────────────┬─────────────────────────────┬────────────────────┘
                    │ 驱动契约                     │
┌───────────────────▼──────────────┐  ┌───────────▼────────────────────┐
│  Ontology 唯一真相源 (ontology/)  │  │ Knowledge Store (knowledge_store)│
│  - objects.yaml  (7类核心对象)    │  │ - PG 指标执行器 (sqlglot 校验)  │
│  - relations.yaml (12类边关系)    │  │ - Neo4j 受限 2-3 跳图查询器     │
│  - metrics.yaml  (4类受控指标)    │  │ - [v0.2] pgvector 混合 RRF 检索 │
│  - actions.yaml  (受控动作契约)   │  └───────────▲────────────────────┘
└──────────────────────────────────┘              │
┌─────────────────────────────────────────────────┴────────────────────┐
│  Data Pipeline 数据底座 (src/dataagent_ontology/data_pipeline/)       │
│  手机产线仿真生成 → Bronze(贴源含脏数据) → Silver(清洗+编码消歧)      │
│  → Gold(指标宽表入 PG + 点边图谱同步入 Neo4j)                         │
└──────────────────────────────────────────────────────────────────────┘
                                  │
┌─────────────────────────────────▼────────────────────────────────────┐
│  Infrastructure 基础设施 (docker-compose.yml)                         │
│  PostgreSQL 16 (pgvector:pg16)       |       Neo4j 5 Community       │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 3. 智能手机制造业务本体建模

场景聚焦某智能手机工厂的 **SMT 主板贴片线（`SMT-L01`）** 与 **FATP 整机组装线（`FATP-L01`）**，生产两款机型：旗舰机 `NovaX-Pro` 与标准版 `NovaX-Std`。

### 3.1 七大核心对象（Objects）

| 对象 | 主键 | 业务含义与核心属性 |
| :--- | :--- | :--- |
| `ProductionLine` | `line_id` | 产线（`SMT-L01`, `FATP-L01`），区分车间工段（`SMT` / `FATP`） |
| `Machine` | `machine_id` | 关键设备（印刷机 SPI、贴片机 Mounter、回流焊 Reflow、AOI、点胶/测试机） |
| `AlarmCode` | `alarm_code` | 设备标准报警码（如 `ALM-TEMP-05` 温区超温、`ALM-VAC-03` 吸嘴负压异常） |
| `FailureMode` | `failure_mode_id` | 故障模式（如 `BGA 虚焊`、`贴片抛料`、`PMIC 击穿`），2期挂载 SOP 知识 |
| `Part` | `part_id` | 黄金标准物料（3 级 BOM：整机 → PCBA/模组 → 芯片/元器件），含旧系统别名与替代料 |
| `MaterialLot` | `lot_id` | 来料/物料批次（含供应商、入库日期、IQC 检验状态 `PASS`/`HOLD`/`QUARANTINE`） |
| `WorkOrder` | `work_order_id` | 生产工单（显式区分 `MP` 量产、`EVT`/`DVT` 试产、`REWORK` 返工单） |

### 3.2 核心业务关系（Links）

- **产线与设备**：`(ProductionLine)-[:HAS_MACHINE]->(Machine)`、`(Machine)-[:PRODUCES_PART]->(Part)`
- **故障根因链**：`(Machine)-[:EMITS_ALARM]->(AlarmCode)`、`(AlarmCode)-[:INDICATES]->(FailureMode)`
- **多层 BOM 与替代料**：`(Part)-[:BOM_CHILD]->(Part)`（3 级嵌套）、`(Part)-[:SUBSTITUTE_FOR]->(Part)`（二供替代关系）
- **批次双向追溯链（Lot Traceability）**：
  - `(MaterialLot)-[:IS_LOT_OF]->(Part)`（批次归属物料）
  - `(MaterialLot)-[:CONSUMED_ON]->(Machine)`（批次在某设备/班次上料）
  - `(WorkOrder)-[:CONSUMED_LOT]->(MaterialLot)`（工单消耗某批次物料）
  - `(MaterialLot)-[:SUSPECTED_CAUSE_OF]->(FailureMode)`（异常批次与良率/故障聚类关联）
- **工单归属**：`(WorkOrder)-[:FOR_PRODUCT]->(Part)`、`(WorkOrder)-[:EXECUTED_ON]->(ProductionLine)`

### 3.3 四大受控指标（Metrics）

1. **`first_pass_yield`（一次良率 FPY）**：强制 `order_type = 'MP'` 且 `is_rework = FALSE`，严防把试产与返工混入良率。
2. **`oee`（设备综合效率 OEE）**：时间稼动率 × 性能稼动率 × 良品率，强制剔除 `PLANNED_PM`（计划保养）与 `PLANNED_CHANGEOVER`（计划换线）。
3. **`mtbf`（平均无故障间隔时间）**：仅统计非计划故障停机（`UNPLANNED_FAULT`）。
4. **`unplanned_downtime_hours`（非计划停机损失工时）**：仅累计异常故障停机时长。

---

## 4. 四期渐进式演进路线图

| 版本里程碑 | 核心目标 | 交付物与关键验证 |
| :--- | :--- | :--- |
| **Phase 1 (`v0.1`)**<br>骨架与结构化本体闭环 | 跑通 Docker 双库、奖牌数仓、7 对象本体图谱、受控指标与批次/BOM 追溯 | 1. `docker-compose.yml` 一键启停 PG + Neo4j<br>2. 手机产线仿真数据（含编码冲突/试产口径/异常批次暗坑）+ `Bronze→Silver→Gold` + Neo4j 双写<br>3. CLI 问数助手 + **10–12 题评测对比**（裸表 Text2SQL vs Ontology Agent） |
| **Phase 2 (`v0.2`)**<br>非结构化 SOP + 混合 GraphRAG | 打通结构化台账与非结构化维修手册 | 1. 新增 20 份手机产线设备维修 SOP 文档<br>2. `pgvector` 向量索引 + 轻量实体抽取挂载到 Neo4j `FailureMode`<br>3. 实现“2–3 跳图遍历 + 向量检索”RRF 混合召回<br>4. 评测集扩至 **20 道多跳题**（纯 Vector RAG vs GraphRAG+Ontology） |
| **Phase 3 (`v0.3`)**<br>MCP 标准化 + Action 写回闭环 | 从“只读问答”升级为“可执行业务本体” | 1. `semantic_mcp` 升级为标准 MCP Server（可直连外部客户端）<br>2. 受控 Action：`create_maintenance_ticket`、`quarantine_material_lot`（冻结问题批次），带人工确认与 PG 写回<br>3. `audit.interaction_trace` 日志闭环，支持人类纠偏反哺本体 |
| **Phase 4 (`v1.0`)**<br>本体可视化工作台与扩展 | 打造高展示度的作品集前端与新数据源接入 | 1. `apps/api` (FastAPI) + `apps/web`：左侧问数与 Action 确认卡片，右侧实时渲染**命中的本体子图、批次血缘与指标口径卡片**<br>2. 可选扩展：传感器时序异常流与 Ontology Studio 可视化建模工坊 |
| **Phase 5 (`v2.0`)**<br>架构师级动态本体、真实因果与战情决策 | 突破硬编码工具与静态预埋答案天花板，对标 Palantir AIP 工业级范式 | 1. **万级 SN 真实因果底座**：移除 `SUSPECTED_CAUSE_OF` 静态预埋，基于 10,400 单机 SN 与 3 类混淆场景跑精确 Fisher/卡方 4M1E 归因与 9 项 Data Quality 契约门禁<br>2. **混合 OSDK + 衍生指标 + What-If**：动态 Object Set SQL/Cypher 编译器、跨工段衍生 `RTY` 与 7 天基线 Z-Score、3 方案成本/交期/齐套沙盘与 5 类可回滚 Action v2<br>3. **有状态 SPC + 双模战情 Agent + 三路 GraphRAG**：CPK/Nelson 软漂移检测、6 阶段主动战情状态机 + Fact Verifier、PG 词法 + pgvector + 动态图扩展、35 题 EDD v2.0 与「战情指挥舱」第三工作空间 |

---

## 5. 仓库目录结构

```text
DataAgent-Ontology/
├── docs/                       # 架构设计、演进记录与评测复盘
├── infra/
│   ├── postgres/init.sql       # PG Schema (bronze/silver/gold/audit) 与 pgvector 初始化
│   └── neo4j/constraints.cypher# Neo4j 本体节点唯一约束与索引
├── ontology/                   # 【唯一真相源】YAML 声明式本体与指标口径
│   ├── objects.yaml
│   ├── relations.yaml
│   ├── metrics.yaml
│   └── actions.yaml
├── src/dataagent_ontology/
│   ├── config.py               # 统一环境配置 (PG / Neo4j / DeepSeek)
│   ├── ontology_loader.py      # Pydantic v2 本体加载与一致性校验
│   ├── data_pipeline/          # 仿真数据生成 + 奖牌层清洗 + PG/Neo4j 双写
│   ├── knowledge_store/        # PG 指标执行器 + Neo4j 受限跳数查询器 + (2期) pgvector
│   ├── semantic_mcp/           # 受控工具封装 (3期升级为标准 MCP Server)
│   └── agent_core/             # DeepSeek Agent 编排 + Baseline Text2SQL
├── evals/                      # 评测基准题集与自动化对比脚本
├── apps/
│   ├── cli/                    # 1期命令行交互入口
│   ├── api/                    # 4期 FastAPI 接口层（预留）
│   └── web/                    # 4期本体可视化前端（预留）
├── docker-compose.yml
├── pyproject.toml
└── .env.example
```
