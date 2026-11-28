"""Pure Vector RAG Baseline (pgvector SOP chunks ONLY — no structured DB, no Ontology Graph).

Demonstrates why Vector RAG alone fails on live metrics, Entity Resolution, and multi-hop BOM/Lot queries.
"""

from __future__ import annotations

import time
import uuid

from openai import OpenAI

from dataagent_ontology.agent_core.ontology_agent import AgentResponse
from dataagent_ontology.config import Settings
from dataagent_ontology.knowledge_store.hybrid_rag import HybridGraphRAGStore
from dataagent_ontology.knowledge_store.pg_store import PostgresKnowledgeStore

VECTOR_RAG_SYSTEM_PROMPT = """你是一个基于文档检索（Pure Vector RAG）的制造业问答助手。
你只能依据下面检索到的维修 SOP 与规程文档片段来回答用户问题。
如果检索片段中不包含某些实时生产数据（例如具体工单进度、实时良率数字、具体批次消耗记录），请如实说明无法从文档中确认，禁止编造数据。
"""


class BaselineVectorRAGAgent:
    """Classic naive Vector RAG over SOP chunks using the exact same GLM model."""

    def __init__(
        self,
        settings: Settings,
        pg_store: PostgresKnowledgeStore,
        rag_store: HybridGraphRAGStore,
        top_k: int = 5,
    ) -> None:
        self.settings = settings
        self.pg = pg_store
        self.rag = rag_store
        self.top_k = top_k
        self.client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=60.0,
        )

    def ask(self, question: str, session_id: str | None = None, log_trace: bool = True) -> AgentResponse:
        t0 = time.perf_counter()
        sid = session_id or str(uuid.uuid4())[:8]

        hits = self.rag.vector_search(question, top_k=self.top_k)
        context_blocks = [
            f"--- 文档 {h['doc_id']} ({h['section_title']}, similarity={h['vector_score']}) ---\n{h['content']}"
            for h in hits
        ]
        context = "\n\n".join(context_blocks)

        resp = self.client.chat.completions.create(
            model=self.settings.llm_model,
            messages=[
                {"role": "system", "content": VECTOR_RAG_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"参考文档片段：\n{context}\n\n用户问题：{question}",
                },
            ],
            temperature=self.settings.llm_temperature,
        )
        final_answer = (resp.choices[0].message.content or "").strip()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        tool_calls = [
            {
                "tool": "pgvector_search",
                "top_k": self.top_k,
                "docs": [h["doc_id"] for h in hits],
            }
        ]
        if log_trace:
            self.pg.log_trace(sid, question, "baseline_vector_rag", tool_calls, final_answer, latency_ms)

        return AgentResponse(
            mode="baseline_vector_rag",
            question=question,
            answer=final_answer,
            tool_calls=tool_calls,
            latency_ms=latency_ms,
        )
