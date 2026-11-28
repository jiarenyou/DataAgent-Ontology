"""Governed Semantic & Graph Tools exposed to the Agent (upgraded to MCP Server in Phase 3)."""

from __future__ import annotations

import json
from typing import Any

from dataagent_ontology.knowledge_store.action_store import ActionStore
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.neo4j_store import Neo4jKnowledgeStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore
from dataagent_ontology.ontology_loader import OntologyRegistry


class OntologyToolset:
    """Nine deterministic, YAML-governed tools (7 Read/GraphRAG + 2 Two-Phase Action Proposals)."""

    def __init__(
        self,
        ontology: OntologyRegistry,
        pg_store: PostgresKnowledgeStore,
        neo4j_store: Neo4jKnowledgeStore,
        rag_store: HybridGraphRAGStore | None = None,
        action_store: ActionStore | None = None,
    ) -> None:
        self.ontology = ontology
        self.pg = pg_store
        self.neo4j = neo4j_store
        self.rag = rag_store
        self.actions = action_store

    def openai_tool_schemas(self) -> list[dict[str, Any]]:
        """Return OpenAI-compatible function-calling schemas for GLM / DeepSeek."""
        metric_names = list(self.ontology.metrics.keys())
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_ontology_schema",
                    "description": "查看当前智能手机制造本体中定义的对象、关系、受控指标口径及允许查询的维度，防止瞎猜字段或表名。",
                    "parameters": {"type": "object", "properties": {}, "required": []},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "resolve_entity",
                    "description": "主数据实体消歧工具。将老 MES/ERP 料号别名（如 MB-PRO-V2、MES-PM8550-V1、FG-NX16P）、设备简称、批次号或工单号解析为标准黄金本体 ID。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query_text": {
                                "type": "string",
                                "description": "待消歧的编码、简称或关键词，例如 'MB-PRO-V2' 或 'MES-PM8550-V1' 或 '回流焊'",
                            }
                        },
                        "required": ["query_text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "query_metric",
                    "description": "按 ontology/metrics.yaml 强制口径执行受控制造指标查询（自动剔除 EVT/DVT 试产、REWORK 返工与计划保养/换线停机）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "metric_name": {
                                "type": "string",
                                "enum": metric_names,
                                "description": "受控指标名称",
                            },
                            "group_by": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "分组维度列表（如 ['line_id']、['machine_id']、['prod_date', 'shift']），不传则返回汇总值",
                            },
                            "filters": {
                                "type": "object",
                                "description": "等值过滤条件字典，例如 {'line_id': 'SMT-L01'} 或 {'product_part_id': 'MB-PRO-V2'} 或 {'machine_id': 'SMT-L01-RF01'}",
                            },
                            "date_from": {
                                "type": "string",
                                "description": "起始日期 YYYY-MM-DD（可选）",
                            },
                            "date_to": {
                                "type": "string",
                                "description": "截止日期 YYYY-MM-DD（可选）",
                            },
                        },
                        "required": ["metric_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "trace_alarm_root_cause",
                    "description": "沿 Neo4j 本体图谱执行受限跳数查询：设备 -> 报警码 -> 故障模式 -> 典型根因、排查建议及疑似异常来料批次。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "machine_id": {
                                "type": "string",
                                "description": "标准设备 ID，如 SMT-L01-RF01（可选）",
                            },
                            "alarm_code": {
                                "type": "string",
                                "description": "标准报警码，如 ALM-TEMP-05（可选）",
                            },
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "analyze_bom_impact",
                    "description": "沿 Neo4j 执行 1-3 跳多层 BOM 反向传导分析：输入受损物料/老料号或故障设备 ID，返回波及的上层组件/整机、在制量产（MP）工单以及获批二供替代料与可用批次。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "part_id": {
                                "type": "string",
                                "description": "物料编号（支持黄金编码或老 MES/ERP 别名，工具会自动消歧）",
                            },
                            "machine_id": {
                                "type": "string",
                                "description": "故障设备 ID（如 SMT-L01-RF01），工具会查找该设备加工的组件并向上传导 BOM",
                            },
                            "only_active_mp": {
                                "type": "boolean",
                                "description": "是否仅返回进行中/计划中的正式量产（MP）工单，默认 true",
                            },
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "trace_lot_lineage",
                    "description": "来料批次（MaterialLot）双向追溯工具：传 lot_id 执行正向追溯（查供应商、上料设备、波及工单与整机、二供替代方案）；传 work_order_id 或 machine_id 执行反向追溯（查消耗批次、锁定异常批次并对比同料号不同批次的量产良率）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "lot_id": {
                                "type": "string",
                                "description": "来料批次号（正向追溯），如 LOT-PM8550-2611B",
                            },
                            "work_order_id": {
                                "type": "string",
                                "description": "异常工单号（反向追溯），如 WO-202611-105 或 WO-202611-108",
                            },
                            "machine_id": {
                                "type": "string",
                                "description": "设备 ID（反向追溯该设备上过哪些批次），如 SMT-L01-MNT01",
                            },
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_sop_knowledge",
                    "description": "混合 GraphRAG（Neo4j 本体 2 跳扩展 + pgvector 语义向量 RRF 融合）多类型工业知识检索工具。支持检索维修 SOP、OEM 设备说明书（额定参数/备件清单）、元器件 Datasheet 规格书、ECN 通知、交接班早期异常日志与 8D 质量报告，并可按 doc_type 精准过滤防串台。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "自然语言检索问题，例如 '回流焊热电偶备件型号及交接班早期异常记录'",
                            },
                            "entity_id": {
                                "type": "string",
                                "description": "可选的本体锚点 ID（如 SMT-L01-RF01、ALM-TEMP-05、FM-PMIC-DEFECT、MAT-IC-PM8550），用于触发 Neo4j 图谱扩展召回",
                            },
                            "doc_type": {
                                "type": "string",
                                "enum": [
                                    "MAINTENANCE_SOP",
                                    "EQUIPMENT_MANUAL",
                                    "COMPONENT_DATASHEET",
                                    "SHIFT_LOG_8D",
                                    "ECN_BULLETIN",
                                    "QUALITY_GUIDE",
                                    "PROCESS_SPEC",
                                ],
                                "description": "可选：按文档分类过滤（如只查设备说明书 EQUIPMENT_MANUAL、芯片规格书 COMPONENT_DATASHEET 或交接班/8D 报告 SHIFT_LOG_8D）",
                            },
                            "top_k": {
                                "type": "integer",
                                "description": "返回最相关的切片条数，默认 5",
                            },
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "query_equipment_spec",
                    "description": "确定性查询结构化 OEM 设备工艺红线与原厂备件清单（gold.dim_equipment_spec），包含正常运行区间、高低报警阈值（直接对接 Flink 实时告警规则）及认证备件编码。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "machine_id": {"type": "string", "description": "标准设备 ID，如 SMT-L01-RF01（可选）"},
                            "param_name": {"type": "string", "description": "参数名称，如 zone4_temp_c、nozzle_vacuum_kpa（可选）"},
                            "alarm_code": {"type": "string", "description": "关联报警码，如 ALM-TEMP-05（可选）"},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "query_realtime_telemetry",
                    "description": "查询来自 Redpanda (Kafka) + 流式窗口计算的最新产线设备实时传感器 1 分钟窗口统计（均值/极值/越限次数）与实时超限告警记录。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "machine_id": {"type": "string", "description": "标准设备 ID，如 SMT-L01-RF01（可选）"},
                            "param_name": {"type": "string", "description": "传感器参数名，如 zone4_temp_c、n2_oxygen_ppm、nozzle_vacuum_kpa（可选）"},
                            "limit": {"type": "integer", "description": "返回记录条数上限，默认 20"},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_maintenance_ticket",
                    "description": "受控动力学动作（两阶段写回）：起草一份标准设备维修派工单提案（状态为 PENDING_CONFIRMATION，需工程师确认后才真正写入业务表与 Neo4j）。调用前必须先用查询/SOP工具核实设备、报警码、故障模式和排查步骤。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "machine_id": {"type": "string", "description": "标准设备 ID，如 SMT-L01-RF01"},
                            "alarm_code": {"type": "string", "description": "标准报警码，如 ALM-TEMP-05"},
                            "suspected_failure_mode_id": {
                                "type": "string",
                                "description": "故障模式 ID，如 FM-BGA-COLD-SOLDER",
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["P0", "P1", "P2"],
                                "description": "维修优先级",
                            },
                            "suggested_steps": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "结合 SOP 整理的标准化现场检修与放行步骤列表",
                            },
                        },
                        "required": [
                            "machine_id",
                            "alarm_code",
                            "suspected_failure_mode_id",
                            "priority",
                            "suggested_steps",
                        ],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_lot_quarantine",
                    "description": "受控动力学动作（两阶段写回）：起草一份疑似异常来料批次隔离（QUARANTINE）提案（状态为 PENDING_CONFIRMATION，需质量工程师人工审批后才会更新 PG 与 Neo4j 批次状态）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "lot_id": {"type": "string", "description": "待隔离的来料批次号，如 LOT-PM8550-2611B"},
                            "reason": {"type": "string", "description": "隔离依据（含良率下跌证据、报警/故障模式及 SOP 判定依据）"},
                            "impacted_work_order_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "受波及需拦截的工单号列表（工具也会自动从图谱/金层补全校验）",
                            },
                        },
                        "required": ["lot_id", "reason"],
                    },
                },
            },
        ]

    def execute(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """Dispatch a tool call safely and return compact JSON string."""
        try:
            result = self._dispatch(tool_name, arguments or {})
        except Exception as exc:  # noqa: BLE001
            result = {"error": f"Tool '{tool_name}' failed: {exc}"}
        return json.dumps(result, ensure_ascii=False, default=str)

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "list_ontology_schema":
            return {
                "domain": self.ontology.domain,
                "version": self.ontology.version,
                "max_traversal_hops": self.ontology.max_traversal_hops,
                "objects": {
                    k: {"display_name": v.display_name, "primary_key": v.primary_key, "description": v.description}
                    for k, v in self.ontology.objects.items()
                },
                "relations": {
                    k: f"{v.from_object} -[{k}]-> {v.to_object}: {v.description}"
                    for k, v in self.ontology.relations.items()
                },
                "metrics": {
                    k: {
                        "display_name": v.display_name,
                        "unit": v.unit,
                        "mandatory_filters": v.mandatory_filters,
                        "allowed_dimensions": v.allowed_dimensions,
                        "pitfall_note": v.pitfall_note,
                    }
                    for k, v in self.ontology.metrics.items()
                },
                "actions": {
                    k: {
                        "display_name": v.display_name,
                        "target_object": v.target_object,
                        "requires_human_confirmation": v.requires_human_confirmation,
                        "description": v.description,
                    }
                    for k, v in self.ontology.actions.items()
                },
            }

        if tool_name == "resolve_entity":
            return self.pg.resolve_entity(args["query_text"])

        if tool_name == "query_metric":
            return self.pg.query_metric(
                metric_name=args["metric_name"],
                group_by=args.get("group_by"),
                filters=args.get("filters"),
                date_from=args.get("date_from"),
                date_to=args.get("date_to"),
            )

        if tool_name == "trace_alarm_root_cause":
            return self.neo4j.trace_alarm_root_cause(
                machine_id=args.get("machine_id"),
                alarm_code=args.get("alarm_code"),
            )

        if tool_name == "analyze_bom_impact":
            part_id = args.get("part_id")
            resolution_note = None
            if part_id:
                golden, src = self.pg.resolve_part_id(part_id)
                if golden != part_id.strip().upper():
                    resolution_note = f"Resolved legacy code '{part_id}' -> '{golden}' ({src})"
                part_id = golden
            res = self.neo4j.analyze_bom_impact(
                part_id=part_id,
                machine_id=args.get("machine_id"),
                only_active_mp=args.get("only_active_mp", True),
            )
            if resolution_note:
                res["entity_resolution_note"] = resolution_note
            return res

        if tool_name == "trace_lot_lineage":
            lot_id = args.get("lot_id")
            work_order_id = args.get("work_order_id")
            machine_id = args.get("machine_id")
            if lot_id:
                res = self.neo4j.trace_lot_forward(lot_id)
                if "lot_info" in res:
                    res["lot_yield_comparison"] = self.pg.get_lot_yield_comparison(
                        res["lot_info"]["part_id"]
                    )
                return res
            res = self.neo4j.trace_lot_backward(
                work_order_id=work_order_id,
                machine_id=machine_id,
            )
            # Enrich backward trace with governed MP yield comparison across lots of involved parts
            part_ids = sorted({row["part_id"] for row in res.get("consumed_lots", []) if row.get("part_id")})
            res["part_lot_yield_comparisons"] = {
                pid: self.pg.get_lot_yield_comparison(pid) for pid in part_ids
            }
            return res

        if tool_name == "search_sop_knowledge":
            if self.rag is None:
                return {"error": "HybridGraphRAGStore is not configured."}
            return self.rag.hybrid_search(
                query=args["query"],
                entity_id=args.get("entity_id"),
                doc_type=args.get("doc_type"),
                top_k=int(args.get("top_k", 5)),
            )

        if tool_name == "query_equipment_spec":
            return self.pg.query_equipment_spec(
                machine_id=args.get("machine_id"),
                param_name=args.get("param_name"),
                alarm_code=args.get("alarm_code"),
            )

        if tool_name == "query_realtime_telemetry":
            return self.pg.query_realtime_telemetry(
                machine_id=args.get("machine_id"),
                param_name=args.get("param_name"),
                limit=int(args.get("limit", 20)),
            )

        if tool_name == "propose_maintenance_ticket":
            if self.actions is None:
                return {"error": "ActionStore is not configured."}
            return self.actions.propose_maintenance_ticket(
                machine_id=args["machine_id"],
                alarm_code=args["alarm_code"],
                suspected_failure_mode_id=args["suspected_failure_mode_id"],
                priority=args["priority"],
                suggested_steps=args["suggested_steps"],
            )

        if tool_name == "propose_lot_quarantine":
            if self.actions is None:
                return {"error": "ActionStore is not configured."}
            return self.actions.propose_lot_quarantine(
                lot_id=args["lot_id"],
                reason=args["reason"],
                impacted_work_order_ids=args.get("impacted_work_order_ids"),
            )

        return {"error": f"Unknown tool: {tool_name}"}
