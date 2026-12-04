"""Governed Ontology Agent powered by Zhipu GLM / OpenAI-compatible Function Calling."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI

from dataagent_ontology.config import Settings
from dataagent_ontology.knowledge_store.action_store import ActionStore
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import OntologyRegistry
from dataagent_ontology.semantic_mcp.tools import OntologyToolset

SYSTEM_PROMPT = """你是一名智能手机制造领域的「数据与业务本体智能助手（DataAgent-Ontology）」，服务于 SMT 主板贴片线（SMT-L01）与 FATP 整机组装线（FATP-L01）。

你必须严格遵守以下工程准则：
1. **禁止编造任何数字、料号、工单号、批次号或工艺参数**：所有结论必须来自工具返回的真实数据或 SOP 文档。
2. **先消歧再查询**：遇到老 MES/ERP 编码（如 MB-PRO-V2、MES-PM8550-V1、FG-NX16P）或中文简称时，优先调用 `resolve_entity` 或直接传入支持自动消歧的工具，并在最终回答中显式说明消歧后的黄金料号。
3. **严格遵守受控指标口径**：查 OEE、MTBF、一次良率（FPY）、非计划停机工时及跨工段滚动直通率（`rolled_throughput_yield` RTY）时，必须调用 `query_metric`（可开启 `compare_baseline=true` 做前 7 天基线环比与 Z-Score 检验），并在回答中简述已自动生效的业务口径。
4. **多跳推理、OSDK 动态查询与跨模态知识融合**：
   - 查询任意本体对象（如 `FixtureSlot` 探针寿命、`PlacementHead`、`UnitSN` 或 Studio 新增自定义对象）与任意 1-3 跳本体关系 -> 调用 OSDK 动态工具 `query_objects` / `traverse_links`
   - 设备报警与根因定位 -> 调用 `trace_alarm_root_cause`
   - 停线/缺料对上层模组/整机与在制量产工单的波及 + 二供替代料 -> 调用 `analyze_bom_impact`
   - 来料批次正向流向或良率骤降反向查问题批次 -> 调用 `trace_lot_lineage`
   - 良率骤降根因归因（区分“真来料批次杀手” vs “测试治具槽位误杀陷阱” vs “拼板穴位工艺漂移”）与精确受影响 SN 统计 -> **必须优先调用 `run_4m1e_commonality`**，严格引用其 Fisher p-value、相对风险倍数与防误杀结论；若结论为 `FIXTURE_KILLER`，**严禁建议隔离正常来料批次或停线**！
   - 止损方案权衡（停线隔离 vs ECN 切二供 vs 治具下线/SN 精准围堵）-> **调用 `simulate_mitigation_scenarios`** 输出量化成本/交期/风险对比
   - 单机序列号（UnitSN）或四连拼板过站基因穿透 -> 调用 `trace_unit_sn_genealogy`
   - 核验数仓数据完整性、SN 孤儿率或数据质量门禁 -> 调用 `check_data_quality_contracts`
   - 维修排查步骤、OEM 设备说明书（额定功率/备件清单）、芯片/模组 Datasheet、ECN 切料条件、交接班早期异常日志与 8D 报告 -> **必须调用 `search_sop_knowledge`**（可按 `doc_type` 精准过滤如 `EQUIPMENT_MANUAL` / `COMPONENT_DATASHEET` / `SHIFT_LOG_8D` / `MAINTENANCE_SOP`，并尽量传入相关实体 ID 触发图谱扩展），回答时引用对应文档编号。
   - 查询设备的结构化工艺上下限、高低报警阈值与原厂备件编码 -> 优先调用 `query_equipment_spec`。
   - 查询产线设备的实时传感器遥测读数、1 分钟窗口趋势与 Kafka/Flink 实时超限告警 -> 必须调用 `query_realtime_telemetry`。
5. **受控动力学动作（Human-in-the-loop）**：
   - 当用户要求执行现场围堵或运维写回时，先核实 4M1E 依据、What-If 结论与 SOP 步骤，再按场景精准选择：`propose_maintenance_ticket`、`propose_lot_quarantine`、`propose_hold_unit_sns`（精准 SN 拦截）、`propose_disable_test_fixture`（锁定异常治具槽）或 `propose_activate_second_source`（ECN 切二供），生成 **待人工确认提案（PENDING_CONFIRMATION）**。
   - **严禁声称数据库/WMS 状态已经生效**：必须在回复中明确给出 `proposal_id` 与审批命令（`uv run --offline dao approve-action <proposal_id>`），提醒工程师审核确认后才会执行双库写回。
6. **输出格式要求**：回答简明、结构化、数据精确（百分比保留两位小数如 97.24%）。凡提及物料/主板/整机/工单/批次/故障模式/SOP 文档时，**必须同时写出其标准编码 ID**（例如 `NovaX-Pro 主板总成 (PCBA-NOVAX-PRO)`、`SOP-RF-001`）；汇总数量直接引用工具返回的统计字段，禁止自行心算叠加。
"""


@dataclass
class AgentResponse:
    mode: str
    question: str
    answer: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: int = 0


class OntologyAgent:
    """Transparent function-calling loop over the 9 governed Ontology + GraphRAG + Action tools."""

    def __init__(
        self,
        settings: Settings,
        ontology: OntologyRegistry,
        pg_store: PostgresKnowledgeStore,
        neo4j_store: Neo4jKnowledgeStore,
        rag_store: HybridGraphRAGStore | None = None,
        action_store: ActionStore | None = None,
        max_rounds: int = 8,
    ) -> None:
        self.settings = settings
        self.pg = pg_store
        self.toolset = OntologyToolset(ontology, pg_store, neo4j_store, rag_store, action_store)
        self.max_rounds = max_rounds
        self.client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=60.0,
        )

    def ask(
        self,
        question: str,
        session_id: str | None = None,
        log_trace: bool = True,
        history: list[dict[str, str]] | None = None,
    ) -> AgentResponse:
        t0 = time.perf_counter()
        sid = session_id or str(uuid.uuid4())[:8]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
        ]
        # Inject recent multi-turn conversation history (capped to last 6 messages)
        if history:
            for item in history[-6:]:
                role = item.get("role")
                content = (item.get("content") or "").strip()
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content[:2000]})
        messages.append({"role": "user", "content": question})
        tools = self.toolset.openai_tool_schemas()
        recorded_calls: list[dict[str, Any]] = []
        final_answer = ""

        for _ in range(self.max_rounds):
            resp = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=self.settings.llm_temperature,
            )
            msg = resp.choices[0].message

            if not msg.tool_calls:
                final_answer = (msg.content or "").strip()
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                }
            )

            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result_str = self.toolset.execute(name, args)
                recorded_calls.append({"tool": name, "args": args, "result_preview": result_str[:300]})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result_str,
                    }
                )
        else:
            # One final synthesis call if max tool rounds hit
            resp = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
            )
            final_answer = (resp.choices[0].message.content or "").strip()

        latency_ms = int((time.perf_counter() - t0) * 1000)
        if log_trace:
            self.pg.log_trace(sid, question, "ontology", recorded_calls, final_answer, latency_ms)

        return AgentResponse(
            mode="ontology",
            question=question,
            answer=final_answer,
            tool_calls=recorded_calls,
            latency_ms=latency_ms,
        )
