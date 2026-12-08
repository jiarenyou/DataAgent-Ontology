---
slug: 04-runtime-graphrag
order: 4
group: 核心模块指南
title: 智能问答、图谱联动与 3-Way GraphRAG
summary: 学会用好智能问答与运行台：三种 AI 范式对比实操、图谱高亮联动、三路混合检索与 Fact Verifier 防幻觉原理、换模型与加知识库教程。
primary_action_label: 进入智能问答与运行台
primary_action_href: /?ws=runtime
---

# 智能问答、图谱联动与 3-Way GraphRAG

## 一、目的：为什么普通问答在工厂会“一本正经地胡说八道”？

企业落地工业 AI 问答时，最常踩两个坑：
1. **Text-to-SQL 直接写裸表查询**：表字段晦涩、多表 JOIN 复杂、业务过滤条件藏在口头约定里（比如计算一次良率 FPY 必须排除返工单与试产单），结果算出的数字和质量部报表永远对不上。
2. **纯向量 RAG 查文档**：工业现场充斥着精确编码（`PM8550`、`ECN-2026-088`、`SMT-L01-RF01`），纯向量嵌入对精确编号极不敏感，经常召回不相干的切片，而且完全算不出实时数据指标。

**智能问答与运行台**内置了 **三种可实时切换的模式**，让你亲眼对比「本体架构」相比两种传统基线的巨大差异。

## 二、动作：界面操作与三模式对比体验

:::try{label="打开智能问答与运行台体验对比 →" href="/?ws=runtime"}
左侧是可拖拽调宽的多轮对话面板，右侧是 5 个联动探索页签（本体图谱 / 受控动作审批 / 实时遥测流 / EDD 评测 / 执行轨迹）。
:::

### 推荐实操流程

1. **点击预设快捷问题，体验本体模式**：
   - 在左侧对话区保持模式为 **本体模式（Ontology）**，点击一条预设问题，或输入：
     > `对比 SMT-L01 的一次良率，并追踪 LOT-PM8550-2611B 影响了哪些工单？按 ECN-2026-088 应该如何处理？`
   - 观察返回气泡上方会列出**实际调用的语义工具链**（例如 `query_metric`、`run_4m1e_commonality`、`search_knowledge_hybrid`、`traverse_links`）以及 `FACT_VERIFIER` 核验标记。
2. **观察右侧「本体图谱」自动联动高亮**：
   - 回答生成后，右侧 Neo4j 交互画布会自动高亮本轮问答命中的节点（设备、批次、工单、SOP）；
   - 点击画布上方 **「仅看高亮」** 可瞬间过滤掉无关节点，只聚焦本次排查的因果子图；支持滚轮缩放、拖拽画布与点击任意节点查看详情属性。
3. **切换到另外两个基线模式问同一个问题**：
   - 把顶部模式切换为 **Baseline Text-to-SQL** 或 **Baseline Vector RAG**，再问一次“SMT-L01 一次良率是多少”或“ECN-2026-088 的首件验证要求是什么”，直观感受裸表口径漂移与纯向量漏检。
4. **提交纠偏反馈（知识演化入口）**：
   - 切换到右侧 **「执行轨迹（Traces）」** 页签，可以看到每一轮问答的完整工具入参、出参与耗时；对任意回答提交纠偏反馈后，系统会将其沉淀到 **本体建模工坊 → 函数/纠偏** 演化闭环中。

## 三、原理：三路混合 GraphRAG、OSDK 编译与 Fact Verifier

### 1. 为什么用 3-Way Hybrid GraphRAG？

在 `src/dataagent_ontology/knowledge_store/hybrid_rag.py` 中，一次知识检索会并行触发三路召回，再通过 **RRF（Reciprocal Rank Fusion，倒数排名融合）** 合并并做确定性重排：

| 召回通道 | 底层技术 | 擅长解决的问题 |
| :--- | :--- | :--- |
| **第 1 路 · 稠密向量检索** | PostgreSQL `pgvector` 余弦距离 | 理解自然语言语义（如“上电短路发烫”匹配“静态电流超限 850mA”） |
| **第 2 路 · 词法与别名精确匹配** | SQL/词法打分 + 中文与工业型号别名提取 | 精准锁死 `ECN-2026-088`、`SOP-FCT-001`、`PM8550` 等编码，绝不漂移 |
| **第 3 路 · 图谱 2-Hop 邻域扩展** | Neo4j Cypher 2 跳遍历 | 从问题中提取实体（设备/料号），顺藤摸瓜拉出关联的故障模式与 OEM 维修手册 |

每条召回片段都带有标准化引用标签（如 `[SOP-FCT-001#chunk2]`），确保回答句句有出处。

### 2. Hybrid OSDK 编译器：把安全边界握在代码手里

当 Agent 需要查询业务对象或计算衍生指标时，不会手写自由 SQL，而是调用：
- `query_objects`：根据 `ontology/objects.yaml` 映射字段与表名，由 `OntologyQueryCompiler` 动态生成参数化 SQL，并用 **SQLGlot** 校验 AST 只读合法性；
- `traverse_links`：根据 `ontology/relations.yaml` 校验关系白名单，编译带最大跳数限制（`1..3` 跳）的 Cypher 查询；
- `query_metric`：读取 `ontology/metrics.yaml` 中的认证公式，支持复合衍生指标（如 `rolled_throughput_yield = smt_fpy * fatp_fpy`）的安全 AST 求值及 7 天滑动基线 **Z-Score** 对比。

### 3. Fact Verifier（事实一致性门禁）

在 `src/dataagent_ontology/agent_core/verifier.py` 中，模型输出最终结论前会过一遍确定性核验器：抽取回答中出现的关键业务实体 ID、核心数值指标与文档引用标签，与本轮所有工具实际返回的 JSON 证据逐一比对，标注 `VERIFIED` 或指出未证实声明，从机制上抑制大模型幻觉。

:::tech{name="pgvector + Neo4j + SQLGlot + OpenAI SDK" role="三路混合检索、安全查询编译与智能体编排" url="https://github.com/pgvector/pgvector" files="src/dataagent_ontology/agent_core/ontology_agent.py, src/dataagent_ontology/knowledge_store/hybrid_rag.py, src/dataagent_ontology/osdk/query_compiler.py, src/dataagent_ontology/agent_core/verifier.py"}
将结构化确定性查询（OSDK）、图谱多跳遍历（Neo4j）与混合文档检索（GraphRAG）统一封装在 `semantic_mcp/tools.py` 中，让 Agent 专注推理编排而非裸表猜词。
:::

## 四、调整：换模型、加文档与调优检索

### 第一层：配置级调整（无需改代码）
1. **切换大语言模型或 Embedding 模型**：修改项目根目录 `.env` 文件后重启 `dao serve`：
   ```env
   LLM_API_KEY=你的API密钥
   LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4/   # 可替换为 OpenAI / DeepSeek / 本地 Ollama
   LLM_MODEL=glm-4-plus
   EMBEDDING_MODEL=embedding-3
   ```
2. **往知识库新增自己的 SOP / ECN / 8D 文档**：
   - 将新的 `.pdf` 或 `.md` 文件放入知识文档目录（`data/sops/`），运行入库命令即可自动切片、向量化并写入 `knowledge.sop_chunks`：
   ```bash
   uv run --offline dao ingest-sops
   ```

### 第二层：源码级二次开发锚点
- **调整三路 RRF 融合权重或别名词典**：编辑 `src/dataagent_ontology/knowledge_store/hybrid_rag.py` 中的 `rrf_k` 常数、各路权重以及中文/型号实体正则提取规则。
- **微调 Agent 系统提示词与工具路由纪律**：编辑 `src/dataagent_ontology/agent_core/ontology_agent.py` 中的 `SYSTEM_PROMPT`。
- **扩展 Fact Verifier 核验规则**：在 `src/dataagent_ontology/agent_core/verifier.py` 增加特定业务数字（如成本金额、批次号格式）的强制交叉校验逻辑。
