# Architecture & Evolution Decisions (ADR Log)

## 2026-12-01 — 新增「Ontology Studio（可视化本体建模与数仓映射工坊）」

- **状态**：已批准（老板于 `2026-12-01` 明确批准）
- **决策**：批准 `DataAgent-Ontology` 新增「Ontology Studio」**方案 B（标准推荐版）**：
  - 保持前端零构建依赖，在现有 `apps/web/` 工作台新增第 6 个页签（原生 HTML/CSS/SVG/JS 本体元模型画布与检查器）；
  - 后端零新增第三方依赖，基于只读白名单（仅限 `gold` / `silver` schema、`LIMIT <= 5`）探查 PostgreSQL 数仓元数据与样本；
  - 复用现有 OpenAI 兼容 SDK 生成强制标记 `status: "DRAFT"` 的候选本体草案，严格与生效 `ontology/*.yaml` 物理隔离；
  - 通过三重校验（Pydantic 交叉引用与标识符正则 + `sqlglot` AST 读写/函数安全检查 + PG 实表实列核验）并预览 Unified Diff 后，经人工显式 **Certify** 备份至 `ontology/.backups/`、原子写回 YAML 并热刷新 `AppRuntime`；
  - 新增声明式无损增量同步器 `declarative_neo4j_sync.py`，仅执行 `CREATE CONSTRAINT ... IF NOT EXISTS` 与参数化 `UNWIND ... MERGE`，保护既有 `SOPDocument`、`MaintenanceTicket` 及实时告警图谱状态。
- **否决/排除方案**：
  - 排除引入 Next.js / React / Vite / CDN 等重型前端构建栈，避免破坏单命令 `uv run` 启动体验；
  - 排除复用 `neo4j_sync.py` 全库清空重建方式，避免破坏运行态图谱与动作写回数据；
  - 排除仅手动编辑无 AI 辅助与无增量入图的方案 A，以及暂缓多租户/多方言/RBAC 的方案 C；
  - 排除无人工确认的“AI 自动写盘 / 自动入图”通道。
- **关联 Spec**：[SPEC-20261201-ontology-studio.md](specs/SPEC-20261201-ontology-studio.md)

---

## 2026-12-04 — v2.0 架构演进决策（混合 OSDK + 万级 SN 4M1E 因果底座 + 双模战情 Agent）

- **状态**：已批准（经 `/grill-me` 六分支架构评审确认，2026-12-04）
- **决策**：将 `DataAgent-Ontology` 从“静态教学型 Demo（v1.2）”升级为“架构师级端到端标杆（v2.0）”，分 4 个独立可验证里程碑渐进演进：
  1. **业务内核（黄金双闭环 + 轻量 SPC 触发）**：打透智能手机制造（SMT + FATP）「SPC 漂移/良率骤降触发 → SN 级 4M1E 动态共性归因 → 多方案 What-If 成本/交期推演 → 受控 Action 精准围堵」完整战情链路；埋设 3 类真实混淆场景（Case 1 真来料杀手、Case 2 FCT 3 号治具误杀陷阱、Case 3 回流焊 SPC 漂移 + 拼板第 2 穴杀手）。
  2. **本体与语义层（混合 OSDK + 契约驱动）**：新增 `FixtureSlot`、`PlacementHead`、`UnitSN` 本体对象与一等公民 `ontology/functions.yaml`；引入通用 Object Set 动态查询编译器（Studio 新增对象即刻可查）、衍生/环比语义指标与声明式 Kinetic Action 引擎，同时保留高频专有复合工具保延迟与精度。
  3. **数据底座与流引擎（真因果 + Data Contracts + Polyglot Persistence）**：
     - 彻底移除预埋答案边 `SUSPECTED_CAUSE_OF` 的硬编码作弊逻辑，改为由万级单机 SN 过站事件流（`gold.fact_unit_process_events`）通过确定性统计学共性分析（Fisher 精确检验 / 卡方检验 / 效应量）动态计算归因；
     - 遵循 Polyglot Persistence 原则：万级高频 SN 过站明细落 PostgreSQL Gold 承担 OLAP/统计计算，Neo4j 聚焦拓扑实体（含 `FixtureSlot`、`PlacementHead`）与受控动态归因/高风险实体写回，防止图库爆炸；
     - 引入 Data Quality 契约门禁（新鲜度、SN 孤儿率、空值/异常值校验），在归因与指标查询前阻断脏数据误导；
     - 实时流采用 Python 有状态 SPC 引擎（CPK + Nelson 漂移规则）并保持 `infra/flink/telemetry_monitor.sql` 同步作为生产映射。
  4. **AI 编排、检索与自进化（双模 Agent + 三路 GraphRAG + EDD v2.0）**：不引入黑盒重框架，采用确定性主动战情状态机 + 动态 OSDK Copilot + 独立 Verifier 事实核验器；升级三路 Hybrid GraphRAG（PG 词法 + pgvector + 本体动态消歧图扩展）；打通 Trace 纠偏反哺 Studio DRAFT 与 35 题 EDD v2.0 评测。
  5. **前端形态与工程约束**：延续零构建 Foundry 暖石墨深色工作台（Modular Vanilla JS + SVG/Canvas），新增第三工作空间「战情指挥舱（War Room）」，保持单命令 `uv run` 启动体验。
- **否决/排除方案**：
  - 排除继续在 Neo4j 中预埋 `SUSPECTED_CAUSE_OF` 静态答案边（无法体现真实工厂 4M1E 归因与防误杀能力）；
  - 排除将上万个原始 `UnitSN` 节点无过滤全量灌入 Neo4j（违背真实工业图谱边界，拖慢查询与前端渲染）；
  - 排除引入 `scipy` 等重型科学计算依赖或 LangGraph/Next.js 重型框架（用 Python 标准库 `math` 实现精确 Fisher/卡方统计学内核，保持离线 `uv run --offline` 零阻力）。

