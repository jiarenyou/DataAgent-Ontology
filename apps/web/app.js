/* DataAgent-Ontology Phase 4 Interactive Workbench Logic (Zero External Dependencies) */

const TYPE_META = {
  ProductionLine:    { color: "#0F766E", label: "产线",     col: 0 },
  Machine:           { color: "#1D4ED8", label: "设备",     col: 1 },
  AlarmCode:         { color: "#D97706", label: "报警码",   col: 2 },
  FailureMode:       { color: "#DC2626", label: "故障模式", col: 3 },
  SOPDocument:       { color: "#7C3AED", label: "SOP文档",  col: 4 },
  MaintenanceTicket: { color: "#BE123C", label: "维修单",   col: 2 },
  Part:              { color: "#0369A1", label: "物料BOM",  col: 2 },
  MaterialLot:       { color: "#B45309", label: "来料批次", col: 3 },
  WorkOrder:         { color: "#059669", label: "工单",     col: 4 },
};

const state = {
  mode: "ontology",
  chatHistory: [],
  streamRunning: false,
  streamBusy: false,
  graph: { nodes: [], edges: [] },
  positions: {},
  hiddenLabels: new Set(),
  highlightedIds: new Set(),
  onlyHighlighted: false,
  selectedNodeId: null,
  view: { x: 0, y: 0, scale: 1 },
  draggingNode: null,
  panning: false,
  panStart: { x: 0, y: 0 },
};

let toastTimer = null;
function showToast(msg, kind = "ok") {
  const el = $("#toast");
  if (!el) return;
  el.textContent = msg;
  el.className = `toast show ${kind === "error" ? "toast-error" : "toast-ok"}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/* Lightweight safe Markdown renderer for Agent responses */
function renderMarkdown(md) {
  const lines = String(md || "").split("\n");
  let html = "";
  let inUl = false;
  let inOl = false;
  let inTable = false;

  const closeLists = () => {
    if (inUl) { html += "</ul>"; inUl = false; }
    if (inOl) { html += "</ol>"; inOl = false; }
  };
  const closeTable = () => {
    if (inTable) { html += "</tbody></table>"; inTable = false; }
  };
  const fmtInline = (t) =>
    esc(t)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) {
      closeLists();
      closeTable();
      continue;
    }
    if (line.startsWith("|") && line.endsWith("|")) {
      closeLists();
      const cells = line.slice(1, -1).split("|").map((c) => c.trim());
      if (cells.every((c) => /^[-:]+$/.test(c))) continue;
      if (!inTable) {
        inTable = true;
        html += "<table><thead><tr>" + cells.map((c) => `<th>${fmtInline(c)}</th>`).join("") + "</tr></thead><tbody>";
      } else {
        html += "<tr>" + cells.map((c) => `<td>${fmtInline(c)}</td>`).join("") + "</tr>";
      }
      continue;
    }
    closeTable();
    if (line.startsWith("### ")) { closeLists(); html += `<h4>${fmtInline(line.slice(4))}</h4>`; continue; }
    if (line.startsWith("## "))  { closeLists(); html += `<h3>${fmtInline(line.slice(3))}</h3>`; continue; }
    if (line.startsWith("# "))   { closeLists(); html += `<h2>${fmtInline(line.slice(2))}</h2>`; continue; }
    if (/^[-*]\s+/.test(line)) {
      if (inOl) { html += "</ol>"; inOl = false; }
      if (!inUl) { html += "<ul>"; inUl = true; }
      html += `<li>${fmtInline(line.replace(/^[-*]\s+/, ""))}</li>`;
      continue;
    }
    if (/^\d+\.\s+/.test(line)) {
      if (inUl) { html += "</ul>"; inUl = false; }
      if (!inOl) { html += "<ol>"; inOl = true; }
      html += `<li>${fmtInline(line.replace(/^\d+\.\s+/, ""))}</li>`;
      continue;
    }
    closeLists();
    html += `<p>${fmtInline(line)}</p>`;
  }
  closeLists();
  closeTable();
  return html;
}

/* ============================================================
 * Data Loaders (Overview, Graph, Actions, Evals, Traces)
 * ============================================================ */
async function loadOverview() {
  const res = await fetch("/api/overview");
  const data = await res.json();
  $("#meta-model").textContent = `${data.model} · ${data.embedding_model}`;
  $("#meta-ontology").textContent = `${data.counts.objects}对象 · ${data.counts.relations}关系 · ${data.counts.metrics}指标`;

  const fpy = data.kpis.smt_fpy_governed;
  const fpyNaive = data.kpis.smt_fpy_naive;
  $("#kpi-smt-fpy").textContent = fpy != null ? `${(fpy * 100).toFixed(2)}%` : "--";
  $("#kpi-smt-fpy-diff").textContent = fpyNaive != null ? `裸算 ${(fpyNaive * 100).toFixed(2)}%` : "受控口径";

  const oee = data.kpis.smt_oee_governed;
  $("#kpi-smt-oee").textContent = oee != null ? `${(oee * 100).toFixed(2)}%` : "--";

  const rf = data.kpis.rf01_unplanned_downtime_hours;
  $("#kpi-rf-down").textContent = rf != null ? `${rf} h` : "--";

  $("#kpi-actions").textContent = `${data.counts.pending_actions} 待审 / ${data.counts.executed_actions} 执行`;
  $("#tab-action-count").textContent = String(data.counts.pending_actions);
  const badge = $("#kpi-actions-badge");
  badge.className = `kpi-badge ${data.counts.pending_actions > 0 ? "badge-amber" : "badge-green"}`;
  badge.textContent = data.counts.pending_actions > 0 ? "待工程师审批" : "全部已闭环";
}

async function loadGraph() {
  const res = await fetch("/api/graph");
  state.graph = await res.json();
  computeLayeredLayout();
  renderFilterPills();
  renderGraphSvg();
  if (state.selectedNodeId) {
    const node = state.graph.nodes.find((n) => n.id === state.selectedNodeId);
    if (node) renderNodeInspector(node);
  }
}

async function loadActions() {
  const res = await fetch("/api/actions");
  const { proposals } = await res.json();
  const container = $("#actions-list");
  if (!proposals.length) {
    container.innerHTML = `<div class="card-box muted">暂无受控 Action 提案。请在左侧对话中尝试请求“起草维修派工单”或“隔离异常来料批次”。</div>`;
    return;
  }
  container.innerHTML = proposals.map((p) => renderActionCardHtml(p, false)).join("");
  bindActionButtons(container);
}

async function loadEvals() {
  const res = await fetch("/api/evals");
  const data = await res.json();
  if (!data.total_cases) {
    $("#eval-meta").textContent = "尚未生成评测结果，可运行 `uv run --offline dao eval --phase 2` 生成。";
    return;
  }
  $("#kpi-eval-score").textContent = `${(data.ontology_accuracy * 100).toFixed(1)}%`;
  const vragAcc = data.baseline_vector_rag_accuracy ?? 0;
  const sqlAcc = data.baseline_text2sql_accuracy ?? data.baseline_accuracy ?? 0;
  $("#kpi-eval-sub").textContent = `vs RAG ${(vragAcc * 100).toFixed(0)}% / SQL ${(sqlAcc * 100).toFixed(0)}%`;

  $("#eval-meta").textContent = `模型: ${data.model} | 向量: ${data.embedding_model || "-"} | 测试集: ${data.total_cases} 题 | 生成时间: ${data.generated_at}`;

  const bars = [
    { label: "DataAgent-Ontology + GraphRAG", acc: data.ontology_accuracy, color: "#059669" },
    ...(data.baseline_vector_rag_accuracy != null
      ? [{ label: "Pure Vector RAG (pgvector)", acc: data.baseline_vector_rag_accuracy, color: "#D97706" }]
      : []),
    { label: "Baseline Text2SQL (裸表)", acc: sqlAcc, color: "#DC2626" },
  ];
  $("#eval-bars").innerHTML = bars
    .map(
      (b) => `
      <div class="bar-row">
        <div class="bar-label">${esc(b.label)}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${(b.acc * 100).toFixed(1)}%;background:${b.color}"></div></div>
        <div class="bar-num">${(b.acc * 100).toFixed(1)}%</div>
      </div>`
    )
    .join("");

  const hasVrag = data.phase >= 2;
  const rowsHtml = data.cases
    .map((c) => {
      const sPass = (c.baseline_text2sql || c.baseline)?.passed;
      const vPass = c.baseline_vector_rag?.passed;
      const oPass = c.ontology?.passed;
      return `<tr>
        <td><code>${esc(c.id)}</code></td>
        <td>${esc(c.category)}</td>
        ${hasVrag ? `<td><span class="${vPass ? "pass-tag" : "fail-tag"}">${vPass ? "PASS" : "FAIL"}</span></td>` : ""}
        <td><span class="${sPass ? "pass-tag" : "fail-tag"}">${sPass ? "PASS" : "FAIL"}</span></td>
        <td><span class="${oPass ? "pass-tag" : "fail-tag"}">${oPass ? "PASS" : "FAIL"}</span></td>
      </tr>`;
    })
    .join("");

  $("#eval-table-wrap").innerHTML = `
    <table class="data-table">
      <thead><tr>
        <th>题号</th><th>考察维度</th>
        ${hasVrag ? "<th>Pure Vector RAG</th>" : ""}
        <th>Baseline Text2SQL</th><th>Ontology + GraphRAG</th>
      </tr></thead>
      <tbody>${rowsHtml}</tbody>
    </table>`;
}

function updateStreamingControlUI(containers) {
  const running = Boolean(containers?.running);
  state.streamRunning = running;
  const btn = $("#btn-stream-toggle");
  const label = $("#stream-toggle-label");
  if (btn && label) {
    btn.disabled = state.streamBusy;
    btn.classList.toggle("is-running", running);
    btn.classList.toggle("is-stopped", !running);
    if (!state.streamBusy) {
      label.textContent = running
        ? `实时流: 运行中 (${containers.running_count}/${containers.total_count}) · 关闭`
        : "实时流: 已关闭 · 开启";
    }
  }
  const banner = $("#stream-offline-banner");
  if (banner) banner.style.display = running ? "none" : "block";
  $$(".btn-stream-sim").forEach((b) => {
    b.disabled = !running || state.streamBusy;
  });
}

async function toggleStreamingStack(explicitAction = null) {
  if (state.streamBusy) return;
  const action = explicitAction || (state.streamRunning ? "stop" : "start");
  state.streamBusy = true;
  const btn = $("#btn-stream-toggle");
  const label = $("#stream-toggle-label");
  if (btn) btn.disabled = true;
  if (label) label.textContent = action === "start" ? "⟳ 正在启动 Kafka+Flink..." : "⟳ 正在关闭释放内存...";
  showToast(action === "start" ? "正在启动 Redpanda + Flink 实时流容器（约需 5-10 秒）..." : "正在关闭实时流容器以释放内存...");

  try {
    const res = await fetch("/api/stream/toggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Toggle failed");
    state.streamBusy = false;
    updateStreamingControlUI(data.containers);
    showToast(
      action === "start"
        ? "✓ 实时流引擎（Redpanda + Flink）已启动就绪，可点击演练实时故障流！"
        : "✓ 实时流引擎已关闭，已释放约 2.4GB 内存（核心 PG + Neo4j 正常在线）"
    );
    await loadStream();
  } catch (err) {
    state.streamBusy = false;
    showToast(`操作失败: ${err.message}`, "error");
    await loadStream();
  }
}

async function loadStream() {
  const res = await fetch("/api/stream/status");
  const data = await res.json();
  if (data.containers) updateStreamingControlUI(data.containers);
  const cState = data.containers?.running ? "运行中" : "已停止（省内存）";
  $("#stream-meta").textContent = `状态: ${cState} | Broker: ${data.kafka_bootstrap} | Topics: ${data.telemetry_topic} → ${data.alerts_topic}`;
  const alerts = data.alerts || [];
  const windows = data.windows || [];
  $("#tab-alert-count").textContent = String(alerts.length);

  const alertBox = $("#stream-alerts-list");
  if (!alerts.length) {
    alertBox.innerHTML = `<div class="card-box muted">暂无实时告警。点击上方“⚡ 注入回流焊超温”即可演示 Kafka 推送 → 红线检测 → Neo4j 节点实时变红！</div>`;
  } else {
    alertBox.innerHTML = alerts
      .slice(0, 6)
      .map(
        (a) => `
        <div class="card-box" style="border-left:4px solid var(--crimson);">
          <div class="action-head">
            <span><strong>${esc(a.machine_id)}</strong> · <code>${esc(a.alarm_code)}</code> · <strong>${esc(a.param_name)} = ${a.observed_value} ${esc(a.unit)}</strong> (红线 ${a.threshold_value})</span>
            <button class="btn-small btn-diag-alert" data-mid="${esc(a.machine_id)}" data-alarm="${esc(a.alarm_code)}" data-param="${esc(a.param_name)}">向 Agent 诊断并起草派工单</button>
          </div>
          <div class="muted">告警单号: ${esc(a.alert_id)} · 推荐备件: <code>${esc(a.spare_part_code || "-")}</code> · 依据手册: <code>${esc(a.source_doc_id || "-")}</code> · ${esc((a.event_time || "").slice(0, 19).replace("T", " "))}</div>
        </div>`
      )
      .join("");
    alertBox.querySelectorAll(".btn-diag-alert").forEach((btn) => {
      btn.addEventListener("click", () => {
        const q = `请查询 ${btn.dataset.mid} 的最新实时遥测与告警（${btn.dataset.alarm}），对照设备说明书红线与维修 SOP，给出原厂备件编码并起草一份 P0 维修派工单提案。`;
        sendQuestion(q);
      });
    });
  }

  const winWrap = $("#stream-windows-wrap");
  if (!windows.length) {
    winWrap.innerHTML = `<div class="muted">暂无 1 分钟窗口聚合数据。</div>`;
  } else {
    winWrap.innerHTML = `
      <table class="data-table">
        <thead><tr><th>设备</th><th>参数</th><th>样本数</th><th>均值</th><th>极值 (Min / Max)</th><th>越限次数</th></tr></thead>
        <tbody>
          ${windows
            .slice(0, 12)
            .map(
              (w) => `<tr>
                <td><code>${esc(w.machine_id)}</code></td>
                <td><code>${esc(w.param_name)}</code></td>
                <td>${w.sample_count}</td>
                <td>${w.avg_val} ${esc(w.unit)}</td>
                <td>${w.min_val} / ${w.max_val}</td>
                <td><span class="${w.breach_count > 0 ? "fail-tag" : "pass-tag"}">${w.breach_count}</span></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  }
}

async function loadTraces() {
  const res = await fetch("/api/traces?limit=15");
  const { traces } = await res.json();
  const box = $("#traces-list");
  if (!traces.length) {
    box.innerHTML = `<div class="card-box muted">暂无交互 Trace 记录。</div>`;
    return;
  }
  box.innerHTML = traces
    .map(
      (t) => `
      <div class="card-box">
        <div class="action-head">
          <span><code>#${t.trace_id}</code> · <strong>${esc(t.agent_mode)}</strong> · ${t.tool_call_count} 次工具调用 · ${t.latency_ms}ms</span>
          <span class="muted">${esc((t.created_at || "").slice(0, 19).replace("T", " "))}</span>
        </div>
        <div>${esc(t.question)}</div>
        <div class="feedback-row">
          <input type="text" id="fb-input-${t.trace_id}" value="${esc(t.human_feedback || "")}" placeholder="输入口径纠偏或本体改进批注..." />
          <button class="btn-small btn-save-fb" data-tid="${t.trace_id}">保存批注</button>
        </div>
      </div>`
    )
    .join("");

  box.querySelectorAll(".btn-save-fb").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const tid = btn.dataset.tid;
      const val = $(`#fb-input-${tid}`).value.trim();
      if (!val) return;
      btn.disabled = true;
      await fetch(`/api/traces/${tid}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ feedback: val }),
      });
      btn.textContent = "已保存 ✓";
      setTimeout(() => { btn.textContent = "保存批注"; btn.disabled = false; }, 1200);
    });
  });
}

/* ============================================================
 * Action Cards & Approve / Reject Handlers
 * ============================================================ */
function renderActionCardHtml(p, inline = false) {
  const statusMap = {
    PENDING_CONFIRMATION: { cls: "badge-amber", text: "待人工确认" },
    EXECUTED: { cls: "badge-green", text: "已双库写回" },
    REJECTED: { cls: "badge-red", text: "已驳回" },
  };
  const st = statusMap[p.status] || { cls: "badge-blue", text: p.status };
  const cardCls = p.status === "EXECUTED" ? "executed" : p.status === "REJECTED" ? "rejected" : "";
  const btns =
    p.status === "PENDING_CONFIRMATION"
      ? `<div class="action-btns">
           <button class="btn-approve" data-approve="${esc(p.proposal_id)}">✓ 批准并双库写回</button>
           <button class="btn-reject" data-reject="${esc(p.proposal_id)}">✕ 驳回提案</button>
         </div>`
      : `<div class="muted" style="margin-top:6px;">审批人：${esc(p.reviewed_by || "-")} · 备注：${esc(p.review_note || "-")}</div>`;

  return `
    <div class="${inline ? "inline-action-card" : "card-box"} ${cardCls}" data-proposal-card="${esc(p.proposal_id)}">
      <div class="action-head">
        <div>
          <span class="action-id">${esc(p.proposal_id)}</span>
          · <strong>${esc(p.action_name)}</strong>
          · <code>${esc(p.target_object)}:${esc(p.target_id)}</code>
        </div>
        <span class="kpi-badge ${st.cls}">${st.text}</span>
      </div>
      <pre class="json-pre">${esc(JSON.stringify(p.execution_result || p.payload_json, null, 2))}</pre>
      ${btns}
    </div>`;
}

function bindActionButtons(root) {
  root.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.approve;
      btn.disabled = true;
      btn.textContent = "写回中...";
      const res = await fetch(`/api/actions/${pid}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approver: "Workbench-Engineer", note: "Approved in UI" }),
      });
      if (res.ok) {
        const data = await res.json();
        await Promise.all([loadOverview(), loadGraph(), loadActions()]);
        showToast(`提案 ${pid} 已审批并完成 PG + Neo4j 双库写回`);
        const card = btn.closest("[data-proposal-card]");
        if (card && card.classList.contains("inline-action-card")) {
          card.classList.add("executed");
          card.querySelector(".action-btns").innerHTML = `<span class="kpi-badge badge-green">✓ 已执行 PG + Neo4j 原子写回 (${esc(data.execution_result.quarantine_id || data.execution_result.ticket_id || "OK")})</span>`;
        }
      } else {
        const err = await res.json();
        showToast(`审批失败: ${err.detail}`, "error");
        btn.disabled = false;
        btn.textContent = "✓ 批准并双库写回";
      }
    });
  });

  root.querySelectorAll("[data-reject]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pid = btn.dataset.reject;
      const card = btn.closest("[data-proposal-card]");
      if (!card || card.querySelector(".reject-inline")) return;
      card.insertAdjacentHTML(
        "beforeend",
        `<div class="reject-inline">
           <input type="text" placeholder="输入驳回原因..." value="暂不需要执行，继续观察" />
           <button class="btn-reject btn-confirm-reject">确认驳回</button>
         </div>`
      );
      const wrap = card.querySelector(".reject-inline");
      wrap.querySelector(".btn-confirm-reject").addEventListener("click", async () => {
        const reason = wrap.querySelector("input").value.trim();
        if (!reason) return;
        const res = await fetch(`/api/actions/${pid}/reject`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reviewer: "Workbench-Engineer", reason }),
        });
        if (res.ok) {
          showToast(`提案 ${pid} 已驳回`);
          await Promise.all([loadOverview(), loadActions()]);
        } else {
          const err = await res.json();
          showToast(`驳回失败: ${err.detail}`, "error");
        }
      });
    });
  });
}

/* ============================================================
 * Native Interactive SVG Ontology Graph Renderer
 * ============================================================ */
function computeLayeredLayout() {
  const svg = $("#ontology-svg");
  const W = Math.max(svg.clientWidth || 720, 680);
  const H = Math.max(svg.clientHeight || 520, 480);

  // Organize 9 node types cleanly into 2 semantic bands (Equipment/Fault/SOP top, BOM/Lot/WO bottom)
  const bands = {
    ProductionLine:    { x: 0.08, yMin: 0.14, yMax: 0.84 },
    Machine:           { x: 0.25, yMin: 0.10, yMax: 0.88 },
    AlarmCode:         { x: 0.44, yMin: 0.08, yMax: 0.44 },
    FailureMode:       { x: 0.65, yMin: 0.08, yMax: 0.42 },
    SOPDocument:       { x: 0.87, yMin: 0.06, yMax: 0.56 },
    MaintenanceTicket: { x: 0.44, yMin: 0.48, yMax: 0.54 },
    Part:              { x: 0.44, yMin: 0.56, yMax: 0.94 },
    MaterialLot:       { x: 0.65, yMin: 0.52, yMax: 0.94 },
    WorkOrder:         { x: 0.87, yMin: 0.60, yMax: 0.95 },
  };

  const groups = {};
  for (const n of state.graph.nodes) {
    (groups[n.label] ||= []).push(n);
  }
  for (const [label, list] of Object.entries(groups)) {
    list.sort((a, b) => a.id.localeCompare(b.id));
    const b = bands[label] || { x: 0.5, yMin: 0.1, yMax: 0.9 };
    const step = list.length > 1 ? (b.yMax - b.yMin) / (list.length - 1) : 0;
    list.forEach((n, idx) => {
      if (!state.positions[n.id]) {
        const yRatio = list.length === 1 ? (b.yMin + b.yMax) / 2 : b.yMin + step * idx;
        // Slight horizontal stagger for dense columns (SOPDocument / Part / WorkOrder)
        const stagger = list.length > 9 ? (idx % 2 === 0 ? -24 : 24) : 0;
        state.positions[n.id] = { x: b.x * W + stagger, y: yRatio * H };
      }
    });
  }
}

function renderFilterPills() {
  const counts = {};
  for (const n of state.graph.nodes) counts[n.label] = (counts[n.label] || 0) + 1;
  const bar = $("#graph-filters");
  bar.innerHTML = Object.entries(counts)
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([label, cnt]) => {
      const m = TYPE_META[label] || { color: "#475569", label };
      const inactive = state.hiddenLabels.has(label) ? "inactive" : "";
      return `<button class="filter-pill ${inactive}" data-label="${esc(label)}">
        <span class="dot" style="background:${m.color}"></span>${esc(m.label)} (${cnt})
      </button>`;
    })
    .join("");

  bar.querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const lb = btn.dataset.label;
      if (state.hiddenLabels.has(lb)) state.hiddenLabels.delete(lb);
      else state.hiddenLabels.add(lb);
      renderFilterPills();
      renderGraphSvg();
    });
  });
}

function renderGraphSvg() {
  const svg = $("#ontology-svg");
  const visibleNodes = state.graph.nodes.filter((n) => {
    if (state.hiddenLabels.has(n.label)) return false;
    if (state.onlyHighlighted && state.highlightedIds.size > 0 && !state.highlightedIds.has(n.id)) return false;
    return true;
  });
  const visSet = new Set(visibleNodes.map((n) => n.id));
  const visibleEdges = state.graph.edges.filter((e) => visSet.has(e.source) && visSet.has(e.target));

  const hasHL = state.highlightedIds.size > 0;
  const selId = state.selectedNodeId;
  const { x, y, scale } = state.view;

  let edgeMarkup = "";
  for (const e of visibleEdges) {
    const p1 = state.positions[e.source];
    const p2 = state.positions[e.target];
    if (!p1 || !p2) continue;
    const isSelAdj = selId && (e.source === selId || e.target === selId);
    const isHL = isSelAdj || (hasHL && state.highlightedIds.has(e.source) && state.highlightedIds.has(e.target));
    const stroke = isSelAdj ? "#059669" : isHL ? "#1D4ED8" : "#CBD5E1";
    const width = isHL ? 2.2 : 1.0;
    const opacity = (hasHL || selId) && !isHL ? 0.22 : 0.85;
    edgeMarkup += `<line x1="${p1.x}" y1="${p1.y}" x2="${p2.x}" y2="${p2.y}" stroke="${stroke}" stroke-width="${width}" stroke-opacity="${opacity}" />`;
    if (isHL) {
      const mx = (p1.x + p2.x) / 2;
      const my = (p1.y + p2.y) / 2;
      edgeMarkup += `<text x="${mx}" y="${my - 3}" text-anchor="middle" font-size="8.5" font-family="var(--mono)" fill="${stroke}" font-weight="600">${esc(e.type)}</text>`;
    }
  }

  let nodeMarkup = "";
  for (const n of visibleNodes) {
    const pos = state.positions[n.id];
    if (!pos) continue;
    const meta = TYPE_META[n.label] || { color: "#475569" };
    const isHL = state.highlightedIds.has(n.id);
    const isSel = state.selectedNodeId === n.id;
    const isAlert =
      n.properties?.iqc_status === "QUARANTINE" ||
      n.properties?.status === "ALARM" ||
      n.label === "MaintenanceTicket";

    const r = isHL || isSel ? 11 : 8;
    const opacity = hasHL && !isHL ? 0.32 : 1.0;
    const ring = isAlert
      ? `<circle cx="${pos.x}" cy="${pos.y}" r="${r + 5}" fill="none" stroke="#DC2626" stroke-width="2" stroke-dasharray="3 2" />`
      : isHL
      ? `<circle cx="${pos.x}" cy="${pos.y}" r="${r + 5}" fill="rgba(29,78,216,0.14)" stroke="#1D4ED8" stroke-width="2" />`
      : "";

    const shortId = n.id.length > 18 ? n.id.slice(0, 17) + "…" : n.id;
    nodeMarkup += `
      <g class="g-node" data-nid="${esc(n.id)}" opacity="${opacity}" style="cursor:pointer;">
        ${ring}
        <circle cx="${pos.x}" cy="${pos.y}" r="${r}" fill="${isAlert ? "#DC2626" : meta.color}" stroke="#FFFFFF" stroke-width="${isSel ? 3 : 1.8}" />
        <text x="${pos.x}" y="${pos.y + r + 11}" text-anchor="middle" font-size="9.5" font-family="var(--mono)" fill="#0F172A" font-weight="${isHL || isSel ? 700 : 500}">${esc(shortId)}</text>
      </g>`;
  }

  svg.innerHTML = `<g id="graph-viewport" transform="translate(${x},${y}) scale(${scale})">${edgeMarkup}${nodeMarkup}</g>`;

  svg.querySelectorAll(".g-node").forEach((el) => {
    el.addEventListener("mousedown", (ev) => {
      ev.stopPropagation();
      const nid = el.dataset.nid;
      state.draggingNode = nid;
      state.selectedNodeId = nid;
      const node = state.graph.nodes.find((n) => n.id === nid);
      if (node) renderNodeInspector(node);
      renderGraphSvg();
    });
  });
}

function renderNodeInspector(node) {
  const meta = TYPE_META[node.label] || { color: "#475569", label: node.label };
  const propsHtml = Object.entries(node.properties || {})
    .slice(0, 9)
    .map(
      ([k, v]) => `<div>
        <div class="prop-k">${esc(k)}</div>
        <div class="prop-v">${esc(Array.isArray(v) ? v.join(", ") : v)}</div>
      </div>`
    )
    .join("");

  $("#node-inspector").innerHTML = `
    <div class="inspector-top">
      <div>
        <span class="dot" style="background:${meta.color};margin-right:6px;"></span>
        <strong>${esc(node.id)}</strong> · <span class="muted">${esc(meta.label)} (${esc(node.label)})</span>
      </div>
      <button class="btn-small" id="btn-ask-node">向 Agent 追问此节点</button>
    </div>
    <div class="inspector-props">${propsHtml}</div>`;

  $("#btn-ask-node").addEventListener("click", () => {
    $("#chat-input").value = `请基于本体图谱分析节点 ${node.id}（${node.display}）的关联状态、波及工单或对应维修 SOP。`;
    $("#chat-input").focus();
  });
}

function setupGraphInteraction() {
  const stage = $("#graph-stage");
  stage.addEventListener("mousedown", (ev) => {
    if (state.draggingNode) return;
    state.panning = true;
    state.panStart = { x: ev.clientX - state.view.x, y: ev.clientY - state.view.y };
  });
  window.addEventListener("mousemove", (ev) => {
    if (state.draggingNode) {
      const rect = stage.getBoundingClientRect();
      state.positions[state.draggingNode] = {
        x: (ev.clientX - rect.left - state.view.x) / state.view.scale,
        y: (ev.clientY - rect.top - state.view.y) / state.view.scale,
      };
      renderGraphSvg();
    } else if (state.panning) {
      state.view.x = ev.clientX - state.panStart.x;
      state.view.y = ev.clientY - state.panStart.y;
      renderGraphSvg();
    }
  });
  window.addEventListener("mouseup", () => {
    state.draggingNode = null;
    state.panning = false;
  });
  stage.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.1 : 0.9;
    state.view.scale = Math.min(Math.max(state.view.scale * factor, 0.45), 2.5);
    renderGraphSvg();
  }, { passive: false });

  $("#btn-reset-view").addEventListener("click", () => {
    state.view = { x: 0, y: 0, scale: 1 };
    state.positions = {};
    state.onlyHighlighted = false;
    $("#btn-only-highlight").classList.remove("active");
    computeLayeredLayout();
    renderGraphSvg();
  });

  $("#btn-only-highlight").addEventListener("click", (ev) => {
    state.onlyHighlighted = !state.onlyHighlighted;
    ev.currentTarget.classList.toggle("active", state.onlyHighlighted);
    renderGraphSvg();
  });
}

/* ============================================================
 * Chat Submission & Live Subgraph Highlighting
 * ============================================================ */
async function sendQuestion(question) {
  const q = question.trim();
  if (!q) return;

  const box = $("#chat-messages");
  box.insertAdjacentHTML(
    "beforeend",
    `<div class="msg msg-user"><div class="msg-meta">工程师 · 模式: ${esc(state.mode)}</div><div>${esc(q)}</div></div>`
  );

  const loadingId = `loading-${Date.now()}`;
  box.insertAdjacentHTML(
    "beforeend",
    `<div id="${loadingId}" class="msg msg-assistant"><div class="msg-meta">推理中...</div><div class="muted">正在调用受控本体工具与知识库，请稍候...</div></div>`
  );
  box.scrollTop = box.scrollHeight;

  $("#chat-submit").disabled = true;
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: q,
        mode: state.mode,
        history: state.chatHistory.slice(-6),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "API Error");

    state.chatHistory.push({ role: "user", content: q });
    state.chatHistory.push({ role: "assistant", content: data.answer });

    const toolsHtml = data.tool_calls?.length
      ? `<details class="tool-trace-box">
           <summary class="tool-trace-summary">
             <span>工具调用轨迹 (${data.tool_calls.length} 步 · ${data.latency_ms}ms)</span>
             <span class="muted">点击展开</span>
           </summary>
           <div class="tool-list">
             ${data.tool_calls
               .map(
                 (tc, i) => `<div class="tool-item">${i + 1}. <span class="tool-name">${esc(tc.tool)}</span> ${esc(
                   JSON.stringify(tc.args || tc.sql || tc.docs || "")
                 )}</div>`
               )
               .join("")}
           </div>
         </details>`
      : "";

    const hlCount = data.highlighted_node_ids?.length || 0;
    const hlBtn = hlCount
      ? `<button class="hl-pill" data-hl-nodes='${esc(JSON.stringify(data.highlighted_node_ids))}'>✦ 点亮 ${hlCount} 个本体节点</button>`
      : "";

    const proposalsHtml = (data.drafted_proposals || []).map((p) => renderActionCardHtml(p, true)).join("");

    const msgEl = $(`#${loadingId}`);
    msgEl.innerHTML = `
      <div class="msg-meta">
        <span>DataAgent (${esc(data.mode)}) · ${data.latency_ms}ms</span>
        ${hlBtn}
      </div>
      ${toolsHtml}
      <div class="msg-body">${renderMarkdown(data.answer)}</div>
      ${proposalsHtml}`;

    bindActionButtons(msgEl);
    msgEl.querySelectorAll("[data-hl-nodes]").forEach((b) => {
      b.addEventListener("click", () => {
        applyHighlightedNodes(JSON.parse(b.dataset.hlNodes));
        switchTab("graph");
      });
    });

    // Automatically highlight touched ontology nodes right away
    if (hlCount > 0) {
      applyHighlightedNodes(data.highlighted_node_ids);
    }
    if ((data.drafted_proposals || []).length > 0) {
      await Promise.all([loadOverview(), loadActions()]);
    }
    loadTraces();
  } catch (err) {
    $(`#${loadingId}`).innerHTML = `<div class="msg-meta">请求出错</div><div style="color:var(--crimson)">${esc(err.message)}</div>`;
  } finally {
    $("#chat-submit").disabled = false;
    box.scrollTop = box.scrollHeight;
  }
}

function applyHighlightedNodes(ids) {
  state.highlightedIds = new Set(ids);
  const btn = $("#btn-only-highlight");
  btn.disabled = state.highlightedIds.size === 0;
  renderGraphSvg();
}

function switchTab(tabName) {
  $$(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
  if (tabName === "graph") renderGraphSvg();
}

/* ============================================================
 * Bootstrap
 * ============================================================ */
async function init() {
  $$(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mode = btn.dataset.mode;
      $$(".mode-btn").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  $$(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $$("[data-jump-tab]").forEach((card) => {
    card.addEventListener("click", () => switchTab(card.dataset.jumpTab));
  });

  $$(".preset-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("#chat-input").value = chip.dataset.q;
      sendQuestion(chip.dataset.q);
      $("#chat-input").value = "";
    });
  });

  $("#chat-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const val = $("#chat-input").value;
    $("#chat-input").value = "";
    sendQuestion(val);
  });

  $("#btn-refresh-all").addEventListener("click", () => {
    Promise.all([loadOverview(), loadGraph(), loadStream(), loadActions(), loadEvals(), loadTraces()]);
    showToast("已刷新 PostgreSQL & Neo4j & Kafka 实时状态");
  });
  $("#btn-stream-toggle").addEventListener("click", () => toggleStreamingStack());
  $("#btn-stream-start-inline")?.addEventListener("click", () => toggleStreamingStack("start"));

  // Bulletproof hover + click popover for the streaming `?` help icon
  const helpWrap = $("#stream-help-wrap");
  const helpBtn = $("#btn-stream-help");
  const helpPop = $("#stream-help-popover");
  if (helpWrap && helpBtn && helpPop) {
    let hideTimer = null;
    const openPop = () => {
      clearTimeout(hideTimer);
      helpPop.hidden = false;
      helpPop.classList.add("open");
      helpWrap.classList.add("open");
      helpBtn.setAttribute("aria-expanded", "true");
    };
    const scheduleClose = () => {
      clearTimeout(hideTimer);
      hideTimer = setTimeout(() => {
        helpPop.classList.remove("open");
        helpWrap.classList.remove("open");
        helpPop.hidden = true;
        helpBtn.setAttribute("aria-expanded", "false");
      }, 160);
    };
    helpWrap.addEventListener("mouseenter", openPop);
    helpWrap.addEventListener("mouseleave", scheduleClose);
    helpBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (helpPop.classList.contains("open")) scheduleClose();
      else openPop();
    });
    document.addEventListener("click", (ev) => {
      if (!helpWrap.contains(ev.target)) {
        helpPop.classList.remove("open");
        helpWrap.classList.remove("open");
        helpPop.hidden = true;
        helpBtn.setAttribute("aria-expanded", "false");
      }
    });
  }
  $$(".btn-stream-sim").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const fault = btn.dataset.fault;
      btn.disabled = true;
      try {
        const res = await fetch("/api/stream/simulate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fault_type: fault, ticks: 5 }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Simulation failed");
        const alertsCnt = data.process?.alerts_triggered || 0;
        showToast(
          `Kafka 推送 ${data.produce.published_count} 条遥测 → 触发 ${alertsCnt} 条告警 → Neo4j 节点已同步`,
          alertsCnt > 0 ? "error" : "ok"
        );
        await Promise.all([loadStream(), loadGraph(), loadOverview()]);
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });
  });
  $("#btn-new-chat").addEventListener("click", () => {
    state.chatHistory = [];
    state.highlightedIds = new Set();
    state.onlyHighlighted = false;
    $("#btn-only-highlight").disabled = true;
    $("#btn-only-highlight").classList.remove("active");
    $("#chat-messages").innerHTML = `<div class="msg msg-assistant"><div class="msg-meta">新会话已开启</div><div class="msg-body">已清空多轮上下文，可开始新的排查或问数。</div></div>`;
    renderGraphSvg();
    showToast("已开启新多轮会话");
  });
  $("#graph-search").addEventListener("input", (ev) => {
    const kw = ev.target.value.trim().toUpperCase();
    if (!kw) {
      state.selectedNodeId = null;
      renderGraphSvg();
      return;
    }
    const found = state.graph.nodes.find(
      (n) => n.id.toUpperCase().includes(kw) || (n.display || "").toUpperCase().includes(kw)
    );
    if (found) {
      state.selectedNodeId = found.id;
      renderNodeInspector(found);
      renderGraphSvg();
    }
  });
  $("#btn-reload-actions").addEventListener("click", loadActions);
  $("#btn-reload-traces").addEventListener("click", loadTraces);

  setupGraphInteraction();
  await Promise.all([loadOverview(), loadGraph(), loadStream(), loadActions(), loadEvals(), loadTraces()]);
}

window.addEventListener("DOMContentLoaded", init);
