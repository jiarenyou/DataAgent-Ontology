# DataAgent-Ontology

> 面向 **智能手机制造（SMT 贴片 + FATP 整机组装）** 场景的架构师级 **Data + Ontology + AI** 标杆系统：融合 **混合 OSDK 动态本体引擎、万级单机 SN 4M1E 统计因果归因、What-If 决策沙盘、主动战情状态机 + Fact Verifier 与受控可回滚动力学写回**。

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_16-pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-5.26_Community-008CC1?style=flat-square&logo=neo4j&logoColor=white)
![Streaming](https://img.shields.io/badge/Streaming-Redpanda_%2B_SPC_%2B_Flink-D97706?style=flat-square)
![MCP](https://img.shields.io/badge/Protocol-MCP_Server-0D9488?style=flat-square)
![Version](https://img.shields.io/badge/Version-v2.0.0-18181B?style=flat-square)

![DataAgent-Ontology 运行台主界面](docs/assets/ui-runtime-workbench.png)

---

## 一、为什么做这个项目？（解决什么痛点）

在真实制造业数仓场景下，直接拿大模型做 **裸表 Text2SQL** 或 **纯文档 Vector RAG** 往往会出现严重幻觉与业务断层。本项目参考 **Palantir Foundry** 的「语义层 + 动力学层」理念，构建了一套声明式业务本体（YAML Ontology）驱动的工程闭环，集中解决四个高频痛点：

1. **受控语义指标与跨工序衍生计算**：通过 `ontology/metrics.yaml` 固化 `一次良率 (FPY)`、`OEE`、`MTBF`、`非计划停机工时` 及跨工段衍生复合指标 **`端到端滚动直通率 (RTY = SMT_FPY × FATP_FPY)`**，支持前 7 天基线环比与 **Z-Score 异常跌落检测**。
2. **混合 OSDK 动态本体引擎（打破硬编码工具天花板）**：除高频领域复合工具外，新增基于 `objects.yaml` / `relations.yaml` 的通用动态编译器（`query_objects` / `traverse_links`），在 Studio 中新增的任意对象/关系无需修改 Python 代码即可被 Agent 安全查询与受限跳数遍历。
3. **万级单机 SN 真实 4M1E 因果归因（彻底移除预埋答案边）**：生成 10,400 台单机 SN 与 24,975 条时态过站明细，内嵌 **真来料杀手（Case 1）/ FCT 3 号治具误杀陷阱（Case 2）/ 回流焊 SPC 软漂移 + 拼板第 2 穴（Case 3）** 三类混淆分布；由纯 Python 精确 **Fisher 检验 + 卡方检验** 动态归因，主动拦截“误杀健康来料并停线”的百万级决策事故。
4. **What-If 决策沙盘 + 主动战情状态机 + 可回滚 Kinetic Action v2**：围绕 **Data Quality 契约门禁 → 4M1E 归因 → 三路 Hybrid GraphRAG（PG 词法 + pgvector + 动态图扩展 + Rerank）→ What-If 三方案成本/交期/齐套对比 → Fact Verifier 零幻觉核验** 打造 6 阶段主动战情指挥舱，支持 5 类受控 Action（含 SN 精准 Hold、治具锁定下线、ECN 二供切料）与双库原子补偿回滚。

### 实测对比：20 题 EDD 自动化基准评测

基于同一套智能手机产线仿真数据与 `glm-4-plus` + `embedding-3` 实测结果：

| 评测方案 | 通过题数（20 题） | 总体准确率 | 6 道跨模态融合题 (`Q15–Q20`) |
| :--- | :---: | :---: | :---: |
| Baseline Text2SQL（直连裸表 `bronze.*`） | 3 / 20 | 15.0% | 0 / 6 |
| Pure Vector RAG（仅 `pgvector` SOP 检索） | 5 / 20 | 25.0% | 0 / 6 |
| **DataAgent-Ontology + Hybrid GraphRAG** | **20 / 20** | **100.0%** | **6 / 6** |

---

## 二、工作台界面一览（UI Showcase）

前端采用 **零构建原生 HTML/CSS/JS** 实现，视觉设计遵循 **Palantir Foundry 暖石墨深色工业指挥台** 规范（详见 [.stitch/DESIGN.md](.stitch/DESIGN.md)），包含三大工作空间：

### 0. 工作空间 1：主动战情指挥舱（War Room Decision Cockpit · v2.0 新增）
- **左侧触发与门禁栏**：实时展示 **Data Quality 契约门禁（9/9 PASS）**，支持一键触发三大真实混淆场景（Case 1 真来料杀手 / Case 2 治具误杀陷阱 / Case 3 SPC 软漂移+第 2 穴），管理持久化战情案卷队列。
- **中间战情决策区**：展示 6 阶段流水线轨迹、**Fact Verifier 零幻觉核验徽章**、防误杀红线横幅、原生 SVG **4M1E 统计显著性柱状图** & **SPC 漂移曲线**、**What-If 三方案成本/交期/齐套对比矩阵** 与可溯源 8D 证据简报。
- **右侧 HITL 审批与回滚停靠栏**：对案卷自动起草的精准 Action（SN Hold / 治具下线 / ECN 二供切料 / 批次隔离 / 维修派工）一键执行审批双写、驳回或 **补偿回滚（Rollback）**。

### 1. 工作空间 2：智能问答与运行台（Runtime Workbench）
- **左侧智能问数栏**：支持一键切换对比 `本体 + GraphRAG` / `裸表 Text2SQL` / `纯 Vector RAG`，展示工具调用链轨迹、延迟统计、结构化结论与内联 **受控 Action 审批卡片**。
- **右侧五标签运行态浏览器**：集成 **Neo4j 本体知识图谱**（自动高亮命中推理路径与异常告警节点）、**实时遥测流**（Redpanda + Flink 故障注入与 1 分钟滚动窗口）、**受控 Action 审批台**、**EDD 评测看板** 与 **Trace 纠偏审计**。

![智能问答与运行台](docs/assets/ui-runtime-workbench.png)

### 2. 工作空间 3：本体建模工坊（Ontology Studio IDE v2）
- **左侧 PG 数仓 Schema 抽屉**：自动探查 PostgreSQL `gold` / `silver` 表结构、主外键与数据样本，支持勾选表一键触发 **AI 生成本体 DRAFT 草案**（绝不越权直写 YAML）。
- **中间原生 SVG 元模型画布 + 底部指标抽屉**：可视化拖拽编排对象卡片、关系映射边（已映射 / 未映射状态区分）与指标过滤口径。
- **右侧四标签面板**：属性检查器 / AI DRAFT 审修 / 三重校验认证 + **v2.0 新增「函数与纠偏 DRAFT」面板**（展示 `functions.yaml` 一等公民函数、`actions.yaml` 前置与回滚契约及 Trace 人工纠偏自动合成的 DRAFT 补丁收件箱）。

![本体建模工坊 Studio IDE](docs/assets/ui-ontology-studio.png)

### 3. EDD 三方量化评测看板
- 直观展示本体方案与裸表 Text2SQL、纯 Vector RAG 的总体准确率对比及逐题通过明细，形成评测驱动的本体迭代闭环。

![EDD 三方量化评测看板](docs/assets/ui-edd-evals.png)

---

## 三、系统架构与核心知识体系

### 系统架构图

```mermaid
flowchart TB
    subgraph UI["交互与接入层"]
        Web["Web 双工作空间控制台<br/>(FastAPI + Vanilla HTML/CSS/SVG)"]
        CLI["Typer CLI (dao)"]
        MCP["Standard MCP Server<br/>(Cursor / Claude / Antigravity)"]
    end

    subgraph Agent["受控 Agent 与推理引擎"]
        Core["OntologyAgent (ReAct Tool Calling)"]
        RAG["Hybrid GraphRAG<br/>(pgvector 语义 + 全文 + RRF 融合)"]
        Guard["SQL AST 安全护栏 (sqlglot)"]
        Action["两阶段受控 Action 审批<br/>(Proposal -> Approve -> Dual-Write)"]
    end

    subgraph Ontology["声明式本体契约层 (YAML)"]
        YAML["objects.yaml · relations.yaml<br/>metrics.yaml · actions.yaml"]
        Studio["Ontology Studio 服务<br/>(AI Draft · 三重校验 · 无损 MERGE)"]
    end

    subgraph Storage["双库数据底座与实时流"]
        PG["PostgreSQL 16 + pgvector<br/>(Bronze / Silver / Gold / Audit)"]
        Neo4j["Neo4j 5.26<br/>(实体关系拓扑 + 实时设备状态)"]
        Stream["Redpanda Kafka + Apache Flink 1.20<br/>(1分钟窗口聚合 & OEM 红线告警)"]
    end

    Web & CLI & MCP --> Core
    Web --> Studio
    Core --> RAG & Guard & Action
    Core -.读取口径与契约.-> YAML
    Studio --> YAML
    Studio --> Neo4j & PG
    RAG & Guard & Action --> PG & Neo4j
    Stream --> PG & Neo4j
```

### 本项目涵盖的核心知识点与工程实践

| 领域 | 涉及知识点与工程实现 | 对应代码位置 |
| :--- | :--- | :--- |
| **语义与动力学本体建模** | 声明式 YAML 定义 Object / Relation / Metric / Action；Pydantic 强类型校验与跨文件引用完整性检查 | [ontology/](ontology/) · [ontology_loader.py](src/dataagent_ontology/ontology_loader.py) |
| **Medallion 奖牌数仓分层** | PostgreSQL `bronze`（含试产/返工/噪声的原始表）→ `silver`（清洗与编码消歧）→ `gold`（正式口径事实/维度表）→ `audit`（交互 Trace 与审批流） | [pg_etl.py](src/dataagent_ontology/data_pipeline/pg_etl.py) · [init.sql](infra/postgres/init.sql) |
| **混合 OSDK 动态本体引擎** | 基于 `objects.yaml` / `relations.yaml` 动态编译安全 SQL 与受限跳数 Cypher（Studio 新增对象零代码即刻可查） | [osdk/query_compiler.py](src/dataagent_ontology/osdk/query_compiler.py) |
| **一等公民本体函数与因果归因** | `functions.yaml` 注册制计算层：纯 Python 精确 Fisher 检验 + 卡方 4M1E 归因、防误杀分类、What-If 三方案决策沙盘与单机 SN 基因追溯 | [functions/](src/dataagent_ontology/functions/) · [ontology/functions.yaml](ontology/functions.yaml) |
| **数据质量契约门禁 & 有状态 SPC** | Gold/Silver 9 项 Data Quality 契约校验；有状态 `Cp`/`Cpk` + Nelson 规则 1/2/3 软漂移预警与主动战情唤醒 | [data_quality.py](src/dataagent_ontology/data_pipeline/data_quality.py) · [spc_engine.py](src/dataagent_ontology/streaming/spc_engine.py) |
| **主动战情状态机 + Fact Verifier** | 6 阶段确定性战情流水线（DQ → 4M1E → 三路 GraphRAG → What-If → 8D 简报 → HITL 起草）+ 独立事实与防误杀核验器 | [warroom_workflow.py](src/dataagent_ontology/agent_core/warroom_workflow.py) · [verifier.py](src/dataagent_ontology/agent_core/verifier.py) |
| **三路 Hybrid GraphRAG + Rerank** | PG 工业码精确词法检索 + `pgvector` 语义 + 中文别名动态实体图扩展，三路 RRF + 跨信号 Reranker + 精确切片引用标号 | [hybrid_rag.py](src/dataagent_ontology/knowledge_store/hybrid_rag.py) · [sop_ingest.py](src/dataagent_ontology/data_pipeline/sop_ingest.py) |
| **声明式 Action v2 与补偿回滚** | 5 类受控写回动作（含精准 SN Hold、治具下线、ECN 二供切料），全动作支持 PG+Neo4j 原子补偿回滚与审计追踪 | [action_store.py](src/dataagent_ontology/knowledge_store/action_store.py) · [ontology/actions.yaml](ontology/actions.yaml) |
| **EDD v2.0 35 题多维评测与自进化** | 35 题基准覆盖指标口径、防误杀工具轨迹断言（`required_tools`/`forbidden_tools`）、OSDK 与 What-If；Trace 纠偏自动反哺 Studio DRAFT | [evals/v2_benchmark.yaml](evals/v2_benchmark.yaml) · [evals/runner.py](evals/runner.py) |

---

## 四、快速开始（Quick Start）

### 1. 环境准备

- **Python**: `>= 3.11`（推荐使用 [`uv`](https://github.com/astral-sh/uv) 管理虚拟环境）
- **Docker & Docker Compose**: 用于拉起 PostgreSQL (`pgvector`) 与 Neo4j 5.26（实时流组件按需开启）
- **LLM / Embedding API Key**: 支持智谱 GLM、DeepSeek 或任意 OpenAI 兼容协议接口

### 2. 配置环境变量与拉起数据底座

```bash
# 1. 克隆仓库并进入目录
git clone https://github.com/jiarenyou/DataAgent-Ontology.git
cd DataAgent-Ontology

# 2. 复制环境变量模板并填入你的 LLM / Embedding API Key
cp .env.example .env

# 3. 拉起 PostgreSQL (pgvector:pg16) 与 Neo4j (5.26-community)
docker compose up -d
```

### 3. 安装依赖、校验本体并初始化仿真数据

```bash
# 1. 安装 Python 依赖
uv sync --link-mode=copy

# 2. 校验声明式 YAML 本体配置一致性
uv run --offline dao validate-ontology

# 3. 一键生成智能手机产线仿真数据、跑通 PG 奖牌分层、Neo4j 本体入图并向量化 31 份知识文档（SOP/手册/规格书/交班日志）
uv run --offline dao seed
```

> 若仅修改了 `data/sops/` 或 `data/knowledge/` 文档，可单独执行 `uv run --offline dao ingest-sops` 增量重建索引。

### 4. 启动 Web 本体工作台

```bash
uv run --offline dao serve --host 127.0.0.1 --port 8000
```

浏览器访问 **http://127.0.0.1:8000** 即可进入双工作空间控制台（顶部可在「智能问答与运行台」与「本体建模工坊」之间一键切换）。

---

## 五、进阶使用指南

### 1. CLI 智能问数与三方模式对比

```bash
# 本体 + Hybrid GraphRAG（推荐）
uv run --offline dao ask "FATP-L01 产线 2026-11-26 白班良率偏低，请查出准确良率、结合 FCT 排查 SOP 判断电流阈值，并核查 WO-202611-108 关联的异常来料批次"

# 切换对照模式：裸表 Text2SQL (--mode baseline) 或 纯 Vector RAG (--mode vector_rag)
uv run --offline dao ask "请查询 SMT-L01 正式一次良率 FPY" --mode baseline
```

### 2. 运行 20 题 EDD 自动化三方评测

```bash
uv run --offline dao eval --phase 2
# 评测报告将生成至 evals/results/phase2_report.md，并同步显示在 Web 端「EDD 评测看板」
```

### 3. 受控 Action 审批与 Trace 纠偏闭环

```bash
# 查看待审 / 已执行 Action 提案
uv run --offline dao actions

# 工程师审批并触发 PostgreSQL + Neo4j 原子双写
uv run --offline dao approve-action <PROPOSAL_ID> --approver "PQE-Zhang"

# 查看最近交互 Trace、提交纠偏批注并导出反哺清单
uv run --offline dao traces --limit 10
uv run --offline dao feedback <TRACE_ID> "纠偏口径说明"
uv run --offline dao export-feedback
```

### 4. 实时工业遥测流演练（Redpanda + Flink 1.20，可选）

日常历史问数无需开启实时流；如需演练 IoT 传感器超温/负压/过流告警与 Neo4j 节点实时点红，可按需拉起（也可直接在 Web 顶栏一键启停）：

```bash
# 启动 Redpanda (localhost:19092) + Flink Dashboard (http://localhost:8081)
docker compose --profile streaming up -d

# 注入回流焊温区4超温故障流 -> Kafka -> 1分钟窗口 & 红线告警 -> PG + Neo4j 实时点红
uv run --offline dao stream-sim --fault reflow_overtemp --ticks 5
```

### 5. 作为标准 MCP Server 接入外部 AI 客户端

在 Cursor / Claude Desktop / Antigravity 的 MCP 配置中添加：

```json
{
  "mcpServers": {
    "dataagent-ontology": {
      "command": "uv",
      "args": ["--directory", "/path/to/DataAgent-Ontology", "run", "--offline", "dao", "mcp"]
    }
  }
}
```

### 6. v2.0 架构师级进阶演练命令

```bash
# 1. 运行数仓数据质量契约门禁（9/9 规则校验）
uv run --offline dao dq-check

# 2. 运行万级 SN 4M1E 统计归因（体验 Case 2 治具防误杀陷阱 vs Case 1 真来料杀手）
uv run --offline dao diagnose-4m1e --wo WO-202611-107 --station FCT
uv run --offline dao diagnose-4m1e --wo WO-202611-108 --station FCT

# 3. 运行 What-If 运营决策沙盘对比（质量风险 vs 交期 vs 二供齐套 vs 综合成本）
uv run --offline dao simulate-whatif --type MATERIAL_KILLER --lot LOT-PM8550-2611B
uv run --offline dao simulate-whatif --type FIXTURE_KILLER --fixture FIX-FCT01-S3

# 4. 触发 6 阶段主动战情状态机（自动产出 Verified 8D 简报与待审 HITL 提案）
uv run --offline dao warroom-trigger --preset case2_fixture_false_kill

# 5. 测试 OSDK 动态编译查询与 Action 补偿回滚
uv run --offline dao osdk-query FixtureSlot --limit 5
uv run --offline dao rollback-action <PROPOSAL_ID> --reason "演练还原"

# 6. 运行 EDD v2.0 35 题多维评测（含轨迹与防误杀断言）
uv run --offline dao eval --phase 3
```

### 7. 运行离线单元测试

```bash
uv run --offline python -m unittest tests/test_core_guardrails.py tests/test_milestone1_causal_4m1e.py tests/test_milestone2_osdk_whatif_actions.py tests/test_milestone3_spc_rag_warroom.py -v
```

---

## 六、项目目录结构

```text
DataAgent-Ontology/
├── apps/
│   ├── api/server.py            # FastAPI 后端服务（REST API + 静态资源托管）
│   └── web/                     # 零构建原生双工作空间前端（index.html / styles.css / app.js）
├── ontology/                    # 声明式业务本体契约（objects / relations / metrics / actions.yaml）
├── src/dataagent_ontology/
│   ├── agent_core/              # OntologyAgent + Baseline Text2SQL + Pure Vector RAG
│   ├── data_pipeline/           # 仿真数据生成、PG 奖牌分层 ETL、Neo4j 声明式无损同步、多模态文档入库
│   ├── knowledge_store/         # PG 安全查询（sqlglot 护栏）、Neo4j 图查询、Hybrid GraphRAG、Action 审批库
│   ├── semantic_mcp/            # 标准 MCP Server 与本体工具集
│   ├── streaming/               # Redpanda IoT 遥测生产者与实时窗口告警处理器
│   ├── studio_service.py        # 本体建模工坊后端（PG Schema 探查、AI Draft、三重校验、Diff）
│   └── cli_entry.py             # Typer CLI 入口（dao 命令）
├── data/                        # 31 份制造知识语料（SOP、设备手册、芯片规格书、交班日志）
├── evals/                       # 20 题 EDD 黄金评测题集与评测脚本
├── infra/                       # PostgreSQL 初始化 SQL、Neo4j 约束、Flink SQL 作业配置
├── docs/                        # 完整架构设计文档、演进决策记录与 UI 截图资源
├── .stitch/                     # 前端暖石墨工业指挥台设计系统规范（DESIGN.md）
├── tests/                       # 离线单元测试套件
└── docker-compose.yml           # PG(pgvector) + Neo4j + 可选 Redpanda/Flink 编排
```

---

## 七、延伸阅读

- **完整系统设计与四期演进路线**：[docs/DESIGN.md](docs/DESIGN.md)
- **架构演进决策记录（ADR）**：[docs/evolution/DECISIONS.md](docs/evolution/DECISIONS.md)
- **Ontology Studio 设计规格**：[docs/evolution/specs/SPEC-20261201-ontology-studio.md](docs/evolution/specs/SPEC-20261201-ontology-studio.md)
- **前端暖石墨设计规范**：[.stitch/DESIGN.md](.stitch/DESIGN.md)
