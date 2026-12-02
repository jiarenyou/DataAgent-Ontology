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
