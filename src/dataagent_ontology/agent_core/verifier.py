"""Independent Deterministic Fact Verifier & Anti-False-Kill Policy Guardrail (v2.0).

Cross-checks every generated report or Agent answer against actual tool/workflow
evidence payloads to catch:
1. Ungrounded / fabricated SOP, OEM Manual, Datasheet, or ECN document citations
2. Fabricated manufacturing entity IDs (MaterialLot, FixtureSlot, WorkOrder, FailureMode)
3. Anti-false-kill policy violations (recommending MaterialLot quarantine when 4M1E proved FIXTURE_KILLER)
"""

from __future__ import annotations

import json
import re
from typing import Any

_DOC_ID_RE = re.compile(
    r"\b(?:SOP-[A-Z0-9]+-\d+|MAN-[A-Z0-9-]+|DS-[A-Z0-9-]+|LOG-[A-Z0-9-]+|RPT-[A-Z0-9-]+|ECN-\d+-\d+)\b",
    re.IGNORECASE,
)

_ENTITY_ID_RE = re.compile(
    r"\b(?:LOT-[A-Z0-9-]+|FIX-[A-Z0-9-]+|WO-\d+-[A-Z0-9]+|FM-[A-Z0-9-]+|"
    r"SMT-L\d+-[A-Z0-9]+|FATP-L\d+-[A-Z0-9]+|ALM-[A-Z]+-\d+)\b",
    re.IGNORECASE,
)


def _extract_upper_matches(pattern: re.Pattern[str], text: str) -> set[str]:
    return {m.upper() for m in pattern.findall(text or "")}


def verify_grounded_response(
    answer_text: str,
    evidence_payload: Any,
    *,
    verdict_code: str | None = None,
    drafted_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically verify citations, entity IDs, and anti-false-kill compliance."""
    evidence_str = json.dumps(evidence_payload, ensure_ascii=False, default=str)

    cited_docs = _extract_upper_matches(_DOC_ID_RE, answer_text)
    evidence_docs = _extract_upper_matches(_DOC_ID_RE, evidence_str)
    ungrounded_docs = sorted(cited_docs - evidence_docs)
    grounded_docs = sorted(cited_docs & evidence_docs)

    cited_entities = _extract_upper_matches(_ENTITY_ID_RE, answer_text)
    evidence_entities = _extract_upper_matches(_ENTITY_ID_RE, evidence_str)
    ungrounded_entities = sorted(cited_entities - evidence_entities)
    grounded_entities = sorted(cited_entities & evidence_entities)

    policy_violations: list[str] = []
    upper_verdict = (verdict_code or "").strip().upper()
    if upper_verdict == "FIXTURE_KILLER":
        # Policy check 1: Must NOT draft quarantine_material_lot when root cause is FIXTURE_KILLER
        for act in drafted_actions or []:
            if act.get("action_name") == "quarantine_material_lot":
                policy_violations.append(
                    "ANTI_FALSE_KILL_VIOLATION: 4M1E 已判定为 FIXTURE_KILLER，禁止起草 quarantine_material_lot 隔离正常来料批次！"
                )
        # Policy check 2: Report must explicitly mention the culprit fixture or anti-false-kill
        if not any(ent.startswith("FIX-") for ent in grounded_entities):
            policy_violations.append(
                "MISSING_FIXTURE_EVIDENCE: FIXTURE_KILLER 结论中未引用经工具核实的 FIX-* 治具编号。"
            )

    checks_total = 3
    checks_passed = 0
    if not ungrounded_docs:
        checks_passed += 1
    if not ungrounded_entities:
        checks_passed += 1
    if not policy_violations:
        checks_passed += 1

    if policy_violations or len(ungrounded_docs) > 0:
        status = "REJECTED"
        verified = False
    elif ungrounded_entities:
        status = "WARNING"
        verified = False
    else:
        status = "VERIFIED"
        verified = True

    return {
        "verified": verified,
        "status": status,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "grounded_doc_citations": grounded_docs,
        "ungrounded_doc_citations": ungrounded_docs,
        "grounded_entities": grounded_entities,
        "ungrounded_entities": ungrounded_entities,
        "policy_violations": policy_violations,
    }
