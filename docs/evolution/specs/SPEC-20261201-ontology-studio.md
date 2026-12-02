---
project: DataAgent-Ontology
repo: jiarenyou/DataAgent-Ontology
type: spec
status: approved
source_of_truth: repo
date: 2026-12-01
tags: [orca-ai-team, spec, architecture, DataAgent-Ontology]
---

# 工程任务书：DataAgent-Ontology 新增「Ontology Studio（可视化本体建模与数仓映射工坊）」

- **Spec ID**：`SPEC-20261201-ontology-studio`
- **目标仓库**：`jiarenyou/DataAgent-Ontology`（`/Volumes/磁盘1/github-project/DataAgent-Ontology`，基准分支 `main`）
- **关联前置文档**：
  - 调研简报（Obsidian）：`research/2026-11-30-visual-modeling-and-auto-ontology.md`
  - 架构提案（Obsidian）：`architecture/2026-12-01-proposal-ontology-studio.md`
- **决策状态**：老板已于 `2026-12-01` 明确批准 **方案 B（标准推荐版）**

---

## 1. 目标与背景

当前 `DataAgent-Ontology`（`v1.2.0`）已具备 5 个运行态工作台页签（本体知识图谱、实时遥测流、受控 Action 审批台、EDD 评测看板、Trace 与纠偏），但缺少**上游建模与数仓映射入口**：新增或调整本体对象、关系与指标口径时，只能手工跨 `ontology/*.yaml`、`neo4j_sync.py` 维护并重启服务。

本任务旨在融合 `Canner/WrenAI`（表字段与业务语义一屏对照）、`neo4j-labs/arrows.app`（极简属性图可视化建模）与 `NVIDIA/auto-ontology`（自动 Schema Profiling 生成 DRAFT 草案 → Web UI 人工审核 Certify）三者所长，在现有零依赖 `apps/web` 工作台中落地第 6 个页签 **「Ontology Studio（本体建模工坊）」**，打通 **“PG 数仓探查 → AI 起草 / 手动精修 → 三重校验与人工认证写 YAML → 后端热刷新 → 无损增量同步入 Neo4j 活图谱”** 端到端闭环。

---

## 2. 批准方案与架构设计（方案 B：标准推荐版）

### 核心架构原则（4 条工程红线，严禁妥协）
1. **前端坚持零构建依赖**：继续使用 `apps/web/` 纯原生 HTML/CSS/SVG/JS（不引入 Node.js、React、Next.js、Vite 或外部 CDN 打包依赖），保持单命令 `uv run` 启动。
2. **后端零新增第三方依赖**：严格复用 `pyproject.toml` 现有依赖（`fastapi`、`psycopg`、`neo4j`、`openai`、`pydantic`、`pyyaml`、`sqlglot`）。
3. **草稿与生效配置物理隔离 + 认证闭环**：所有手动修改和 AI 推断结果默认处于 `DRAFT` 状态（仅在前端会话态 / 待审提交载荷中流转，绝不直接改写 `ontology/*.yaml`）；仅当用户显式点击 **「校验并认证（Validate & Certify）」** 且通过全部校验门禁后，才备份原 YAML、原子写入 `ontology/*.yaml` 并热刷新内存 `AppRuntime`。
4. **只读白名单探查 + 无损增量入图**：
   - 数仓探查仅允许读取 PostgreSQL `gold` 与 `silver` schema（严禁暴露 `audit`、`pg_catalog`、`information_schema` 以外的系统表，严禁前端传任意 SQL）；
   - Neo4j 增量同步器必须使用**无损 `MERGE`**（仅写入被认证的对象/关系，**严禁**执行 `MATCH (n) DETACH DELETE n` 清库），保护既有 `SOPDocument`、`MaintenanceTicket` 与实时流告警节点状态。

### 核心数据流
```text
PostgreSQL (gold/silver information_schema + LIMIT 5 样本)
    │
    ├─▶ GET /api/studio/schema          ──▶ 左侧数仓表/列/样本浏览器
    ├─▶ POST /api/studio/ai-draft       ──▶ LLM 生成 DRAFT 候选 Object / Relation(+mapping) / Metric
    │
    ▼
右侧 Ontology Studio 原生 SVG 元模型画布 + 表单编辑（手动新增/修改/连线，或审修 AI DRAFT）
    │
    ├─▶ POST /api/studio/validate       ──▶ 三重校验（Pydantic + sqlglot + PG 真实表/列存在性）+ Unified Diff 预览
    └─▶ POST /api/studio/certify        ──▶ 校验复核 → 备份 .bak → 原子写回 ontology/*.yaml
                                            → AppRuntime.reload_ontology() 热刷新
                                            → 可选触发声明式无损增量同步入 Neo4j (MERGE)
                                            → 切回“本体知识图谱”与“智能问数”即刻生效
```

---

## 3. 明确范围（In Scope）与边界（Out of Scope）

### In Scope（本次必须交付）
1. **元模型扩展（100% 向后兼容）**：在 `ontology_loader.py` 中为 `RelationDef` 增加**可选**的 `mapping: RelationMappingDef | None = None`（声明物理来源表、源主键列、目标主键列及属性列映射）。
2. **运行时热刷新**：在 `AppRuntime` 中实现线程安全/原子替换的 `reload_ontology()`，同步刷新 `self.ontology`、`self.pg_store.ontology`、`self.action_store.ontology`。
3. **Studio 后端服务层（新增 `src/dataagent_ontology/studio_service.py`）**：
   - PG 只读 Schema 探查（`gold`、`silver` schema 下的表名、列名、类型、表/列注释、主外键提示及最多 5 行样本）；
   - AI 草案生成器（输入选中的 PG 表清单与现有本体上下文，调用现有 OpenAI 兼容客户端输出严格结构化 JSON，全部条目强制标记 `status: "DRAFT"`，并附带 `confidence` 与 `rationale`）；
   - 三重校验与 Unified Diff 生成器（校验 `OntologyRegistry` 交叉引用、`sqlglot` 解析指标表达式与 `mandatory_filters`、核验 `gold_table`/`source_table`/`primary_key`/`allowed_dimensions` 及 `RelationDef.mapping` 在 PG 中真实存在）；
   - 原子认证落盘器（校验通过 → 备份现有 YAML 至 `ontology/.backups/<timestamp>/` → 临时文件写入 + `os.replace` 原子替换 `objects.yaml` / `relations.yaml` / `metrics.yaml` → 调用 `runtime.reload_ontology()`）。
4. **声明式无损增量 Neo4j 同步器（新增 `src/dataagent_ontology/data_pipeline/declarative_neo4j_sync.py`）**：
   - 基于已认证的 `ObjectDef`（含 `gold_table`、`primary_key`、`neo4j_label`、`properties`）和带有 `mapping` 的 `RelationDef`，按白名单标识符校验动态组装参数化 SQL 读取 PG 数据，再使用参数化 `UNWIND ... MERGE` 增量写入 Neo4j，并创建缺失的唯一约束（`CREATE CONSTRAINT ... IF NOT EXISTS`）；
   - 支持指定对象/关系子集增量同步，**绝不删除**既有节点与边。
5. **图谱动态对象兼容**：
   - `Neo4jKnowledgeStore.get_full_graph(ontology: OntologyRegistry | None = None)` 优先根据 `ontology.objects` 中声明的 `primary_key` 提取节点业务 ID，消除仅支持硬编码 9 种 `pk_fields` 的限制；
   - 前端 `apps/web/app.js` 解除 `TYPE_META` 仅支持 9 种对象的硬编码限制，为新增的任意 `neo4j_label` 提供确定性调色板与动态分列布局。
6. **FastAPI Studio REST API**（挂在 `apps/api/server.py`）：
   - `GET /api/studio/schema`
   - `GET /api/studio/ontology`
   - `POST /api/studio/ai-draft`
   - `POST /api/studio/validate`
   - `POST /api/studio/certify`
   - `POST /api/studio/sync-neo4j`
7. **前端第 6 页签「Ontology Studio」**（`apps/web/index.html`、`apps/web/app.js`、`apps/web/styles.css`）：
   - 三栏/左右分栏紧凑布局：左侧 PG 数仓表/列/样本抽屉（支持勾选表触发「AI 生成草案」）；中间原生 SVG 元模型画布（展示全部 Object 节点 + Relation 有向边，支持点击查看与数仓表的高亮对应、拖拽排布、手动「+ 新建对象」「+ 新建关系」「+ 新建指标」）；右侧检查与编辑面板（对象/关系/指标表单 + AI DRAFT 审核卡片逐条「采纳到画布 / 丢弃」+「预览 Diff 与校验」弹窗/面板 +「确认认证并写入」按钮 +「增量同步入 Neo4j」按钮）。
8. **完整离线单测**：在 `tests/test_studio.py` 补齐所有核心逻辑与安全护栏单测，且既有 `tests/test_core_guardrails.py` 100% 保持通过。

### Out of Scope（明确不准动）
- **禁止**引入 Node.js / npm / React / Next.js / Tailwind / CDN 外部 JS 库。
- **禁止**修改 `pyproject.toml` 新增任何第三方运行时依赖。
- **禁止**破坏或修改现有 `ontology/objects.yaml`、`relations.yaml`、`metrics.yaml`、`actions.yaml` 中的既有 9 对象、17 关系、4 指标、2 Action 语义内容（避免破坏现有 Phase 1/2 评测基准与单测断言）。
- **禁止**修改或删除 `src/dataagent_ontology/data_pipeline/neo4j_sync.py` 既有 CLI 全量重建流程（增量同步作为独立新模块 `declarative_neo4j_sync.py` 共存）。
- **禁止**实现无人工确认的“AI 自动写盘 / 自动入图”通道。
- **禁止**修改现有 5 个运行态页签（`graph`、`stream`、`actions`、`evals`、`traces`）除动态适配新对象配色外的业务逻辑。
- **禁止**为 Studio 增加用户登录/RBAC 权限系统或多数据库方言（本版仅面向本地 PostgreSQL + Neo4j）。

---

## 4. 涉及模块与接口变化

### 4.1 元模型扩展：`src/dataagent_ontology/ontology_loader.py`
新增可选映射模型（不破坏任何现有 YAML）：
```python
class RelationMappingDef(BaseModel):
    source_table: str          # e.g. "gold.dim_material_lot" (schema.table)
    from_column: str           # 对应 from_object.primary_key 的列名
    to_column: str             # 对应 to_object.primary_key 的列名
    property_columns: dict[str, str] = Field(default_factory=dict)  # rel_prop -> table_col
```
在 `RelationDef` 中增加：
```python
mapping: RelationMappingDef | None = None
```
所有 `ObjectDef.neo4j_label`、`RelationDef.name`、`primary_key`、`gold_table`、`source_table` 及 `RelationMappingDef` 的表名/列名在校验阶段均需通过严格标识符正则（表名：`^(gold|silver)\.[a-zA-Z_][a-zA-Z0-9_]*$`；列名/标签/关系名：`^[a-zA-Z_][a-zA-Z0-9_]*$`）校验，防止 SQL/Cypher 注入。

### 4.2 热加载：`src/dataagent_ontology/runtime.py`
在 `AppRuntime` 新增方法：
```python
def reload_ontology(self) -> OntologyRegistry:
    new_ontology = load_ontology()
    self.ontology = new_ontology
    self.pg_store.ontology = new_ontology
    self.action_store.ontology = new_ontology
    return new_ontology
```
注意：`apps/api/server.py` 中 `/api/graph` 调用 `rt.neo4j_store.get_full_graph(ontology=rt.ontology)`，使新认证的对象主键立即在运行态图谱生效。

### 4.3 Studio 服务层：`src/dataagent_ontology/studio_service.py`
提供 5 个核心纯函数/服务方法（均支持注入 mock 连接/客户端以便离线单测）：
1. `inspect_warehouse_schema(pg_dsn: str, schemas: tuple[str, ...] = ("gold", "silver"), sample_limit: int = 5) -> dict`
   - 从 `information_schema.tables`、`information_schema.columns`、`pg_description`（表/列注释）与 `information_schema.table_constraints`（主/外键）读取元数据；
   - 对每张白名单表执行只读 `SELECT * FROM <schema>.<table> LIMIT %s`（`sample_limit` 上限锁死为 5），日期/Decimal/JSON 值做安全 JSON 序列化；
   - 返回 `{schemas, tables: [{full_name, schema, table, comment, primary_keys, foreign_keys, columns: [...], sample_rows: [...]}]}`。
2. `export_studio_ontology(ontology_dir: Path) -> dict`
   - 读取当前 `objects.yaml`、`relations.yaml`、`metrics.yaml`（保留 `version`、`domain`、`description`、`max_traversal_hops` 等顶层元数据，以及原始 YAML 文本用于前端参考）。
3. `generate_ai_draft(settings: Settings, table_schemas: list[dict], existing_ontology: OntologyRegistry, user_hint: str = "") -> dict`
   - 使用 `settings.llm_api_key` / `settings.llm_base_url` / `settings.llm_model`（复用 OpenAI SDK）；
   - Prompt 要求仅输出合法 JSON，包含 `objects`、`relations`（带 `mapping`）、`metrics`（含 `mandatory_filters` 与 `pitfall_note`）三个列表，且仅引用 `table_schemas` 中真实存在的表与列；
   - 服务端解析后**强制给每条候选打上 `status: "DRAFT"`**，并执行预检标记每条草案的校验状态（`valid` / `warnings`），即使 LLM 返回了非法 JSON 或 API 不可用也返回清晰可读的错误信息而非 500 崩溃。
4. `validate_candidate_ontology(candidate: dict, ontology_dir: Path, pg_dsn: str | None = None, check_db: bool = True) -> dict`
   - 构造完整候选 `ObjectsFile`、`RelationsFile`、`MetricsFile` + 现有 `ActionsFile`，跑 `OntologyRegistry` 全部交叉引用校验；
   - 对每条 `MetricDef` 用 `sqlglot.parse_one(..., read="postgres")` 校验 `sql_expression` 及每条 `mandatory_filters` 条件表达式，并禁止写操作/危险 PG 函数；
   - 当 `check_db=True` 时，查询 `information_schema` 核验所有对象的 `gold_table` + `primary_key`、所有带 `mapping` 关系的 `source_table` + `from_column` + `to_column` + `property_columns`、所有指标的 `source_table` + `allowed_dimensions` 真实存在（对未落表且属于已有只读对象如 `dim_sop_document` 若存在则通过，不存在则给出明确字段级错误）；
   - 使用 `difflib.unified_diff` 生成 `objects.yaml`、`relations.yaml`、`metrics.yaml` 三份可读 Diff；
   - 返回 `{valid: bool, errors: list[str], warnings: list[str], diffs: {objects, relations, metrics}, summary: {objects_count, relations_count, metrics_count}}`。
5. `certify_and_write_ontology(candidate: dict, ontology_dir: Path, pg_dsn: str | None = None, backup_root: Path | None = None, check_db: bool = True) -> dict`
   - 必须先执行 `validate_candidate_ontology(...)`，若 `valid` 为 `False` 直接拒绝写入并抛出 `ValueError`；
   - 备份当前 `objects.yaml`、`relations.yaml`、`metrics.yaml` 到 `ontology/.backups/<YYYYMMDD_HHMMSS>/`（确保 `.gitignore` 忽略 `ontology/.backups/`，不污染 Git 仓库！）；
   - 使用临时文件 + `os.replace` 原子写回三份 YAML；
   - 返回 `{certified: True, backup_dir: str, written_files: list[str], diffs: dict}`。

### 4.4 声明式无损增量同步：`src/dataagent_ontology/data_pipeline/declarative_neo4j_sync.py`
提供 `run_declarative_incremental_sync(settings: Settings, ontology: OntologyRegistry, neo4j_driver=None, object_names: list[str] | None = None, relation_names: list[str] | None = None) -> dict`：
- **严格标识符白名单校验**：所有 `schema.table`、列名、`neo4j_label`、关系 `name` 均先用正则 + PG `information_schema` 实表实列核验；
- **无损约束创建**：对目标对象执行 `CREATE CONSTRAINT IF NOT EXISTS FOR (n:<Label>) REQUIRE n.<pk> IS UNIQUE`；
- **无损节点 `MERGE`**：从 `gold_table` 仅读取对象 `properties` 声明且存在于 PG 的列，参数化执行 `UNWIND $rows AS row MERGE (n:<Label> {<pk>: row.<pk>}) SET n += row`（排除 `None` 主键行，日期转 ISO 字符串）；
- **无损关系 `MERGE`**：仅处理配置了 `mapping` 的关系，从 `mapping.source_table` 读取 `from_column`、`to_column` 及 `property_columns`，参数化执行：
  ```cypher
  UNWIND $rows AS row
  MATCH (a:<FromLabel> {<from_pk>: row._from_id})
  MATCH (b:<ToLabel> {<to_pk>: row._to_id})
  MERGE (a)-[r:<REL_NAME>]->(b)
  SET r += row._props
  ```
- **严禁执行任何 `DELETE` / `DETACH DELETE`**；
- 返回 `{synced_objects: {name: count}, synced_relations: {name: count}, skipped_relations_without_mapping: list[str]}`。

### 4.5 FastAPI 路由契约：`apps/api/server.py`
- `GET /api/studio/schema?schemas=gold,silver&sample_limit=5` → 返回 PG 元数据与样本（`sample_limit` 服务端强制 `1 <= sample_limit <= 5`）。
- `GET /api/studio/ontology` → 返回当前加载的本体结构与元信息。
- `POST /api/studio/ai-draft` → Body: `{tables: list[str], hint: str = ""}` → 返回 `{status: "DRAFT", draft: {objects, relations, metrics}, warnings: list[str]}`。
- `POST /api/studio/validate` → Body: `{objects, relations, metrics, check_db: bool = True}` → 返回校验结果与 YAML Diff。
- `POST /api/studio/certify` → Body: `{objects, relations, metrics, sync_neo4j: bool = False, sync_object_names: list[str] | None = None, sync_relation_names: list[str] | None = None}` → 校验落盘 + `rt.reload_ontology()` + 如 `sync_neo4j=True` 执行无损增量入 Neo4j，返回 `{certified, backup_dir, ontology_counts, sync_result}`。
- `POST /api/studio/sync-neo4j` → Body: `{object_names: list[str] | None = None, relation_names: list[str] | None = None}` → 触发声明式无损增量同步并返回同步统计。

### 4.6 前端交互：`apps/web/index.html`、`apps/web/app.js`、`apps/web/styles.css`
- 在 `.tabs-bar` 新增第 6 个页签按钮：`本体建模工坊 (Studio)`（`data-tab="studio"`）。
- `tab-studio` 布局（复用现有浅色工程风设计变量，响应式自适应）：
  1. **顶部工具栏**：状态徽标（`已认证` / `有未保存修改` / `含 N 条 DRAFT 草案`）、按钮「↻ 刷新数仓 Schema」「✨ AI 生成本体草案」「＋ 新建对象」「＋ 新建关系」「＋ 新建指标」「✓ 校验并预览 Diff」「⚡ 同步入 Neo4j」。
  2. **左侧抽屉（PG 数仓浏览器）**：按 `gold` / `silver` 分组列出表；每张表带复选框（供 AI 起草选用）；点击表名展开字段列表（主键/外键/类型/注释）+ 可折叠前 5 行样本预览；若该表已绑定到某个本体对象，显示绿色绑定徽章并联动高亮画布节点。
  3. **中间画布（原生 SVG 本体元模型图）**：
     - 展示所有 `ObjectDef` 节点卡片（显示中文名、英文名、`gold_table`、主键、`DRAFT` 虚线橙色边框 vs 已认证实线边框）和 `RelationDef` 有向箭头（标注关系名与是否配置 `mapping`）；
     - 支持点击节点/边选中编辑、拖拽调整位置、点击空白或「新建关系」快速在两个对象间建立连线；
     - 底部可切换「指标口径列表（Metrics）」，展示各指标的 `source_table`、`sql_expression`、`mandatory_filters` 与 `pitfall_note` 并支持点击编辑。
  4. **右侧面板（检查器 / AI DRAFT 审核 / 认证 Diff）**：
     - 选中对象/关系/指标时展示结构化表单（数仓表名与列名提供来自左侧 Schema 的下拉/自动补全，降低手打拼写错误）；
     - AI 生成草案后，以清晰的 `DRAFT` 审核卡片列出每条候选对象/关系/指标及其推理说明，支持单条「采纳（移入待认证画布）」「修改后采纳」「丢弃」；
     - 点击「校验并预览 Diff」后展示三重校验结果（红/绿）与 YAML Unified Diff，校验全绿才点亮「确认认证并写入 YAML（可选同时增量入 Neo4j）」按钮；认证成功后自动刷新顶部 KPI/计数、左侧问数上下文及“本体知识图谱”页签。
- **图谱页签兼容**：`apps/web/app.js` 中 `getTypeMeta(label)` 优先查 `TYPE_META[label]`，未命中时基于 `label` 哈希从固定工程色板返回稳定颜色与动态列位，保证新认证对象在“本体知识图谱”页签正常显示与筛选。

---

## 5. 验收标准（DoD）

所有以下检查项必须全部通过（离线可独立复现，且在本地 PG/Neo4j 可用时补做端到端冒烟）：
1. **代码风格与既有测试零回归**：
   - `uv run ruff check src apps tests` 退出码为 0；
   - `uv run pytest tests/test_core_guardrails.py` 全部通过；
   - `uv run python -m dataagent_ontology.ontology_loader` 校验通过（既有 9 对象、17 关系、4 指标、2 Action 保持不变）。
2. **新增 Studio 单元测试（`tests/test_studio.py`）全部通过**（`uv run pytest` 全绿），至少覆盖：
   - `RelationDef` 有无 `mapping` 均向后兼容通过校验，非法表名/列名/标签被正则安全护栏拦截；
   - Schema 探查拒绝非 `gold`/`silver` schema（如 `audit`、`pg_catalog`）且 `sample_limit` 强制封顶 5；
   - 校验器拦截非法 `sql_expression`、含 `DELETE`/`pg_sleep` 的 `mandatory_filters`、以及引用不存在表/列的映射；
   - `certify_and_write_ontology` 仅在校验通过后才在临时目录生成备份并原子写回 YAML，校验失败时原 YAML 字节级不变；
   - `generate_ai_draft`（mock LLM 响应）强制为全部条目注入 `status: "DRAFT"`，且面对脏 JSON / 异常能优雅返回错误；
   - `run_declarative_incremental_sync`（mock PG + mock Neo4j session）验证生成的所有 Cypher 仅含 `CREATE CONSTRAINT ... IF NOT EXISTS` 与 `MERGE`，**绝不包含 `DELETE` / `DETACH DELETE`**，且正确跳过无 `mapping` 的旧关系；
   - `AppRuntime.reload_ontology()` 更新 `ontology`、`pg_store.ontology`、`action_store.ontology` 一致性；
   - `Neo4jKnowledgeStore.get_full_graph(ontology=...)` 正确使用新注册对象的自定义 `primary_key` 而非退化为 `elementId`；
   - FastAPI TestClient 覆盖 `/api/studio/ontology`、`/api/studio/validate` 及 `/` 静态页包含 `tab-studio` 节点。
3. **`.gitignore` 保护**：确认 `ontology/.backups/` 已加入 `.gitignore`，认证测试或本地演练不会把备份文件误提交到 Git。
4. **前端静默验证**：检查 `apps/web/index.html`、`app.js`、`styles.css` 无语法错误（例如 `node --check apps/web/app.js` 若本机有 node，或语法核验）且不引入任何外部 CDN/打包依赖。

---

## 6. 风险与熔断线（遇到以下情况必须立即停工上报架构师）

1. **熔断线 1（依赖冲突）**：发现必须引入新 Python 第三方包或前端构建工具才能实现某交互 → 立即停工上报，禁止私自改 `pyproject.toml` 或加 `package.json`。
2. **熔断线 2（现有基准/单测被破坏）**：改动导致 `tests/test_core_guardrails.py` 任意用例失败或现有 `ontology/*.yaml` 语义漂移 → 立即停工定位，禁止通过删改原有断言绕过。
3. **熔断线 3（安全护栏缺口）**：在动态构造 SQL 或 Cypher 过程中无法用白名单标识符 + 参数化查询覆盖某种复杂表达式（如多表 Join 衍生关系）→ 立即停工上报（本版增量同步严格只支持单表 `source_table` 映射，禁止拼接自由 SQL/Cypher）。
4. **熔断线 4（环境阻塞）**：若本地 Docker PG/Neo4j 未启动导致无法做在线冒烟，离线单测必须 100% 跑通并在 PR 说明中诚实标注“在线端到端冒烟待启动本地 Docker 后复核”，禁止伪造测试结果。

---

## 7. 三端同步与 PR 要求

1. **独立分支开发**：从 `main` 切出新分支（如 `feat/ontology-studio`），严禁直接提交到 `main`。
2. **项目内进化文档同步（本 PR 必须包含）**：
   - 将本 `SPEC` 全文同步归档至目标仓库：`docs/evolution/specs/SPEC-20261201-ontology-studio.md`；
   - 在目标仓库新建或追加 `docs/evolution/DECISIONS.md`，记录本次 ADR：
     - 日期：`2026-12-01`
     - 决策：批准 `DataAgent-Ontology` 新增「Ontology Studio」方案 B（零构建原生 SVG 画布 + PG 只读探查 + AI DRAFT 草案 + 人工 Certify 写 YAML 与热刷新 + 声明式无损增量入 Neo4j）
     - 否决/排除方案：排除引入 Next.js/React 重型前端栈；排除 `neo4j_sync.py` 全库 `DETACH DELETE` 方式；排除仅手动无 AI/无增量入图的方案 A 与暂缓方案 C
     - 关联 Spec：`docs/evolution/specs/SPEC-20261201-ontology-studio.md`
3. **提交 Draft PR**：推分支并在 GitHub 创建 **Draft PR**（目标 `main`），PR 描述中附上改动摘要、全部验收命令执行输出、以及（如有）前端界面截图或验收步骤。**绝不自动 Merge**，完成后回传架构师做《验收摘要》呈报老板。
