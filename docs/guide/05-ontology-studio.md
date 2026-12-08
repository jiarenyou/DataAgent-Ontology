---
slug: 05-ontology-studio
order: 5
group: 核心模块指南
title: 本体建模工坊：动态本体与知识演化
summary: 掌握如何从真实数据库表逆向建模、可视化编辑本体图谱、认证发布 YAML、增量同步 Neo4j，并利用纠偏反馈持续进化。
primary_action_label: 进入本体建模工坊
primary_action_href: /?ws=studio
---

# 本体建模工坊：动态本体与知识演化

## 一、目的：为什么需要可视化「本体建模工坊」？

很多本体项目停留在纸面，因为让业务架构师或工程师纯手写几千行 YAML/OWL 文件既容易拼错字段名，又看不清实体之间到底怎么连通。

**本体建模工坊（Ontology Studio）**借鉴 **Palantir Foundry Ontology Manager** 的理念，提供三栏式 IDE 体验，让你能够：
- **直接看见真实数据库表结构与样本行**，避免“盲人摸象式”建模；
- **借助 AI 生成 DRAFT 草案**，但严格遵循「草案先审校、认证后生效」的治理纪律；
- **一键校验跨文件引用与数据库表字段存在性**，防止发布后把线上问数跑崩；
- **按需增量同步到 Neo4j**，同时查看所有一等公民语义函数与一线工程师沉淀的纠偏草稿补丁。

## 二、动作：从物理表到线上生效的 6 步实操

:::try{label="去本体建模工坊亲自操作一遍 →" href="/?ws=studio"}
三栏布局：左栏「PostgreSQL 数仓表浏览器」、中栏「交互式本体实体关系画布」、右栏「对象 / 关系 / 指标 / 函数与纠偏 检查器」。
:::

1. **探查底层数仓表（左栏）**：
   - 点击顶部 **「刷新 Schema」**，左侧会列出 `gold` 与 `silver` schema 下的所有真实表、列名与样例数据；
   - 点击任意表名（如 `gold.dim_fixture_slot`）即可预览字段类型。
2. **用 AI 辅助生成草案（可选）**：
   - 勾选左侧 1～2 张尚未建模的新表，点击顶部 **「AI 生成草案」**，在展开的提示栏输入一句业务说明（例如“把新表建模为设备备件对象并关联到 Machine”）；
   - AI 只会生成内存态的 **DRAFT 草案**（顶部徽章变为「未保存」），**绝不会**直接改写你的 YAML 文件。
3. **可视化新增或微调（中栏 + 右栏）**：
   - 也可直接点击顶部 **「＋ 对象」「＋ 关系」「＋ 指标」**，在右侧检查器中编辑对象名称、主键、物理表映射、Neo4j 标签或指标 SQL 公式；
   - 在中央画布拖拽节点理顺视图布局，点击节点/连线立即在右栏定位编辑。
4. **运行强校验与 Diff 对比**：
   - 点击 **「校验与 Diff」**：系统会同时执行 **Pydantic 契约校验 + 跨文件引用检查 + PostgreSQL 真实表列存在性核对**，并以 Diff 形式展示即将改动的每一行 YAML。
   - 确认无误后点击 **「认证发布」**，系统会自动在 `ontology/.backups/` 下保存时间戳备份，再原子写入 `ontology/*.yaml` 并热刷新运行态本体。
5. **声明式增量同步 Neo4j**：
   - 点击顶部 **「同步入 Neo4j」**，按需勾选要同步的对象/关系类型，后台会以幂等 `MERGE` 增量更新图数据库（安全保留现有 `ALARM` 等实时运行态属性）。
6. **查看 v2.0「函数 / 纠偏」演化面板（右栏）**：
   - 在右侧检查器切换到 **「函数 / 纠偏」** 子页签：上半区展示 `ontology/functions.yaml` 中注册的 4 个一等公民函数契约与 5 类动作矩阵；下半区汇总工程师在运行台提交的「纠偏反馈」自动合成的草稿补丁建议，形成可闭环演化的知识飞轮。

## 三、原理：YAML 唯一事实源与 Polyglot 同步边界

### 1. Single Source of Truth（单一事实源）链路

本项目中，`ontology/` 目录下的 5 份声明文件是全系统唯一的语义真相：

| 文件路径 | 定义内容 | 下游直接消费者 |
| :--- | :--- | :--- |
| `ontology/objects.yaml` | 12 个业务对象、物理表名、主键、显示名与 Neo4j 标签 | OSDK 编译器、Studio 画布、Neo4j 同步器 |
| `ontology/relations.yaml` | 20 条有向业务关系、起止对象与外键连接规则 | `traverse_links`、GraphRAG 2-Hop、声明式同步 |
| `ontology/metrics.yaml` | 5 项认证指标（含 FPY、OEE 及衍生 RTY 公式与过滤口径） | `query_metric`、7 天 Z-Score 异常检测 |
| `ontology/functions.yaml` | 4 个一等公民计算函数（入参 Schema、目标对象、Python 入口） | MCP Server、Agent Tool 注册表、Studio 面板 |
| `ontology/actions.yaml` | 5 类动力学写回动作（前置条件、双库副作用、回滚开关） | `ActionStore` 审批引擎、战情自动起草器 |

任何在建模工坊发布或手动修改的变更，只要通过 `uv run --offline dao validate-ontology`，就会同步驱动 API、CLI、MCP、OSDK 与前端图谱，不需要改 5 处硬编码。

### 2. 为什么对象要区分 `PG Only` 与 `PG + Neo4j`？

在 `ontology/objects.yaml` 中你会注意到：`UnitSN`（10,400 台单机）没有全量同步到 Neo4j，而 `FixtureSlot`、`PlacementHead`、`Machine`、`MaterialLot` 等拓扑节点同步到了 Neo4j。
这就是前面强调的 **Polyglot Persistence** 原则——把高基数时态明细留在关系型数仓（靠索引和 `COPY` 跑毫秒级聚合），把中低基数实体关系图谱放进 Neo4j（靠原生邻接指针跑毫秒级多跳遍历）。

:::tech{name="PyYAML + Pydantic v2 + Neo4j Declarative MERGE" role="本体契约校验、原子发布备份与无损图谱同步" url="https://docs.pydantic.dev/latest/" repo="https://github.com/yaml/pyyaml" files="src/dataagent_ontology/ontology_loader.py, src/dataagent_ontology/studio_service.py, src/dataagent_ontology/data_pipeline/declarative_neo4j_sync.py"}
`studio_service.py` 在写盘前执行完整表列核对并自动落盘快照备份；`declarative_neo4j_sync.py` 采用批量 `UNWIND + MERGE` 增量同步，确保不会误覆盖实时流写入的机台告警属性。
:::

## 四、调整：如何扩展新对象、新指标或新函数？

### 第一层：低代码配置调整（直接在 UI 或 YAML 完成）
- **调整认证指标口径（如修改一次良率过滤规则或新增衍生指标）**：
  - 方式 A：直接在 **本体建模工坊** 点击「＋ 指标」并认证发布；
  - 方式 B：编辑 `ontology/metrics.yaml` 后运行：
    ```bash
    uv run --offline dao validate-ontology
    ```
- **新增业务对象与关系**：在工坊勾选 PG 新表 → 生成草案 → 校验发布 → 点击「同步入 Neo4j」，`query_objects` 与 `traverse_links` 无需重启代码即自动识别该新对象！

### 第二层：源码级二次开发锚点
- **注册新的确定性计算函数（Ontology Function）**：
  1. 在 `src/dataagent_ontology/functions/` 下新增 Python 函数（例如计算某条产线产能瓶颈 `analyze_bottleneck`）；
  2. 在 `ontology/functions.yaml` 中声明函数名、参数 Schema 与 `entrypoint`；
  3. 在 `src/dataagent_ontology/semantic_mcp/tools.py` 与 `mcp_server.py` 中将其注册为工具，即可同时被 Agent、MCP 与 Studio 识别。
- **自定义反馈草稿合成规则**：编辑 `src/dataagent_ontology/knowledge_store/action_store.py` 中的 `synthesize_feedback_draft_patches()` 函数。
