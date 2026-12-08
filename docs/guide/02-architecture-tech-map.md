---
slug: 02-architecture-tech-map
order: 2
group: 起步与全景
title: 全局架构与技术落点全景图
summary: 讲透整个产品涉及的每一项核心技术与开源项目：为什么选它、具体用在产品的哪个模块、和别的组件怎么配合。
primary_action_label: 进入本体建模工坊
primary_action_href: /?ws=studio
---

# 全局架构与「技术能力 × 产品落点」全景图

很多初学者学习「Data + Ontology + AI」时最大的困惑是：**听说过 Neo4j、pgvector、Flink、MCP、GraphRAG，但不知道它们在一个真实工业系统里分别该放哪一层、为什么非用不可、彼此如何衔接。**

这一章把 DataAgent-Ontology v2.0 拆开给你看，逐一映射 **「技术能力 → 产品模块落点 → 解决的痛点 → 开源项目链接 → 本仓库源码位置」**。

## 一、五层全栈数据与决策架构

```text
┌─────────────────────────────────────────────────────────────────────────┐
│  L5 交互工作台（Zero-Build Vanilla HTML/CSS/JS + FastAPI）                │
│  /intro 产品门面 · /guide 文档中心 · / 三工作台（战情舱/运行台/建模工坊）  │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ REST API / MCP Protocol
┌───────────────────────────────▼─────────────────────────────────────────┐
│  L4 AI 编排、核验与评测层                                                 │
│  · 战情 6 阶段确定性状态机（warroom_workflow.py）                         │
│  · OntologyAgent 工具编排 + Fact Verifier 零幻觉门禁（verifier.py）       │
│  · 3-Way Hybrid GraphRAG（pgvector + 词法 + Neo4j 2-Hop RRF 融合）       │
│  · EDD v2.0 35 题评测基准（evals/v2_benchmark.yaml）                      │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ OSDK 动态编译 & 确定性计算函数
┌───────────────────────────────▼─────────────────────────────────────────┐
│  L3 动态语义本体与函数层（Single Source of Truth: ontology/*.yaml）       │
│  · 12 对象 / 20 关系 / 5 认证指标 / 4 语义函数 / 5 动力学动作             │
│  · Hybrid OSDK Compiler（YAML → 参数化 SQL / 有界 Cypher + SQLGlot AST） │
│  · 4M1E 精确 Fisher 引擎 · What-If 成本仿真 · HITL 前置校验与双库回滚     │
└──────────────┬──────────────────────────────────┬───────────────────────┘
               │                                  │
┌──────────────▼────────────────────┐  ┌──────────▼───────────────────────┐
│  L2 多模持久化底座（Polyglot）     │  │  L1 实时感知与有状态流层（可选） │
│  · PostgreSQL 16 + pgvector       │  │  · Redpanda（Kafka 兼容）        │
│    万级 UnitSN 事实表 / 向量检索   │  │  · Apache Flink 1.20 SQL         │
│    审计与案卷库 / DQ 9 规则门禁    │  │  · Stateful SPC（Cp/Cpk/Nelson） │
│  · Neo4j 5.26                     │  │  → 触发告警并实时更新 Neo4j 节点  │
│    产线/设备/治具/BOM/SOP 拓扑     │  └──────────────────────────────────┘
└───────────────────────────────────┘
```

## 二、核心技术能力与产品落点逐项拆解

### 1. 动态业务本体层（YAML + Pydantic v2）

**用在产品的哪里？**
- **本体建模工坊**（`/?ws=studio`）的全部对象、关系、指标、函数编辑与认证发布；
- **系统启动加载器**：启动时一次性解析 `ontology/objects.yaml`、`relations.yaml`、`metrics.yaml`、`functions.yaml`、`actions.yaml` 并做跨文件引用校验；
- **智能问答的元数据契约**：Agent 通过读取本体而非裸表结构来理解「一次良率 FPY 该排除返工与报废」。

**为什么非用它不可？**
没有语义本体时，大模型面对 `gold.fact_production_daily` 只能自己猜列含义，经常写出 `SUM(first_pass_qty)/SUM(input_qty)` 这种漏掉过滤条件的错误 SQL。本体把企业认证的业务口径固化在 YAML 中，让所有工具、API、前端和 Agent 共享同一份事实源（Single Source of Truth）。

:::tech{name="PyYAML + Pydantic v2" role="声明式本体定义与强类型契约校验" url="https://docs.pydantic.dev/latest/" repo="https://github.com/pydantic/pydantic" files="ontology/*.yaml, src/dataagent_ontology/ontology_loader.py, src/dataagent_ontology/studio_service.py"}
用人类可读的 YAML 声明 12 个业务对象、20 条关系、5 项认证指标、4 个计算函数与 5 个动作；Pydantic v2 在加载与发布前强制校验所有字段、主键、目标表与跨文件引用，防止损坏的本体流入线上。
:::

---

### 2. 图数据库（Neo4j 5.26）—— 用在哪里？又不该用在哪里？

**用在产品的哪里？**
- **运行台「本体图谱」可视化画布**：实时展示产线 → 设备 → 治具槽位/贴片头 → 报警码 → 故障模式 → SOP 文档 / 来料批次 / 工单的关联拓扑，提问后自动高亮本次推理经过的节点；
- **3-Way Hybrid GraphRAG 的第 3 路召回**：通过 Cypher 2-Hop 邻域遍历把与设备/料号相关的 SOP、ECN、历史故障一并拉出；
- **本体建模工坊「同步入 Neo4j」**：声明式增量 `MERGE` 同步；
- **实时数字孪生状态更新**：当流计算检测到炉温超限/漂移或人工批准锁定治具时，同步更新对应 Neo4j 节点状态属性。

:::callout{type="warn" title="架构核心权衡：为什么 10,400 台 UnitSN 故意不写入 Neo4j？"}
这是工业界真实的多模持久化（**Polyglot Persistence**）最佳实践。如果把上万甚至上千万台单机序列号（UnitSN）及每道工序过站记录全部塞进图数据库，会导致节点和边爆炸、内存飙升、图遍历变慢。因此本项目将 **高基数明细事实表（10,400 UnitSN + 24,975 过站事件）留在 PostgreSQL** 做高速聚合与精确检验，只把 **中低基数拓扑骨架（产线、机台、治具槽位、贴片头、物料、批次、工单、故障、SOP）同步到 Neo4j**，各司其职！
:::

:::tech{name="Neo4j 5.26 Community" role="多跳业务拓扑与数字孪生图谱" url="https://neo4j.com/docs/" repo="https://github.com/neo4j/neo4j" files="infra/neo4j/constraints.cypher, src/dataagent_ontology/knowledge_store/neo4j_store.py, src/dataagent_ontology/data_pipeline/neo4j_sync.py"}
负责有界跳数关系穿透（traverse_links）、图谱可视化高亮、GraphRAG 实体 2-Hop 邻域扩展以及设备/治具/批次状态实时孪生。
:::

---

### 3. 关系事实数仓与向量库（PostgreSQL 16 + pgvector + psycopg 3）

**用在产品的哪里？**
- **万级单机事实层**：`gold.dim_unit_sn`（10,400 台单机）与 `gold.fact_unit_process_events`（24,975 条时态过站事件），利用 `psycopg` 原生 `COPY` 协议在 **0.47 秒** 完成全量灌库；
- **9 规则数据质量门禁（DQ Gate）**：战情指挥舱左上角实时执行的 9 条完整性/孤儿率/空值率校验；
- **非结构化知识向量检索**：`knowledge.sop_chunks` 表使用 `pgvector` 存 SOP、设备手册、ECN 变更单、8D 报告切片向量；
- **审计与战情持久化**：`audit.action_proposals`、`audit.investigation_cases`、`audit.agent_traces`、`gold.fact_spc_events`。

:::tech{name="PostgreSQL 16 + pgvector + psycopg 3" role="万级事实聚合、向量检索与事务审计" url="https://www.postgresql.org/docs/16/" repo="https://github.com/pgvector/pgvector" files="src/dataagent_ontology/data_pipeline/pg_etl.py, src/dataagent_ontology/knowledge_store/pg_store.py, src/dataagent_ontology/data_pipeline/data_quality.py"}
用单一强一致关系型底座同时承载高吞吐单机明细、向量相似度检索和审计事务，大幅降低中小型智能工厂落地门槛。
:::

---

### 4. 动态语义编译（Hybrid OSDK + SQLGlot）

**用在产品的哪里？**
- **智能问答与运行台 / 战情指挥舱**的所有结构化对象查询（`query_objects`）与指标查询（`query_metric`）；
- **衍生指标计算**：例如直通率 `rolled_throughput_yield = smt_fpy * fatp_fpy` 及 7 天滑动基线 Z-Score 异常检测。

**技术原理**：大模型只输出结构化的对象名、过滤条件和排序字段，由 `OntologyQueryCompiler` 根据 `ontology/objects.yaml` 白名单动态编译为参数化 SQL（`$1/$2` 绑定防注入），并利用 **SQLGlot** 做 AST 级语法与安全校验，确保永远不会执行未授权表扫描或破坏性语句。

:::tech{name="SQLGlot" role="SQL AST 解析、方言校验与安全护栏" url="https://sqlglot.com/" repo="https://github.com/tobymao/sqlglot" files="src/dataagent_ontology/osdk/query_compiler.py, src/dataagent_ontology/knowledge_store/pg_store.py"}
在 OSDK 编译器与指标查询层校验生成 SQL 的合法性与只读边界，彻底告别脆弱的字符串拼接。
:::

---

### 5. 确定性统计学归因与 What-If 决策仿真（内置零依赖计算引擎）

**用在产品的哪里？**
- **战情指挥舱核心面板**：4M1E 单机共性归因柱状图（含防误杀判定）与 What-If 三方案停线成本对比矩阵；
- **本体建模工坊「函数/纠偏」**：作为一等公民注册在 `ontology/functions.yaml` 中供 Agent 与 API 统一调用。

**为什么不让大模型直接算归因？**
大语言模型本质上是概率语言模型，面对 10,000 行过站明细既装不进上下文、也算不准统计显著性。我们把精确的 **Fisher 单侧精确检验（对数阶乘零外部科学库实现）+ Yates 校正卡方检验 + Anti-False-Kill 分类器** 封装成确定性本体函数，让算法算出确凿的 `p-value` 和相对风险倍数（如 `36.33x`），再交给大模型做业务总结与跨文档串联。

:::tech{name="内置 4M1E & What-If 决策引擎" role="零依赖精确统计检验与运营成本仿真" url="https://github.com/jiarenyou/DataAgent-Ontology" files="src/dataagent_ontology/functions/commonality_4m1e.py, src/dataagent_ontology/functions/whatif_simulator.py, ontology/functions.yaml"}
纯 Python 标准库实现 Fisher 精确检验、单机 SN 谱系追溯与三方案停线/返工/二供齐套/SOP 合规仿真，开箱零额外重型数值库依赖。
:::

---

### 6. 三路混合 GraphRAG + Fact Verifier（OpenAI SDK 兼容协议）

**用在产品的哪里？**
- **智能问答与运行台**（以及战情指挥舱第 3、第 5 阶段）的 SOP、设备手册、ECN 规范检索与回答核验。

**技术原理**：
单一向量检索面对工业编码（如 `LOT-PM8550-2611B`、`ECN-2026-088`、`SOP-FCT-001`）召回率极差。系统同时执行三路召回并用 **RRF（Reciprocal Rank Fusion）** 融合重排：
1. `pgvector` 语义向量召回（抓语义相近段落）；
2. 词法与中文/型号别名精确检索（精准锁死料号、工单号、SOP 编号）；
3. `Neo4j` 2-Hop 图邻域扩展（把设备关联的故障模式与手册一并拉出）。
生成最终回答后，**Fact Verifier** 会交叉核对回答中的关键数字与引用标签是否真实存在于本轮工具返回结果中，输出 `VERIFIED` 或告警提示。

:::tech{name="OpenAI Python SDK (兼容智谱 / DeepSeek / Ollama)" role="LLM 工具调用编排与向量嵌入" url="https://platform.openai.com/docs/api-reference" repo="https://github.com/openai/openai-python" files="src/dataagent_ontology/agent_core/ontology_agent.py, src/dataagent_ontology/knowledge_store/hybrid_rag.py, src/dataagent_ontology/agent_core/verifier.py"}
通过标准 OpenAI Chat Completions & Embeddings 协议无缝对接智谱 GLM、OpenAI、DeepSeek 或本地兼容服务，实现 Tool Calling 与多轮对话。
:::

---

### 7. 实时遥测流与有状态 SPC（Redpanda + Apache Flink 1.20）

**用在产品的哪里？**
- **工作台右上角「实时流一键启停」** 与 **运行台「实时遥测流」页签**；
- **战情指挥舱 Case 3（SPC 软漂移）**：在回流焊温区尚未冲破 `253°C` 硬红线前，通过 `Cp/Cpk` 与 **Nelson Rules 1/2/3** 提前捕获连续同侧漂移趋势。

:::tech{name="Redpanda + Apache Flink 1.20 + kafka-python-ng" role="高吞吐 IoT 遥测总线与滚动窗口流计算" url="https://flink.apache.org/" repo="https://github.com/redpanda-data/redpanda" files="infra/flink/telemetry_monitor.sql, src/dataagent_ontology/streaming/spc_engine.py, src/dataagent_ontology/streaming/stream_processor.py"}
Redpanda 提供无需 ZooKeeper 的轻量 Kafka 兼容队列；Flink SQL 负责 1 分钟滚动窗口聚合与告警；内置有状态 SPC 引擎计算过程能力指数并落库 `gold.fact_spc_events`。
:::

---

### 8. 协议标准、Web 服务与命令行（FastAPI + MCP + Typer + Rich）

**用在产品的哪里？**
- **FastAPI**：承载全部 `/api/*` REST 接口，同时直接托管 `/`、`/intro`、`/guide` 零构建前端；
- **Model Context Protocol (MCP)**：通过 `uv run --offline dao mcp` 把本项目所有本体查询、4M1E 归因、What-If 仿真和受控提案能力标准暴露给外部 AI 客户端（如 Claude Desktop、Cursor 等）；
- **Typer + Rich**：提供美观的 `dao` 命令行工具，支持脚本化演练、CI 评测与自动化调度。

:::tech{name="FastAPI + MCP + Typer + Rich" role="API 服务、标准化智能体工具协议与 CLI" url="https://modelcontextprotocol.io/" repo="https://github.com/fastapi/fastapi" files="apps/api/server.py, src/dataagent_ontology/semantic_mcp/mcp_server.py, src/dataagent_ontology/cli_entry.py"}
一套本体语义工具（semantic_mcp/tools.py）同时服务 Web UI、内置 OntologyAgent、MCP 外部生态和 CLI 终端，彻底消除重复开发。
:::

:::try{label="去本体建模工坊亲眼查看 12 对象 / 20 关系 / 4 函数 →" href="/?ws=studio"}
把刚读到的架构概念和真实界面对上号，点击左侧数仓表和右侧检查器即可看到完整的 YAML 与数据库映射。
:::
