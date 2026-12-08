---
slug: 08-troubleshooting
order: 8
group: 改造与排障
title: 常见问题与排障手册
summary: 汇总初次启动与二次开发中最常见的 6 类问题（路由 404、端口占用、Docker 内存、离线运行、数据重置）及一行解决命令。
primary_action_label: 返回产品介绍页
primary_action_href: /intro
---

# 常见问题与排障手册

遇到报错不用慌，这里汇总了本地部署、日常演练和二次开发中最常见的 6 个问题与最快排查命令。

## 1. 访问 `/intro` 或 `/guide` 报 `{"detail":"Not Found"}`

**原因**：你之前启动的旧 `dao serve`（uvicorn）进程还在后台监听 `8000` 端口，内存中仍是更新代码前的旧路由表。

**解决办法**：查出监听 `8000` 端口的旧进程并重启即可：

```bash
# 查看 8000 端口占用 PID
lsof -nP -iTCP:8000 -sTCP:LISTEN

# 终止旧进程后重新启动（将 <PID> 替换为上面查到的进程号）
kill -TERM <PID>
uv run --offline dao serve --host 127.0.0.1 --port 8000
```

## 2. 数据质量门禁（DQ Gate）报警或想重置所有演练数据

**场景**：做完多次审批写回、测试新脚本或初次拉起容器后，想一键恢复干净的 10,400 台 UnitSN 初始因果数据与 Neo4j 拓扑。

**解决办法**：重新执行初始化造数与数据体检：

```bash
# 重新生成 10,400 UnitSN + 24,975 事件并同步 Neo4j（约 2 秒完成）
uv run --offline dao seed

# 重新验证 9 条数据质量契约（预期全部 9/9 PASS）
uv run --offline dao dq-check
```

## 3. PostgreSQL 或 Neo4j 连通失败（`/api/health` 返回 `degraded`）

**排查命令**：

```bash
# 检查 Docker 容器健康状态
docker compose ps

# 如未启动，单独拉起核心双库（轻量、低内存占用）
docker compose up -d postgres neo4j

# 检查服务健康接口
curl -s http://127.0.0.1:8000/api/health
```

正常应返回 `{"status":"ok","postgres":true,"neo4j":true,"ontology_version":"2.0.0"}`。

## 4. Docker 内存占用过高怎么办？

Redpanda + Flink 1.20 实时流容器大约占用 **2.4 GB** 内存。当你日常只需体验**战情指挥舱、智能问答、本体建模工坊、动作审批与回滚**时，完全不需要开着流引擎：
- 直接在工作台右上角点击 **实时流按钮 → 关闭**（约 2–5 秒释放内存）；
- 只有演练 IoT 传感器实时窗口聚合与炉温漂移流时再一键开启。

## 5. 为什么运行 `uv run pytest` 报错或命令卡在联网？

- 本项目默认在离线环境也能直接跑全部核心测试，如果本地虚拟环境未安装 `dev` 组里的 `pytest`，请直接使用 Python 标准库 `unittest` 运行全部 25 项离线单元测试：
  ```bash
  uv run --offline python -m unittest \
    tests/test_core_guardrails.py \
    tests/test_milestone1_causal_4m1e.py \
    tests/test_milestone2_osdk_whatif_actions.py \
    tests/test_milestone3_spc_rag_warroom.py -v
  ```
- 所有 `dao` CLI 命令加上 `--offline`（`uv run --offline dao ...`）可跳过 PyPI 联网检查，启动更快更稳。

## 6. 本体建模工坊改坏了 YAML 怎么恢复？

每次在本体建模工坊点击「认证发布」前，系统都会自动把旧版 `ontology/*.yaml` 备份到 `ontology/.backups/` 目录（带精确时间戳）。如果误改导致校验异常：
1. 查看 `ontology/.backups/` 下最近一份时间戳备份目录并拷回 `ontology/`；
2. 执行 `uv run --offline dao validate-ontology` 确认本体契约重新通过；
3. 在工坊顶部点击「刷新 Schema」即可恢复正常。

:::try{label="排查完成？回到工作台继续探索 →" href="/?ws=warroom"}
如果仍有未覆盖的报错，欢迎查看仓库 README 或结合 `/docs` OpenAPI 调试页面定位接口返回明细。
:::
