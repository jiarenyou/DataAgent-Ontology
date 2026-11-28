# DataAgent-Ontology

面向**智能手机制造（SMT 贴片 + FATP 整机组装）**场景的可演进 **Data + Ontology 智能问数与根因分析项目**。

核心聚焦制造业四个真实痛点：
- **受控指标口径防幻觉**：通过声明式 YAML 本体固化 `OEE`、`MTBF`、`一次良率 (FPY)`、`非计划停机工时` 计算逻辑，严格隔离 `EVT/DVT` 试产、`REWORK` 返工与计划保养停机。
- **主数据编码消歧（Entity Resolution）**：自动对齐 ERP 料号、车间老 MES 编码与二供替代料。
- **3 级 BOM 多跳影响分析**：设备报警 → 故障模式 → 受影响组件 → 3 级 BOM → 波及在制量产工单与替代料评估。
- **批次 / Lot 双向追溯**：正向查问题来料批次流向与需冻结工单，反向查良率骤降背后的疑似异常来料批次。

## 文档与路线图

完整架构设计、本体建模细节与 `v0.1 → v1.0` 四期演进路线请查看：[docs/DESIGN.md](docs/DESIGN.md)。

## 快速开始（Phase 1 骨架）

1. 复制环境变量配置并填入 DeepSeek API Key：
   ```bash
   cp .env.example .env
   ```
2. 一键拉起 PostgreSQL (`pgvector`) 与 Neo4j Community：
   ```bash
   docker compose up -d
   ```
3. 使用 `uv` 安装 Python 依赖并校验本体配置：
   ```bash
   uv sync --link-mode=copy
   uv run --offline dao validate-ontology
   ```
4. 一键生成智能手机产线仿真数据，跑通 PG 奖牌分层与 Neo4j 本体入图：
   ```bash
   uv run --offline dao seed
   ```
5. 启动智能问数（支持 `--mode ontology` 或 `--mode baseline` 对比）：
   ```bash
   uv run --offline dao ask "如果车间老编码 MES-PM8550-V1 这颗芯片断供，会波及哪些量产工单？有没有二供替代料？"
   ```
6. 运行 Phase 1 的 10 题 EDD 自动化对比评测（报告生成至 `evals/results/phase1_report.md`）：
   ```bash
   uv run --offline dao eval
   ```
