"""Stateful Statistical Process Control (SPC) Engine: CPK & Nelson Drift Rules (v2.0).

Detects subtle smartphone SMT/FATP process drift (e.g., Reflow Zone 4 climbing from
246C -> 252.2C before crossing the 253C hard redline) and emits structured triggers
to wake up the event-driven War-Room Investigation Workflow.
"""

from __future__ import annotations

import math
from typing import Any


def evaluate_spc_window(
    values: list[float],
    usl: float | None = None,
    lsl: float | None = None,
    target: float | None = None,
    cpk_warn_threshold: float = 1.33,
    cpk_critical_threshold: float = 1.0,
) -> dict[str, Any]:
    """Evaluate process capability (Cp / Cpk) and Nelson Rules 1-3 over a time-ordered window."""
    n = len(values)
    if n < 3:
        return {
            "sample_count": n,
            "spc_status": "INSUFFICIENT_DATA",
            "should_trigger_warroom": False,
            "violated_rules": [],
        }

    mean_val = sum(values) / n
    variance = sum((x - mean_val) ** 2 for x in values) / max(n - 1, 1)
    std_val = math.sqrt(variance)

    center = target
    if center is None:
        if usl is not None and lsl is not None:
            center = (usl + lsl) / 2.0
        else:
            center = mean_val

    cp: float | None = None
    cpk: float | None = None
    sigma_safe = max(std_val, 1e-6)
    if usl is not None and lsl is not None:
        cp = round((usl - lsl) / (6.0 * sigma_safe), 3)
        cpu = (usl - mean_val) / (3.0 * sigma_safe)
        cpl = (mean_val - lsl) / (3.0 * sigma_safe)
        cpk = round(min(cpu, cpl), 3)
    elif usl is not None:
        cpk = round((usl - mean_val) / (3.0 * sigma_safe), 3)
    elif lsl is not None:
        cpk = round((mean_val - lsl) / (3.0 * sigma_safe), 3)

    violated_rules: list[dict[str, Any]] = []

    # Nelson Rule 1: Any point breaches hard specification limit (USL / LSL)
    hard_breaches = [
        x for x in values if (usl is not None and x > usl) or (lsl is not None and x < lsl)
    ]
    if hard_breaches:
        violated_rules.append(
            {
                "rule": "NELSON_RULE_1_SPEC_BREACH",
                "severity": "CRITICAL",
                "detail": f"检测到 {len(hard_breaches)} 个点突破 OEM 硬规格红线（极值 {hard_breaches[-1]}）",
            }
        )

    # Nelson Rule 2: 7+ consecutive points strictly on one side of centerline/target
    max_above = 0
    max_below = 0
    cur_above = 0
    cur_below = 0
    for x in values:
        if x > center:
            cur_above += 1
            cur_below = 0
        elif x < center:
            cur_below += 1
            cur_above = 0
        else:
            cur_above = 0
            cur_below = 0
        max_above = max(max_above, cur_above)
        max_below = max(max_below, cur_below)

    if max_above >= 7 or max_below >= 7:
        side = "高于中心线" if max_above >= 7 else "低于中心线"
        run_len = max(max_above, max_below)
        violated_rules.append(
            {
                "rule": "NELSON_RULE_2_SIDE_SHIFT",
                "severity": "WARNING",
                "detail": f"连续 {run_len} 个采样点持续{side}（目标中心 {center:.2f}），存在系统性工艺偏移",
            }
        )

    # Nelson Rule 3: 6+ consecutive points monotonically increasing or decreasing
    inc_run = 1
    dec_run = 1
    max_inc = 1
    max_dec = 1
    for i in range(1, n):
        if values[i] > values[i - 1]:
            inc_run += 1
            dec_run = 1
        elif values[i] < values[i - 1]:
            dec_run += 1
            inc_run = 1
        else:
            inc_run = 1
            dec_run = 1
        max_inc = max(max_inc, inc_run)
        max_dec = max(max_dec, dec_run)

    if max_inc >= 6 or max_dec >= 6:
        direction = "单调持续攀升" if max_inc >= 6 else "单调持续下滑"
        run_len = max(max_inc, max_dec)
        violated_rules.append(
            {
                "rule": "NELSON_RULE_3_MONOTONIC_TREND",
                "severity": "WARNING",
                "detail": f"连续 {run_len} 个采样点{direction}（{values[0]} -> {values[-1]}），趋势失控",
            }
        )

    # Capability Index (CPK) degradation check
    if cpk is not None and cpk < cpk_critical_threshold:
        violated_rules.append(
            {
                "rule": "CPK_CRITICAL_BELOW_1_00",
                "severity": "CRITICAL",
                "detail": f"过程能力指数 CPK={cpk} < {cpk_critical_threshold}，工艺窗口已不足，极易产生批量隐性不良",
            }
        )
    elif cpk is not None and cpk < cpk_warn_threshold:
        violated_rules.append(
            {
                "rule": "CPK_WARNING_BELOW_1_33",
                "severity": "WARNING",
                "detail": f"过程能力指数 CPK={cpk} < {cpk_warn_threshold}，工艺裕量持续收窄",
            }
        )

    severities = {r["severity"] for r in violated_rules}
    if "CRITICAL" in severities:
        spc_status = "OUT_OF_CONTROL"
    elif "WARNING" in severities:
        spc_status = "DRIFT_WARNING"
    else:
        spc_status = "IN_CONTROL"

    return {
        "sample_count": n,
        "mean": round(mean_val, 3),
        "std": round(std_val, 4),
        "min_val": round(min(values), 3),
        "max_val": round(max(values), 3),
        "target": round(center, 3),
        "usl": usl,
        "lsl": lsl,
        "cp": cp,
        "cpk": cpk,
        "spc_status": spc_status,
        "should_trigger_warroom": spc_status in ("DRIFT_WARNING", "OUT_OF_CONTROL"),
        "violated_rules": violated_rules,
    }
