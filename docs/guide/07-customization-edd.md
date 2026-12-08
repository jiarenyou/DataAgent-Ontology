---
slug: 07-customization-edd
order: 7
group: 改造与排障
title: 改造成你自己的业务系统（二开与 EDD 评测）
summary: 面向希望把本项目迁到自己工厂或学习深度二开的工程师：接入真实数据库、切换模型、接入 MCP 生态与用 35 题 EDD 守住质量底线。
primary_action_label: 查看 EDD 评测面板
primary_action_href: /?ws=runtime&tab=evals
---

# 改造成你自己的业务系统（二开与 EDD 评测）

## 一、目的：从「能跑通的参考架构」变成「你自己的生产/学习项目」

这套代码库的价值不仅在于“点一遍演示”，更在于它是一个**完整、干净、模块边界清晰的脚手架**。无论你想：
- 把手机制造换成 **汽车总装 / 光伏组件 / 锂电电芯 / 医药 GMP** 业务场景；
- 接上自己公司的只读 PostgreSQL / StarRocks / ClickHouse 数仓；
- 或者把它作为 **MCP Server** 挂载进 Cursor / Claude Desktop；

都可以按下面这份改造地图精确落刀，并用内置的 **EDD（Eval-Driven Development，评测驱动开发）** 验证每次修改没有导致准确率退化。

## 二、改造地图：4 个高频二次开发场景

### 场景 1：把模拟数据替换成你自己的业务数据（换行业 / 接真库）

只需沿着「**物理表 → 本体 YAML → 知识文档 → 校验同步**」4 步即可切换领域：

| 步骤 | 操作路径 / 文件 | 你要做的事 |
| :---: | :--- | :--- |
| **1** | `.env` (`POSTGRES_DSN`, `NEO4J_URI`) | 指向你自己的只读业务数据库或测试实例 |
| **2** | `ontology/objects.yaml`, `relations.yaml`, `metrics.yaml` | 直接在 **本体建模工坊** 扫描新库表生成草案并认证发布（或直接编辑 YAML） |
| **3** | `data/sops/` + `uv run --offline dao ingest-sops` | 放入你所在行业的 SOP、故障手册、变更单，自动重新切片并写入 `pgvector` |
| **4** | `uv run --offline dao validate-ontology` | 验证所有对象表列、外键关系与指标公式与新数据库 100% 匹配 |

:::callout{type="tip" title="学习建议：最小成本先试一个新对象"}
如果你想先练手，不必推倒重来：先在 PostgreSQL 建一张模拟新表（如 `gold.dim_supplier` 供应商评分表），打开 **本体建模工坊**，体验一次「刷新 Schema → AI 生成草案 → 校验与 Diff → 认证发布 → 同步入 Neo4j → 立刻在问答台用 `query_objects` 查到新对象」的完整闭环！
:::

### 场景 2：切换大模型与本地私有化模型

系统通过标准 OpenAI 协议调用模型（`src/dataagent_ontology/config.py`），支持零代码切换主流云端或本地模型：

```env
# 示例 A：智谱 GLM（默认）
LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4/
LLM_MODEL=glm-4-plus
EMBEDDING_MODEL=embedding-3

# 示例 B：DeepSeek / OpenAI 兼容网关
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat

# 示例 C：内网 Ollama 私有化部署（零数据出厂）
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen2.5:14b
EMBEDDING_MODEL=bge-m3
```

### 场景 3：将本项目作为标准 MCP Server 接入外部 AI 客户端

你不需要只在内置 Web 界面里使用这些本体能力。运行以下命令即可以标准 stdio 模式启动 **Model Context Protocol (MCP)** 服务（定义见 `src/dataagent_ontology/semantic_mcp/mcp_server.py`）：

```bash
uv run --offline dao mcp
```

在支持 MCP 的客户端（如 Claude Desktop、Cursor 或自研 Agent 框架）中配置该启动命令后，外部智能体即可直接调用本项目全部语义工具（`query_objects`、`traverse_links`、`query_metric`、`run_4m1e_commonality`、`simulate_mitigation_scenarios`、`search_knowledge_hybrid`、`propose_*` 等），天然继承本项目的所有口径护栏与防误杀能力。

:::tech{name="Model Context Protocol (MCP)" role="AI 智能体与企业业务语义层的标准连接协议" url="https://modelcontextprotocol.io/introduction" repo="https://github.com/modelcontextprotocol/python-sdk" files="src/dataagent_ontology/semantic_mcp/mcp_server.py, src/dataagent_ontology/semantic_mcp/tools.py"}
把企业级数据治理、图谱遍历与统计归因封装为标准 MCP Tools，实现“一次本体建模，处处智能体复用”。
:::

## 三、EDD 评测驱动开发：怎么证明你的改动没有越改越差？

很多 AI 项目改了一行 Prompt 或换了一个模型，表面看不错，暗地里原来答对的题全崩了。本项目内置了 **35 题工业评测基准（`evals/v2_benchmark.yaml`，Q01–Q35）** 与 **25 项离线确定性单元测试**。

### 评测集覆盖的核心护栏
- **正向必选工具断言（`required_tools`）**：例如问 4M1E 归因必须调用 `run_4m1e_commonality`，不允许大模型口胡；
- **负向禁令护栏（`forbidden_tools`）**：例如 Case 2 治具误杀题**严禁**调用 `propose_quarantine_material_lot` 误锁来料批次；
- **口径与引用核对**：校验 FPY/RTY/Z-Score 数值在容差范围内，且附带正确 SOP/ECN 引用。

### 运行验证命令

```bash
# 1. 运行全部 25 项离线确定性单元测试（无需 LLM 密钥，约 0.6 秒完成）
uv run --offline python -m unittest \
  tests/test_core_guardrails.py \
  tests/test_milestone1_causal_4m1e.py \
  tests/test_milestone2_osdk_whatif_actions.py \
  tests/test_milestone3_spc_rag_warroom.py -v

# 2. 运行 35 题 v2.0 EDD 评测（对比本体模式与基线表现，结果写入 evals/results/）
uv run --offline dao eval --suite v2
```

:::try{label="去运行台查看 EDD 评测结果面板 →" href="/?ws=runtime&tab=evals"}
每次运行 `dao eval` 后的历史成绩对比会自动呈现在「EDD 评测」页签中，直观跟踪准确率演进趋势。
:::
