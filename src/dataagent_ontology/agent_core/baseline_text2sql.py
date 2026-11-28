"""Baseline Text2SQL Agent on raw Bronze tables (no Ontology, no Semantic Layer, no Graph).

Used strictly as a fair, apples-to-apples benchmark baseline against OntologyAgent.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from openai import OpenAI

from dataagent_ontology.agent_core.ontology_agent import AgentResponse
from dataagent_ontology.config import Settings
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore

BRONZE_SCHEMA_SUMMARY = """可用 PostgreSQL 原始贴源表（bronze schema）：
1. bronze.raw_mes_lines(line_id, line_name, workshop, status)
2. bronze.raw_mes_machines(machine_id, machine_name, machine_type, line_id, station_seq, vendor, status)
3. bronze.raw_mes_machine_parts(machine_id, part_id, process_step)
4. bronze.raw_scada_alarm_codes(alarm_code, alarm_name, severity, machine_type, description)
5. bronze.raw_qms_failure_modes(failure_mode_id, failure_name, category, typical_root_cause, recommended_check)
6. bronze.raw_qms_alarm_failure_map(alarm_code, failure_mode_id, confidence, evidence_source)
7. bronze.raw_erp_parts(part_id, part_name, part_level, category, is_critical)
8. bronze.raw_erp_bom(parent_part_id, child_part_id, qty_per_parent, bom_level)
9. bronze.raw_erp_substitutes(alt_part_id, primary_part_id, ecn_no, qualification_status, priority)
10. bronze.raw_wms_material_lots(lot_id, part_id, supplier_id, supplier_name, received_date, iqc_status, qty_received)
11. bronze.raw_mes_work_orders(work_order_id, raw_product_code, order_type, planned_qty, completed_qty, status, line_id, due_date, customer_priority)
12. bronze.raw_mes_lot_consumption(lot_id, raw_part_code, machine_id, work_order_id, shift, start_time, end_time, usage_date, qty_loaded, qty_used)
13. bronze.raw_mes_production_logs(log_id, prod_date, line_id, machine_id, raw_product_code, work_order_id, order_type, is_rework, shift, input_qty, first_pass_qty)
14. bronze.raw_scada_equipment_events(event_id, prod_date, line_id, machine_id, machine_type, shift, downtime_category, alarm_code, scheduled_production_minutes, effective_good_minutes, planned_downtime_minutes, downtime_minutes, operating_hours, unplanned_fault_count)
"""

BASELINE_SYSTEM_PROMPT = f"""你是一个通用智能问数助手，通过直接编写 PostgreSQL SQL 查询原始业务表来回答制造业问题。
请调用 `run_sql_query` 执行只读 SELECT SQL 并基于查询结果回答问题。

{BRONZE_SCHEMA_SUMMARY}
"""

BASELINE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_sql_query",
            "description": "在 PostgreSQL 上执行一条只读 SELECT SQL 查询并返回最多 100 行结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "合法的 PostgreSQL 只读 SELECT 语句",
                    }
                },
                "required": ["sql"],
            },
        },
    }
]


class BaselineText2SQLAgent:
    """Naive Text2SQL baseline over raw Bronze tables using the exact same LLM."""

    def __init__(
        self,
        settings: Settings,
        pg_store: PostgresKnowledgeStore,
        max_rounds: int = 5,
    ) -> None:
        self.settings = settings
        self.pg = pg_store
        self.max_rounds = max_rounds
        self.client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=60.0,
        )

    def ask(self, question: str, session_id: str | None = None, log_trace: bool = True) -> AgentResponse:
        t0 = time.perf_counter()
        sid = session_id or str(uuid.uuid4())[:8]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": BASELINE_SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]
        recorded_calls: list[dict[str, Any]] = []
        final_answer = ""

        for _ in range(self.max_rounds):
            resp = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                tools=BASELINE_TOOLS,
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
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    sql = args.get("sql", "")
                    res = self.pg.execute_readonly_raw_sql(sql)
                except Exception as exc:  # noqa: BLE001
                    sql = tc.function.arguments
                    res = {"error": str(exc)}
                res_str = json.dumps(res, ensure_ascii=False, default=str)
                recorded_calls.append({"tool": "run_sql_query", "sql": sql, "result_preview": res_str[:250]})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": res_str,
                    }
                )
        else:
            resp = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=self.settings.llm_temperature,
            )
            final_answer = (resp.choices[0].message.content or "").strip()

        latency_ms = int((time.perf_counter() - t0) * 1000)
        if log_trace:
            self.pg.log_trace(sid, question, "baseline_text2sql", recorded_calls, final_answer, latency_ms)

        return AgentResponse(
            mode="baseline_text2sql",
            question=question,
            answer=final_answer,
            tool_calls=recorded_calls,
            latency_ms=latency_ms,
        )
