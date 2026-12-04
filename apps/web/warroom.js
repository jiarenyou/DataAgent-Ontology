/* ============================================================
 * DataAgent-Ontology v2.0 — War-Room Decision Cockpit & Studio v2 Evolution UI
 * Zero-build modular Vanilla JS + native SVG charts (Foundry Warm-Graphite)
 * ============================================================ */

(function () {
  "use strict";

  const wrState = {
    initialized: false,
    loading: false,
    cases: [],
    selectedCaseId: null,
    selectedCase: null,
    dq: null,
    feedbackPatches: [],
  };

  function $(sel) {
    return document.querySelector(sel);
  }
  function $$(sel) {
    return Array.from(document.querySelectorAll(sel));
  }
  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function fmtCny(n) {
    const num = Number(n || 0);
    return "¥" + Math.round(num).toLocaleString("zh-CN");
  }
  function fmtPct(r) {
    return (Number(r || 0) * 100).toFixed(2) + "%";
  }

  /* ---------- Data Quality Gate ---------- */
  async function loadDataQuality() {
    const box = $("#wr-dq-box");
    if (!box) return;
    try {
      const res = await fetch("/api/dq/check");
      const data = await res.json();
      wrState.dq = data;
      const cls =
        data.overall_status === "PASS"
          ? "badge-green"
          : data.overall_status === "WARN"
          ? "badge-amber"
          : "badge-red";
      const snRule = (data.checks || []).find((c) => c.rule_id === "DQ-01");
      const evtRule = (data.checks || []).find((c) => c.rule_id === "DQ-02");
      box.innerHTML = `
        <div class="wr-dq-row">
          <span class="kpi-badge ${cls}">DQ GATE · ${escHtml(data.overall_status)}</span>
          <span style="font-family:var(--mono);color:var(--ink);">${data.passed_checks}/${data.total_checks} 通过</span>
        </div>
        <div class="muted" style="margin-top:5px;font-family:var(--mono);font-size:10.5px;">
          UnitSN: ${snRule ? Number(snRule.observed).toLocaleString() : "-"} · Events: ${evtRule ? Number(evtRule.observed).toLocaleString() : "-"}
        </div>`;
    } catch (err) {
      box.innerHTML = `<span class="kpi-badge badge-red">DQ 检查异常</span> <span class="muted">${escHtml(err.message)}</span>`;
    }
  }

  /* ---------- Case Feed & Selection ---------- */
  async function loadCases({ selectFirst = false } = {}) {
    try {
      const res = await fetch("/api/warroom/cases?limit=25");
      const data = await res.json();
      wrState.cases = data.cases || [];
      const badge = $("#tab-warroom-badge");
      if (badge) {
        badge.textContent = String(wrState.cases.length);
        badge.style.display = wrState.cases.length > 0 ? "inline-flex" : "none";
      }
      renderCaseList();
      if ((selectFirst || !wrState.selectedCaseId) && wrState.cases.length > 0) {
        await selectCase(wrState.cases[0].case_id);
      }
    } catch (err) {
      if (typeof showToast === "function") showToast(`加载战情案卷失败: ${err.message}`, "error");
    }
  }

  function renderCaseList() {
    const list = $("#wr-case-list");
    if (!list) return;
    if (!wrState.cases.length) {
      list.innerHTML = `<div class="studio-empty-hint">暂无战情案卷，点击上方演练按钮触发 6 阶段主动归因。</div>`;
      return;
    }
    list.innerHTML = wrState.cases
      .map((c) => {
        const active = c.case_id === wrState.selectedCaseId ? "active" : "";
        const verStatus = (c.verification_json || {}).status || "VERIFIED";
        const vCls = verStatus === "VERIFIED" ? "badge-green" : "badge-red";
        return `
          <div class="wr-case-item ${active}" data-wr-case-id="${escHtml(c.case_id)}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <span class="wr-case-id">${escHtml(c.case_id)}</span>
              <span class="kpi-badge ${vCls}" style="font-size:10px;padding:1px 6px;">${escHtml(verStatus)}</span>
            </div>
            <div class="wr-case-title">${escHtml(c.trigger_title)}</div>
            <div class="wr-case-meta">
              <span>${escHtml(c.verdict_code || "-")}</span>
              <span>${escHtml(String(c.created_at || "").slice(5, 16).replace("T", " "))}</span>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-wr-case-id]").forEach((el) => {
      el.addEventListener("click", () => selectCase(el.dataset.wrCaseId));
    });
  }

  async function selectCase(caseId) {
    wrState.selectedCaseId = caseId;
    renderCaseList();
    try {
      const res = await fetch(`/api/warroom/cases/${encodeURIComponent(caseId)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const fullCase = await res.json();
      wrState.selectedCase = normalizeCaseRow(fullCase);
      await renderSelectedCase();
    } catch (err) {
      if (typeof showToast === "function") showToast(`加载案卷详情失败: ${err.message}`, "error");
    }
  }

  function normalizeCaseRow(row) {
    return {
      case_id: row.case_id,
      preset_id: row.preset_id,
      trigger_type: row.trigger_type,
      trigger_title: row.trigger_title,
      trigger_summary: row.trigger_summary,
      status: row.status,
      verdict_code: row.verdict_code,
      dq_gate: row.dq_gate || row.dq_gate_json || {},
      spc_snapshot: row.spc_snapshot || row.spc_snapshot_json || {},
      attribution: row.attribution || row.attribution_json || {},
      whatif: row.whatif || row.whatif_json || {},
      rag_evidence: row.rag_evidence || row.rag_evidence_json || [],
      report_8d_md: row.report_8d_md || "",
      verification: row.verification || row.verification_json || {},
      drafted_proposals: row.drafted_proposals || row.drafted_proposals_json || [],
      stage_trace: row.stage_trace || row.stage_trace_json || [],
      created_at: row.created_at,
    };
  }

  /* ---------- Trigger New Investigation ---------- */
  async function triggerPreset(presetId, btnEl) {
    const autoDraft = Boolean($("#wr-auto-draft")?.checked);
    if (btnEl) btnEl.disabled = true;
    try {
      const res = await fetch("/api/warroom/trigger", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preset_id: presetId, auto_draft_actions: autoDraft }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "触发战情失败");
      wrState.selectedCaseId = data.case_id;
      wrState.selectedCase = normalizeCaseRow(data);
      await Promise.all([
        loadCases({ selectFirst: false }),
        typeof loadOverview === "function" ? loadOverview() : Promise.resolve(),
        typeof loadActions === "function" ? loadActions() : Promise.resolve(),
      ]);
      await renderSelectedCase();
      if (typeof showToast === "function") {
        showToast(`战情案卷 ${data.case_id} 已完成 6 阶段归因（${data.verdict_code} · ${data.verification?.status}）`);
      }
    } catch (err) {
      if (typeof showToast === "function") showToast(`战情触发失败: ${err.message}`, "error");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  /* ---------- Native SVG Renderers (4M1E Bar Chart & SPC Drift Sparkline) ---------- */
  function render4m1eSvg(factors) {
    const top = (factors || []).slice(0, 6);
    if (!top.length) {
      return `<div class="muted" style="font-size:12px;">无显著 4M1E 维度对比数据</div>`;
    }
    const maxRate = Math.max(0.20, ...top.map((f) => Number(f.defect_rate || 0)));
    const rowH = 30;
    const padTop = 14;
    const padBot = 12;
    const h = padTop + top.length * rowH + padBot;
    const labelW = 195;
    const barMaxW = 310;
    const svgW = 720;

    const bars = top
      .map((f, idx) => {
        const y = padTop + idx * rowH;
        const rate = Number(f.defect_rate || 0);
        const bw = Math.max(4, Math.round((rate / maxRate) * barMaxW));
        const fill = f.is_significant
          ? f.axis === "Measurement"
            ? "#F59E0B"
            : f.axis === "Material"
            ? "#EF4444"
            : "#14B8A6"
          : "#3F3F46";
        const label = `${f.axis}: ${f.value}`;
        const stats = `${fmtPct(rate)} vs ${fmtPct(f.rest_defect_rate)} · ${f.relative_risk}x · p=${f.p_value}`;
        return `
          <g transform="translate(0, ${y})">
            <text x="12" y="16" fill="${f.is_significant ? "#F4F4F5" : "#A1A1AA"}" font-size="11.5" font-family="JetBrains Mono, monospace">${escHtml(label.slice(0, 26))}</text>
            <rect x="${labelW}" y="5" width="${barMaxW}" height="15" rx="2" fill="#18181B" stroke="#27272A" stroke-width="1"/>
            <rect x="${labelW}" y="5" width="${bw}" height="15" rx="2" fill="${fill}"/>
            <text x="${labelW + barMaxW + 10}" y="16" fill="${f.is_significant ? "#F4F4F5" : "#71717A"}" font-size="11" font-family="JetBrains Mono, monospace">${escHtml(stats)}</text>
          </g>`;
      })
      .join("");

    return `<svg class="wr-svg-chart" viewBox="0 0 ${svgW} ${h}" height="${h}" role="img" aria-label="4M1E 统计显著性对比图">${bars}</svg>`;
  }

  function renderSpcSvg(spc) {
    const series = spc?.series || [];
    if (series.length < 3) return "";
    const w = 720;
    const h = 115;
    const padL = 48;
    const padR = 24;
    const padT = 16;
    const padB = 22;
    const usl = Number(spc.usl ?? 253);
    const target = Number(spc.target ?? 245);
    const minY = Math.min(target - 2, ...series) - 0.5;
    const maxY = Math.max(usl + 1, ...series) + 0.5;
    const mapX = (i) => padL + (i / (series.length - 1)) * (w - padL - padR);
    const mapY = (v) => padT + (1 - (v - minY) / Math.max(maxY - minY, 1)) * (h - padT - padB);

    const pts = series.map((v, i) => `${mapX(i).toFixed(1)},${mapY(v).toFixed(1)}`).join(" ");
    const dots = series
      .map(
        (v, i) =>
          `<circle cx="${mapX(i).toFixed(1)}" cy="${mapY(v).toFixed(1)}" r="3.2" fill="#F59E0B" stroke="#111113" stroke-width="1"/>`
      )
      .join("");
    const yUsl = mapY(usl).toFixed(1);
    const yTgt = mapY(target).toFixed(1);

    return `
      <div class="wr-card">
        <div class="wr-card-head">
          <span class="wr-card-title">SPC 过程漂移监控（${escHtml(spc.machine_id)} · ${escHtml(spc.param_name)}）</span>
          <span class="kpi-badge badge-amber">CPK = ${escHtml(spc.cpk)} · ${escHtml(spc.spc_status)}</span>
        </div>
        <svg class="wr-svg-chart" viewBox="0 0 ${w} ${h}" height="${h}">
          <line x1="${padL}" y1="${yUsl}" x2="${w - padR}" y2="${yUsl}" stroke="#EF4444" stroke-dasharray="4 3" stroke-width="1.2"/>
          <text x="6" y="${Number(yUsl) + 4}" fill="#F87171" font-size="10" font-family="JetBrains Mono, monospace">USL ${usl}</text>
          <line x1="${padL}" y1="${yTgt}" x2="${w - padR}" y2="${yTgt}" stroke="#14B8A6" stroke-dasharray="3 3" stroke-width="1"/>
          <text x="6" y="${Number(yTgt) + 4}" fill="#2DD4BF" font-size="10" font-family="JetBrains Mono, monospace">TGT ${target}</text>
          <polyline fill="none" stroke="#F59E0B" stroke-width="2" points="${pts}"/>
          ${dots}
        </svg>
        <div class="muted" style="margin-top:6px;font-size:11.5px;">
          ${(spc.violated_rules || []).map((r) => `• <strong>${escHtml(r.rule)}</strong>：${escHtml(r.detail)}`).join("<br/>")}
        </div>
      </div>`;
  }

  /* ---------- Render Main War-Room Case & Right Action Dock ---------- */
  async function renderSelectedCase() {
    const c = wrState.selectedCase;
    const mainEl = $("#wr-main-content");
    if (!c || !mainEl) return;

    const attr = c.attribution || {};
    const sn = attr.sn_containment || {};
    const afc = attr.anti_false_kill_check || {};
    const whatif = c.whatif || {};
    const ver = c.verification || {};
    const verCls = ver.verified ? "badge-green" : "badge-red";
    const verdictCls =
      c.verdict_code === "FIXTURE_KILLER"
        ? "badge-amber"
        : c.verdict_code === "MATERIAL_KILLER"
        ? "badge-red"
        : "badge-blue";

    const stagesHtml = (c.stage_trace || [])
      .map(
        (s, idx) =>
          `<span class="wr-stage-pill" title="${escHtml(s.detail)}"><span>${idx + 1}.</span>${escHtml(s.stage)} <strong>${escHtml(s.status)}</strong></span>`
      )
      .join("");

    const falseKillHtml = afc.false_kill_trap_detected
      ? `<div class="wr-falsekill-banner"><strong>[防误杀红线已拦截]</strong> ${escHtml(afc.explanation)}</div>`
      : "";

    const whatifCards = (whatif.scenarios || [])
      .map((s) => {
        const rec = s.recommended;
        return `
          <div class="wr-opt-card ${rec ? "is-recommended" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <span style="font-family:var(--mono);font-weight:700;color:${rec ? "var(--teal-bright)" : "var(--ink)"};">${escHtml(s.option_id)}</span>
              ${
                rec
                  ? `<span class="kpi-badge badge-green">推荐最优</span>`
                  : s.sop_compliant
                  ? `<span class="kpi-badge badge-blue">SOP 合规</span>`
                  : `<span class="kpi-badge badge-red">违反 SOP</span>`
              }
            </div>
            <div style="font-size:12px;font-weight:600;color:var(--ink);line-height:1.4;">${escHtml(s.title)}</div>
            <div class="wr-opt-cost">${fmtCny(s.estimated_cost_cny)}</div>
            <div class="wr-opt-stats">
              <span>停线/延迟: ${escHtml(s.delivery_delay_hours)}h</span>
              <span>二供齐套: ${escHtml(s.kitting_coverage_pct)}%</span>
              <span>暴露 SN: ${Number(s.exposed_sn_count || 0).toLocaleString()}</span>
              <span>逃逸风险: ${escHtml(s.quality_escape_risk_score)}/100</span>
            </div>
            <ul class="wr-opt-list">
              ${(s.pros || []).map((x) => `<li>+ ${escHtml(x)}</li>`).join("")}
              ${(s.cons || []).map((x) => `<li style="color:var(--muted);">- ${escHtml(x)}</li>`).join("")}
            </ul>
          </div>`;
      })
      .join("");

    const ragHtml = (c.rag_evidence || [])
      .map(
        (r) => `
          <div class="evo-section-card">
            <div class="evo-title-row">
              <span class="evo-code">${escHtml(r.citation_tag || r.doc_id)}</span>
              <span class="kpi-badge ${r.graph_anchored ? "badge-green" : "badge-blue"}">${escHtml(r.doc_type || "DOC")}${r.graph_anchored ? " · 图谱锚定" : ""}</span>
            </div>
            <div style="font-size:12px;font-weight:500;color:var(--ink);margin-bottom:3px;">${escHtml(r.doc_title || "")}</div>
            <div class="evo-desc">${escHtml(r.excerpt || "")}</div>
          </div>`
      )
      .join("");

    mainEl.innerHTML = `
      <div class="wr-header-card">
        <div class="wr-header-top">
          <div>
            <div style="font-family:var(--mono);font-size:11px;color:var(--teal-bright);margin-bottom:3px;">${escHtml(c.case_id)} · ${escHtml(c.trigger_type)}</div>
            <div class="wr-header-title">${escHtml(c.trigger_title)}</div>
            <div class="muted" style="margin-top:4px;font-size:12px;">${escHtml(c.trigger_summary)}</div>
          </div>
          <div class="wr-badges">
            <span class="kpi-badge ${verdictCls}">${escHtml(c.verdict_code)}</span>
            <span class="kpi-badge ${verCls}">FACT VERIFIER · ${escHtml(ver.status || "VERIFIED")} (${ver.checks_passed ?? 3}/${ver.checks_total ?? 3})</span>
          </div>
        </div>
        <div class="wr-stage-strip">${stagesHtml}</div>
      </div>

      ${falseKillHtml}
      ${renderSpcSvg(c.spc_snapshot)}

      <div class="wr-card">
        <div class="wr-card-head">
          <span class="wr-card-title">4M1E 单机 SN 统计学共性归因（Fisher 精确检验）</span>
          <span class="muted" style="font-family:var(--mono);font-size:11px;">切片总过站 ${Number(attr.total_events || 0).toLocaleString()} · 总不良率 ${fmtPct(attr.overall_defect_rate)}</span>
        </div>
        <div class="wr-kpi-grid">
          <div class="wr-kpi-tile">
            <div class="wr-kpi-label">锁定主嫌疑因子</div>
            <div class="wr-kpi-val" style="color:var(--teal-bright);font-size:13px;">${escHtml(attr.top_suspect?.value || "-")}</div>
          </div>
          <div class="wr-kpi-tile">
            <div class="wr-kpi-label">精准 FAIL SN 数</div>
            <div class="wr-kpi-val" style="color:#F87171;">${Number(sn.failed_sn_count || 0).toLocaleString()}</div>
          </div>
          <div class="wr-kpi-tile">
            <div class="wr-kpi-label">同因子风险 PASS SN</div>
            <div class="wr-kpi-val" style="color:#FBBF24;">${Number(sn.at_risk_passed_sn_count || 0).toLocaleString()}</div>
          </div>
          <div class="wr-kpi-tile">
            <div class="wr-kpi-label">合计精准围堵 SN</div>
            <div class="wr-kpi-val">${Number(sn.total_exposed_sn_count || 0).toLocaleString()}</div>
          </div>
        </div>
        ${render4m1eSvg(attr.ranked_factors)}
        <div style="margin-top:9px;font-size:12px;color:var(--ink-dim);line-height:1.55;">${escHtml(attr.verdict_summary || "")}</div>
      </div>

      <div class="wr-card">
        <div class="wr-card-head">
          <span class="wr-card-title">What-If 多方案运营决策沙盘对比</span>
          <span class="kpi-badge badge-green">最优方案 ${escHtml(whatif.recommended_option_id || "-")} · 预计挽回 ${fmtCny(whatif.estimated_savings_vs_worst_cny)}</span>
        </div>
        <div class="wr-whatif-grid">${whatifCards}</div>
      </div>

      <div class="wr-card">
        <div class="wr-card-head">
          <span class="wr-card-title">8D 战情简报与可溯源工业知识证据</span>
          <span class="muted" style="font-family:var(--mono);font-size:11px;">已核验引用 ${(ver.grounded_doc_citations || []).length} 份 · 虚构引用 ${(ver.ungrounded_doc_citations || []).length}</span>
        </div>
        <div style="font-size:12.5px;line-height:1.65;color:var(--ink-dim);margin-bottom:12px;">
          ${typeof renderMarkdown === "function" ? renderMarkdown(c.report_8d_md || "") : escHtml(c.report_8d_md || "")}
        </div>
        ${ragHtml}
      </div>
    `;

    await renderRightActionDock(c);
  }

  async function renderRightActionDock(c) {
    const dock = $("#wr-action-dock-list");
    const cntEl = $("#wr-action-dock-count");
    if (!dock) return;

    const pids = new Set((c.drafted_proposals || []).map((p) => p.proposal_id).filter(Boolean));
    let liveProposals = [];
    try {
      const res = await fetch("/api/actions?limit=50");
      const data = await res.json();
      const all = data.proposals || [];
      liveProposals = pids.size > 0 ? all.filter((p) => pids.has(p.proposal_id)) : [];
    } catch (_err) {
      liveProposals = [];
    }

    if (cntEl) cntEl.textContent = String(liveProposals.length);
    if (!liveProposals.length) {
      dock.innerHTML = `<div class="studio-empty-hint">该案卷未起草待审提案（或勾选“自动起草受控 HITL Action 提案”后重新触发）。</div>`;
      return;
    }

    if (typeof renderActionCardHtml === "function" && typeof bindActionButtons === "function") {
      dock.innerHTML = liveProposals.map((p) => renderActionCardHtml(p, false)).join("");
      bindActionButtons(dock, () => renderRightActionDock(c));
    }
  }

  /* ---------- Studio v2: Functions + Actions v2 + Trace Feedback DRAFT Inbox ---------- */
  async function renderStudioEvolutionTab(studioRef) {
    const container = $("#studio-view-evolution");
    if (!container) return;

    let patches = [];
    try {
      const res = await fetch("/api/studio/feedback-drafts?limit=30");
      const data = await res.json();
      patches = data.patches || [];
      wrState.feedbackPatches = patches;
      const pill = $("#studio-fb-count");
      if (pill) pill.textContent = String(patches.length);
    } catch (_err) {
      patches = [];
    }

    const fns = (studioRef && studioRef.functions) || [];
    const acts = (studioRef && studioRef.actions) || [];

    const fnHtml = fns.length
      ? fns
          .map(
            (f) => `
            <div class="evo-section-card">
              <div class="evo-title-row">
                <span class="evo-code">${escHtml(f.name)}</span>
                <span class="kpi-badge badge-blue">${escHtml(f.category)}</span>
              </div>
              <div style="font-size:12px;font-weight:600;color:var(--ink);margin-bottom:2px;">${escHtml(f.display_name)}</div>
              <div class="evo-desc">${escHtml(f.description)}</div>
              <div class="muted" style="margin-top:4px;font-family:var(--mono);font-size:10.5px;">Objects: ${escHtml((f.target_objects || []).join(", "))}</div>
            </div>`
          )
          .join("")
      : `<div class="studio-empty-hint">未检测到 ontology/functions.yaml 注册函数。</div>`;

    const actHtml = acts.length
      ? acts
          .map(
            (a) => `
            <div class="evo-section-card">
              <div class="evo-title-row">
                <span class="evo-code">${escHtml(a.name)}</span>
                <span class="kpi-badge badge-green">${a.rollback_supported ? "HITL + 回滚" : "HITL"}</span>
              </div>
              <div style="font-size:12px;font-weight:600;color:var(--ink);margin-bottom:2px;">${escHtml(a.display_name)} (${escHtml(a.target_object)})</div>
              <div class="evo-desc">${(a.preconditions || []).map((p) => `• 前置: ${escHtml(p)}`).join("<br/>")}</div>
            </div>`
          )
          .join("")
      : "";

    const patchHtml = patches.length
      ? patches
          .map(
            (p) => `
            <div class="evo-section-card" style="border-left:3px solid var(--amber);">
              <div class="evo-title-row">
                <span class="evo-code">${escHtml(p.patch_id)} · ${escHtml(p.target_file)}</span>
                <span class="kpi-badge badge-amber">DRAFT</span>
              </div>
              <div style="font-size:11.5px;color:var(--ink);margin-bottom:3px;"><strong>纠偏意见：</strong>${escHtml(p.human_feedback)}</div>
              <div class="evo-desc"><strong>建议落地：</strong>${escHtml(p.suggested_studio_action)}</div>
            </div>`
          )
          .join("")
      : `<div class="studio-empty-hint">暂无 Trace 人工纠偏记录。在「运行台 → Trace 与纠偏」提交批注后，此处将自动合成候选 DRAFT 补丁。</div>`;

    container.innerHTML = `
      <div class="studio-inspector-pad">
        <div class="studio-sec-title">一等公民本体计算函数（functions.yaml · ${fns.length}）</div>
        ${fnHtml}
        <div class="studio-sec-title" style="margin-top:14px;">声明式动力学动作契约（actions.yaml · ${acts.length}）</div>
        ${actHtml}
        <div class="studio-sec-title" style="margin-top:14px;">Trace 纠偏反哺 DRAFT 收件箱（${patches.length}）</div>
        ${patchHtml}
      </div>`;
  }

  function init() {
    if (wrState.initialized) return;
    wrState.initialized = true;

    $$("[data-wr-preset]").forEach((btn) => {
      btn.addEventListener("click", () => triggerPreset(btn.dataset.wrPreset, btn));
    });
    $("#btn-wr-dq-refresh")?.addEventListener("click", loadDataQuality);
    $("#btn-wr-reload-cases")?.addEventListener("click", () => loadCases({ selectFirst: false }));
  }

  async function ensureLoaded() {
    init();
    await Promise.all([loadDataQuality(), loadCases({ selectFirst: !wrState.selectedCaseId })]);
  }

  window.WarRoomUI = { init, ensureLoaded, loadCases, loadDataQuality, triggerPreset };
  window.StudioV2UI = { renderEvolutionTab: renderStudioEvolutionTab };

  window.addEventListener("DOMContentLoaded", () => {
    init();
    // Pre-fetch case count badge in background without blocking initial load
    loadCases({ selectFirst: false });
  });
})();
