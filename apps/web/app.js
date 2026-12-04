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

const DYNAMIC_TYPE_PALETTE = [
  "#0E7490", // cyan-700
  "#4338CA", // indigo-700
  "#6D28D9", // violet-700
  "#A21CAF", // fuchsia-700
  "#BE185D", // pink-700
  "#047857", // emerald-700
  "#15803D", // green-700
  "#C2410C", // orange-700
  "#0284C7", // sky-600
  "#4F46E5", // indigo-600
  "#9333EA", // purple-600
  "#334155", // slate-700
];

function hashLabelKey(str) {
  let h = 2166136261;
  const s = String(str || "Unknown");
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function getTypeMeta(label) {
  const key = String(label || "Unknown");
  if (TYPE_META[key]) return TYPE_META[key];
  const h = hashLabelKey(key);
  const color = DYNAMIC_TYPE_PALETTE[h % DYNAMIC_TYPE_PALETTE.length];
  const col = h % 5;
  // Prefer certified/working display_name if Studio ontology is already loaded
  let displayLabel = key;
  if (typeof studio !== "undefined" && studio?.working?.objects?.length) {
    const matched =
      studio.working.objects.find((o) => o.neo4j_label === key || o.name === key) ||
      studio.certified.objects.find((o) => o.neo4j_label === key || o.name === key);
    if (matched?.display_name) displayLabel = matched.display_name;
  }
  const shortLabel = key.length > 6 ? key.replace(/[^A-Z0-9]/g, "").slice(0, 4) || key.slice(0, 4) : key;
  return { color, label: displayLabel, shortLabel, col, dynamic: true };
}

const STORAGE_KEYS = {
  runtimeChatPct: "dao.runtime.chatWidthPct",
  studioLeftPx: "dao.studio.leftWidthPx",
  studioRightPx: "dao.studio.rightWidthPx",
};

const LAYOUT_DEFAULTS = {
  runtimeChatPct: 40,
  runtimeChatMinPx: 300,
  runtimeRightMinPx: 380,
  studioLeftPx: 270,
  studioLeftMinPx: 200,
  studioRightPx: 380,
  studioRightMinPx: 280,
  studioCenterMinPx: 360,
  splitHandlePx: 8,
};

function readStoredNumber(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw == null || raw === "") return fallback;
    const num = Number(raw);
    return Number.isFinite(num) ? num : fallback;
  } catch {
    return fallback;
  }
}

function writeStoredNumber(key, val) {
  try {
    window.localStorage.setItem(key, String(val));
  } catch {
    // Ignore storage quota/privacy mode failures
  }
}

const state = {
  activeWorkspace: "runtime", // "runtime" | "studio"
  activeTab: "graph",
  mode: "ontology",
  chatHistory: [],
  chatCollapsed: false,
  chatWidthPct: readStoredNumber(STORAGE_KEYS.runtimeChatPct, LAYOUT_DEFAULTS.runtimeChatPct),
  streamRunning: false,
  streamBusy: false,
  graph: { nodes: [], edges: [] },
  positions: {},
  graphUserMoved: false,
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
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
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
  const modelEl = $("#meta-model");
  if (modelEl) {
    const modelText = `${data.model} · ${data.embedding_model}`;
    modelEl.textContent = modelText;
    modelEl.title = modelText;
  }
  const ontEl = $("#meta-ontology");
  if (ontEl) {
    const fnCount = data.counts.functions ?? 0;
    ontEl.textContent = `${data.counts.objects}对象 · ${data.counts.relations}关系 · ${data.counts.metrics}指标 · ${fnCount}函数`;
  }
  const actionCountEl = $("#tab-action-count");
  if (actionCountEl) {
    actionCountEl.textContent = String(data.counts.pending_actions);
  }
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
  const evalMetaEl = $("#eval-meta");
  if (!data.total_cases) {
    if (evalMetaEl) {
      evalMetaEl.textContent = "尚未生成评测结果，可运行 `uv run --offline dao eval --phase 2` 生成。";
    }
    return;
  }
  const sqlAcc = data.baseline_text2sql_accuracy ?? data.baseline_accuracy ?? 0;
  if (evalMetaEl) {
    evalMetaEl.textContent = `模型: ${data.model} | 向量: ${data.embedding_model || "-"} | 测试集: ${data.total_cases} 题 | 生成时间: ${data.generated_at}`;
  }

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
        if (state.chatCollapsed) setChatCollapsed(false);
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
    ROLLED_BACK: { cls: "badge-blue", text: "已补偿回滚" },
  };
  const st = statusMap[p.status] || { cls: "badge-blue", text: p.status };
  const cardCls = p.status === "EXECUTED" ? "executed" : p.status === "REJECTED" ? "rejected" : "";
  const btns =
    p.status === "PENDING_CONFIRMATION"
      ? `<div class="action-btns">
           <button class="btn-approve" data-approve="${esc(p.proposal_id)}">✓ 批准并双库写回</button>
           <button class="btn-reject" data-reject="${esc(p.proposal_id)}">✕ 驳回提案</button>
         </div>`
      : p.status === "EXECUTED"
      ? `<div class="action-btns" style="justify-content:space-between;align-items:center;">
           <span class="muted">审批人：${esc(p.reviewed_by || "-")} · ${esc(p.review_note || "-")}</span>
           <button class="btn-rollback" data-rollback="${esc(p.proposal_id)}">↩ 补偿回滚</button>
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

function bindActionButtons(root, onMutated = null) {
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
        if (typeof onMutated === "function") await onMutated();
        showToast(`提案 ${pid} 已审批并完成 PG + Neo4j 双库写回`);
        const card = btn.closest("[data-proposal-card]");
        if (card && card.classList.contains("inline-action-card")) {
          card.classList.add("executed");
          card.querySelector(".action-btns").innerHTML = `<span class="kpi-badge badge-green">✓ 已执行 PG + Neo4j 原子写回 (${esc(data.execution_result.quarantine_id || data.execution_result.ticket_id || data.execution_result.hold_id || data.execution_result.lock_id || data.execution_result.switch_id || "OK")})</span>`;
        }
      } else {
        const err = await res.json();
        showToast(`审批失败: ${err.detail}`, "error");
        btn.disabled = false;
        btn.textContent = "✓ 批准并双库写回";
      }
    });
  });

  root.querySelectorAll("[data-rollback]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.rollback;
      btn.disabled = true;
      btn.textContent = "回滚中...";
      const res = await fetch(`/api/actions/${pid}/rollback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reviewer: "Workbench-Engineer", reason: "Compensating rollback in UI" }),
      });
      if (res.ok) {
        await Promise.all([loadOverview(), loadGraph(), loadActions()]);
        if (typeof onMutated === "function") await onMutated();
        showToast(`提案 ${pid} 已执行双库补偿回滚并还原至执行前状态`);
      } else {
        const err = await res.json();
        showToast(`回滚失败: ${err.detail}`, "error");
        btn.disabled = false;
        btn.textContent = "↩ 补偿回滚";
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
          if (typeof onMutated === "function") await onMutated();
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
  if (!svg || svg.clientWidth === 0 || svg.clientHeight === 0) return;
  const W = Math.max(svg.clientWidth, 360);
  const H = Math.max(svg.clientHeight, 340);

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

  // Dynamically allocate clean column bands for newly certified ontology object types
  const dynamicColBuckets = {};
  const dynamicLabels = Object.keys(groups).filter((lb) => !bands[lb]).sort();
  for (const lb of dynamicLabels) {
    const col = getTypeMeta(lb).col;
    (dynamicColBuckets[col] ||= []).push(lb);
  }
  const dynamicBands = {};
  const colXSlots = [0.10, 0.29, 0.48, 0.67, 0.86];
  for (const [colStr, labels] of Object.entries(dynamicColBuckets)) {
    const colIdx = Number(colStr) % colXSlots.length;
    const span = 0.84 / labels.length;
    labels.forEach((lb, i) => {
      const yMin = 0.08 + i * span;
      const yMax = Math.max(yMin + 0.06, 0.08 + (i + 1) * span - 0.04);
      dynamicBands[lb] = { x: colXSlots[colIdx], yMin, yMax };
    });
  }

  for (const [label, list] of Object.entries(groups)) {
    list.sort((a, b) => a.id.localeCompare(b.id));
    const b = bands[label] || dynamicBands[label] || { x: 0.5, yMin: 0.1, yMax: 0.9 };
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
      const m = getTypeMeta(label);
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
    const stroke = isSelAdj ? "#10B981" : isHL ? "#14B8A6" : "#3F3F46";
    const width = isHL ? 2.0 : 1.0;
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
    const meta = getTypeMeta(n.label);
    const isHL = state.highlightedIds.has(n.id);
    const isSel = state.selectedNodeId === n.id;
    const isAlert =
      n.properties?.iqc_status === "QUARANTINE" ||
      n.properties?.status === "ALARM" ||
      n.label === "MaintenanceTicket";

    const r = isHL || isSel ? 11 : 8;
    const opacity = hasHL && !isHL ? 0.32 : 1.0;
    const ring = isAlert
      ? `<circle cx="${pos.x}" cy="${pos.y}" r="${r + 5}" fill="none" stroke="#EF4444" stroke-width="1.8" stroke-dasharray="3 2" />`
      : isHL
      ? `<circle cx="${pos.x}" cy="${pos.y}" r="${r + 5}" fill="rgba(20,184,166,0.16)" stroke="#14B8A6" stroke-width="1.8" />`
      : "";

    const shortId = n.id.length > 18 ? n.id.slice(0, 17) + "…" : n.id;
    nodeMarkup += `
      <g class="g-node" data-nid="${esc(n.id)}" opacity="${opacity}" style="cursor:pointer;">
        ${ring}
        <circle cx="${pos.x}" cy="${pos.y}" r="${r}" fill="${isAlert ? "#EF4444" : meta.color}" stroke="#111113" stroke-width="${isSel ? 2.5 : 1.6}" />
        <text x="${pos.x}" y="${pos.y + r + 12}" text-anchor="middle" font-size="9.5" font-family="var(--mono)" fill="${isHL || isSel ? "#F4F4F5" : "#A1A1AA"}" font-weight="${isHL || isSel ? 600 : 500}">${esc(shortId)}</text>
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
  const meta = getTypeMeta(node.label);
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
    if (state.chatCollapsed) setChatCollapsed(false);
    $("#chat-input").value = `请基于本体图谱分析节点 ${node.id}（${node.display}）的关联状态、波及工单或对应维修 SOP。`;
    $("#chat-input").focus();
  });
}

function refreshRuntimeGraphViewport({ forceRelayout = false } = {}) {
  if (state.activeWorkspace !== "runtime" || state.activeTab !== "graph") return;
  const svg = $("#ontology-svg");
  if (!svg || svg.clientWidth === 0 || svg.clientHeight === 0) return;
  if (!state.graph.nodes.length) return;
  if (forceRelayout || !state.graphUserMoved || Object.keys(state.positions).length === 0) {
    state.positions = {};
    state.view = { x: 0, y: 0, scale: 1 };
    computeLayeredLayout();
  }
  renderGraphSvg();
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
      state.graphUserMoved = true;
      const rect = stage.getBoundingClientRect();
      state.positions[state.draggingNode] = {
        x: (ev.clientX - rect.left - state.view.x) / state.view.scale,
        y: (ev.clientY - rect.top - state.view.y) / state.view.scale,
      };
      renderGraphSvg();
    } else if (state.panning) {
      state.graphUserMoved = true;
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
    state.graphUserMoved = true;
    const factor = ev.deltaY < 0 ? 1.1 : 0.9;
    state.view.scale = Math.min(Math.max(state.view.scale * factor, 0.45), 2.5);
    renderGraphSvg();
  }, { passive: false });

  $("#btn-reset-view").addEventListener("click", () => {
    state.graphUserMoved = false;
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

/* ============================================================
 * TAB 6: Ontology Studio (Visual Modeling & Warehouse Mapping)
 * ============================================================ */
const STUDIO_CARD_W = 186;
const STUDIO_CARD_H = 78;
const STUDIO_PROP_TYPES = ["string", "integer", "float", "boolean", "date", "datetime", "list[string]"];

const studio = {
  initialized: false,
  loadingSchema: false,
  loadingOntology: false,
  runningAiDraft: false,
  runningValidate: false,
  runningCertify: false,
  runningSync: false,

  schema: { schemas: ["gold", "silver"], tables: [] },
  schemaError: null,
  schemaSearch: "",
  collapsedSchemas: new Set(),
  expandedTables: new Set(),
  selectedTables: new Set(),
  highlightedTable: null,

  meta: { objects_meta: {}, relations_meta: {}, metrics_meta: {}, raw_yaml: {} },
  certified: { objects: [], relations: [], metrics: [] },
  working: { objects: [], relations: [], metrics: [] },
  adoptedDraftKeys: new Set(),

  aiDrafts: [],
  aiWarnings: [],
  aiError: null,
  aiUidSeq: 1,

  selected: null, // { kind: "object" | "relation" | "metric", name: string }
  rightView: "inspector", // "inspector" | "drafts" | "validate"
  metricsCollapsed: false,
  schemaCollapsed: false,
  rightCollapsed: false,
  leftWidthPx: readStoredNumber(STORAGE_KEYS.studioLeftPx, LAYOUT_DEFAULTS.studioLeftPx),
  rightWidthPx: readStoredNumber(STORAGE_KEYS.studioRightPx, LAYOUT_DEFAULTS.studioRightPx),
  canvasAutoFitted: false,

  checkDb: true,
  syncAfterCertify: false,
  validation: null,
  validationStale: false,
  lastCertifyResult: null,
  lastSyncResult: null,

  positions: {},
  view: { x: 20, y: 18, scale: 0.9 },
  draggingNode: null,
  dragStartClient: { x: 0, y: 0 },
  dragOriginPos: { x: 0, y: 0 },
  dragMoved: false,
  panning: false,
  panStart: { x: 0, y: 0 },
};

function deepClone(val) {
  return JSON.parse(JSON.stringify(val));
}

function cleanPropertyForApi(p) {
  const out = {
    name: String(p?.name || "").trim(),
    type: String(p?.type || "string").trim() || "string",
    description: String(p?.description || "").trim(),
  };
  if (Array.isArray(p?.enum)) {
    const cleaned = p.enum.map((x) => String(x).trim()).filter(Boolean);
    if (cleaned.length > 0) out.enum = cleaned;
  }
  return out;
}

function cleanObjectForApi(o) {
  return {
    name: String(o?.name || "").trim(),
    display_name: String(o?.display_name || "").trim(),
    primary_key: String(o?.primary_key || "").trim(),
    gold_table: String(o?.gold_table || "").trim(),
    neo4j_label: String(o?.neo4j_label || o?.name || "").trim(),
    description: String(o?.description || "").trim(),
    properties: (o?.properties || []).map(cleanPropertyForApi).filter((p) => p.name),
  };
}

function cleanRelationForApi(r) {
  let mapping = null;
  if (r?.mapping && (r.mapping.source_table || r.mapping.from_column || r.mapping.to_column)) {
    const propCols = {};
    if (r.mapping.property_columns && typeof r.mapping.property_columns === "object") {
      for (const [k, v] of Object.entries(r.mapping.property_columns)) {
        const ck = String(k || "").trim();
        const cv = String(v || "").trim();
        if (ck && cv) propCols[ck] = cv;
      }
    }
    mapping = {
      source_table: String(r.mapping.source_table || "").trim(),
      from_column: String(r.mapping.from_column || "").trim(),
      to_column: String(r.mapping.to_column || "").trim(),
      property_columns: propCols,
    };
  }
  return {
    name: String(r?.name || "").trim(),
    from_object: String(r?.from_object || "").trim(),
    to_object: String(r?.to_object || "").trim(),
    description: String(r?.description || "").trim(),
    properties: (r?.properties || []).map(cleanPropertyForApi).filter((p) => p.name),
    mapping,
  };
}

function cleanMetricForApi(m) {
  return {
    name: String(m?.name || "").trim(),
    display_name: String(m?.display_name || "").trim(),
    unit: String(m?.unit || "").trim(),
    description: String(m?.description || "").trim(),
    source_table: String(m?.source_table || "").trim(),
    sql_expression: String(m?.sql_expression || "").trim(),
    mandatory_filters: (m?.mandatory_filters || []).map((x) => String(x).trim()).filter(Boolean),
    allowed_dimensions: (m?.allowed_dimensions || []).map((x) => String(x).trim()).filter(Boolean),
    pitfall_note: String(m?.pitfall_note || "").trim(),
  };
}

function buildStudioCandidatePayload() {
  return {
    objects: studio.working.objects.map(cleanObjectForApi),
    relations: studio.working.relations.map(cleanRelationForApi),
    metrics: studio.working.metrics.map(cleanMetricForApi),
  };
}

function getStudioItemState(kind, name) {
  const key = `${kind}:${name}`;
  const listKey = kind === "object" ? "objects" : kind === "relation" ? "relations" : "metrics";
  const cleaner = kind === "object" ? cleanObjectForApi : kind === "relation" ? cleanRelationForApi : cleanMetricForApi;
  const cur = studio.working[listKey].find((x) => x.name === name);
  const base = studio.certified[listKey].find((x) => x.name === name);
  if (!cur) return null;
  if (studio.adoptedDraftKeys.has(key)) return "draft";
  if (!base) return "new";
  if (JSON.stringify(cleaner(cur)) !== JSON.stringify(cleaner(base))) return "modified";
  return null;
}

function hasStudioUnsavedChanges() {
  const cur = JSON.stringify(buildStudioCandidatePayload());
  const base = JSON.stringify({
    objects: studio.certified.objects.map(cleanObjectForApi),
    relations: studio.certified.relations.map(cleanRelationForApi),
    metrics: studio.certified.metrics.map(cleanMetricForApi),
  });
  return cur !== base;
}

function markStudioDirty() {
  if (studio.validation) {
    studio.validationStale = true;
  }
  renderStudioHeader();
  renderStudioCanvas();
  renderStudioMetrics();
  renderStudioSchema();
  if (studio.rightView === "validate") renderStudioValidate();
}

function mapPgTypeToOntologyType(pgType) {
  const t = String(pgType || "").toLowerCase();
  if (t.includes("int") || t.includes("serial")) return "integer";
  if (t.includes("numeric") || t.includes("decimal") || t.includes("float") || t.includes("double") || t.includes("real")) return "float";
  if (t.includes("bool")) return "boolean";
  if (t.includes("timestamp")) return "datetime";
  if (t === "date") return "date";
  if (t.includes("array") || t.endsWith("[]")) return "list[string]";
  return "string";
}

function toPascalCase(snake) {
  return String(snake || "")
    .replace(/^(dim_|fact_|ops_|raw_)/i, "")
    .split(/[^a-zA-Z0-9]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join("") || "NewObject";
}

/* ---------- Studio Data Loaders ---------- */
async function loadStudioOntology({ silent = false, preserveDraft = false } = {}) {
  studio.loadingOntology = true;
  try {
    const res = await fetch("/api/studio/ontology");
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.detail || `HTTP ${res.status}`);
    }
    const data = await res.json();
    studio.meta = {
      objects_meta: data.objects_meta || {},
      relations_meta: data.relations_meta || {},
      metrics_meta: data.metrics_meta || {},
      raw_yaml: data.raw_yaml || {},
    };
    studio.functions = data.functions || [];
    studio.actions = data.actions || [];
    const certifiedObjects = (data.objects || []).map(cleanObjectForApi);
    const certifiedRelations = (data.relations || []).map(cleanRelationForApi);
    const certifiedMetrics = (data.metrics || []).map(cleanMetricForApi);

    studio.certified = {
      objects: deepClone(certifiedObjects),
      relations: deepClone(certifiedRelations),
      metrics: deepClone(certifiedMetrics),
    };
    if (!preserveDraft) {
      studio.working = {
        objects: deepClone(certifiedObjects),
        relations: deepClone(certifiedRelations),
        metrics: deepClone(certifiedMetrics),
      };
      studio.adoptedDraftKeys.clear();
      studio.validation = null;
      studio.validationStale = false;
    }

    computeStudioLayout(false);
    renderStudioAll();
    if (state.graph.nodes.length > 0) {
      renderFilterPills();
      renderGraphSvg();
    }
  } catch (err) {
    if (!silent) showToast(`加载本体配置失败: ${err.message}`, "error");
  } finally {
    studio.loadingOntology = false;
  }
}

async function loadStudioSchema({ silent = false } = {}) {
  studio.loadingSchema = true;
  const btn = $("#btn-studio-refresh-schema");
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/studio/schema?schemas=gold,silver&sample_limit=5");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    studio.schema = {
      schemas: data.schemas || ["gold", "silver"],
      tables: Array.isArray(data.tables) ? data.tables : [],
    };
    studio.schemaError = null;
    populateStudioDatalists();
    renderStudioSchema();
    if (!silent) showToast(`已探查 ${studio.schema.tables.length} 张 PG 数仓表`);
  } catch (err) {
    studio.schemaError = err.message || "无法连接 PostgreSQL";
    renderStudioSchema();
    if (!silent) showToast(`PG 数仓探查离线: ${studio.schemaError}`, "error");
  } finally {
    studio.loadingSchema = false;
    if (btn) btn.disabled = false;
  }
}

function populateStudioDatalists(activeTableName = "") {
  const tblDl = $("#dl-studio-tables");
  if (tblDl) {
    tblDl.innerHTML = (studio.schema.tables || [])
      .map((t) => `<option value="${esc(t.full_name)}">${esc(t.comment || t.table)}</option>`)
      .join("");
  }
  updateStudioColumnDatalist(activeTableName);
}

function updateStudioColumnDatalist(tableName = "") {
  const colDl = $("#dl-studio-columns");
  if (!colDl) return;
  const matched = (studio.schema.tables || []).find((t) => t.full_name === tableName);
  let cols = [];
  if (matched && Array.isArray(matched.columns)) {
    cols = matched.columns.map((c) => ({ name: c.name, label: `${c.data_type || ""} ${c.comment || ""}`.trim() }));
  } else {
    const seen = new Set();
    for (const t of studio.schema.tables || []) {
      for (const c of t.columns || []) {
        if (!seen.has(c.name)) {
          seen.add(c.name);
          cols.push({ name: c.name, label: `${t.table}.${c.name}` });
        }
      }
    }
  }
  colDl.innerHTML = cols
    .map((c) => `<option value="${esc(c.name)}">${esc(c.label)}</option>`)
    .join("");
}

/* ---------- Studio Header & Status ---------- */
function renderStudioHeader() {
  const badge = $("#studio-status-badge");
  const countsEl = $("#studio-counts-mini");
  const tabPill = $("#tab-studio-badge");
  const draftCountEl = $("#studio-draft-count");
  const valDot = $("#studio-val-dot");

  const dirty = hasStudioUnsavedChanges();
  const draftCnt = studio.aiDrafts.length;

  if (badge) {
    if (draftCnt > 0 && dirty) {
      badge.className = "kpi-badge badge-amber";
      badge.textContent = `有未保存修改 · 含 ${draftCnt} 条 DRAFT 草案`;
    } else if (draftCnt > 0) {
      badge.className = "kpi-badge badge-amber";
      badge.textContent = `含 ${draftCnt} 条 DRAFT 草案`;
    } else if (dirty) {
      badge.className = "kpi-badge badge-amber";
      badge.textContent = "有未保存修改";
    } else {
      badge.className = "kpi-badge badge-green";
      badge.textContent = "已认证";
    }
  }
  if (countsEl) {
    countsEl.textContent = `${studio.working.objects.length}对象 · ${studio.working.relations.length}关系 · ${studio.working.metrics.length}指标`;
  }
  if (draftCountEl) draftCountEl.textContent = String(draftCnt);

  if (tabPill) {
    if (draftCnt > 0) {
      tabPill.style.display = "inline-block";
      tabPill.textContent = `${draftCnt} DRAFT`;
    } else if (dirty) {
      tabPill.style.display = "inline-block";
      tabPill.textContent = "未保存";
    } else {
      tabPill.style.display = "none";
    }
  }

  if (valDot) {
    valDot.className = "studio-val-dot";
    if (studio.validation) {
      if (studio.validationStale) valDot.classList.add("is-stale");
      else if (studio.validation.valid) valDot.classList.add("is-valid");
      else valDot.classList.add("is-invalid");
    }
  }

  const selCount = studio.selectedTables.size;
  const selPill = $("#studio-schema-sel-count");
  if (selPill) selPill.textContent = `${selCount} 已选`;
  const aiSelInfo = $("#studio-ai-selected-info");
  if (aiSelInfo) {
    aiSelInfo.textContent =
      selCount > 0
        ? `已选 ${selCount} 张表: ${Array.from(studio.selectedTables).slice(0, 3).join(", ")}${selCount > 3 ? " 等" : ""}`
        : "请在左侧数仓抽屉勾选至少 1 张表";
  }
}

function renderStudioAll() {
  renderStudioHeader();
  renderStudioSchema();
  renderStudioCanvas();
  renderStudioMetrics();
  renderStudioRightPanel();
}

/* ---------- Left Drawer: PG Schema Explorer ---------- */
function renderStudioSchema() {
  const errEl = $("#studio-schema-error");
  const listEl = $("#studio-schema-list");
  if (!listEl) return;

  if (errEl) {
    if (studio.schemaError) {
      errEl.hidden = false;
      errEl.innerHTML = `<strong>PG 数仓当前离线或探查受阻</strong>：${esc(studio.schemaError)}<br/>仍可继续离线编辑现有本体 YAML（校验时可取消勾选 <code>check_db</code>）。`;
    } else {
      errEl.hidden = true;
    }
  }

  const tables = studio.schema.tables || [];
  if (!tables.length) {
    listEl.innerHTML = studio.loadingSchema
      ? `<div class="studio-empty-hint">正在探查 PostgreSQL gold / silver 表结构...</div>`
      : `<div class="studio-empty-hint">暂无已加载的数仓表。<br/>点击顶部「↻ 刷新数仓 Schema」重试。</div>`;
    renderStudioHeader();
    return;
  }

  // Map gold_table -> ObjectDef list for binding badges
  const boundMap = {};
  for (const obj of studio.working.objects) {
    if (obj.gold_table) {
      (boundMap[obj.gold_table] ||= []).push(obj);
    }
  }

  const kw = studio.schemaSearch.trim().toLowerCase();
  const grouped = {};
  for (const t of tables) {
    if (
      kw &&
      !t.full_name.toLowerCase().includes(kw) &&
      !(t.comment || "").toLowerCase().includes(kw)
    ) {
      continue;
    }
    const sc = t.schema || "gold";
    (grouped[sc] ||= []).push(t);
  }

  const groupKeys = Object.keys(grouped).sort((a, b) => {
    if (a === "gold") return -1;
    if (b === "gold") return 1;
    return a.localeCompare(b);
  });

  if (!groupKeys.length) {
    listEl.innerHTML = `<div class="studio-empty-hint">没有匹配 “${esc(studio.schemaSearch)}” 的表。</div>`;
    renderStudioHeader();
    return;
  }

  listEl.innerHTML = groupKeys
    .map((sc) => {
      const grpTables = grouped[sc].sort((a, b) => a.table.localeCompare(b.table));
      const collapsed = studio.collapsedSchemas.has(sc);
      const itemsHtml = collapsed
        ? ""
        : grpTables
            .map((t) => {
              const checked = studio.selectedTables.has(t.full_name) ? "checked" : "";
              const expanded = studio.expandedTables.has(t.full_name);
              const boundObjs = boundMap[t.full_name] || [];
              const isHighlighted = studio.highlightedTable === t.full_name;
              const fkMap = {};
              for (const fk of t.foreign_keys || []) {
                if (fk.column) fkMap[fk.column] = `${fk.ref_table || ""}.${fk.ref_column || ""}`;
              }
              const pkSet = new Set(t.primary_keys || []);

              const boundBadgesHtml = boundObjs
                .map(
                  (o) =>
                    `<button type="button" class="studio-bound-badge" data-jump-obj="${esc(o.name)}" title="点击在画布中选中并高亮对象 ${esc(o.name)}">● 已绑定: ${esc(o.name)}</button>`
                )
                .join(" ");

              let detailHtml = "";
              if (expanded) {
                const colsHtml = (t.columns || [])
                  .map((c) => {
                    const isPk = Boolean(c.is_pk || pkSet.has(c.name));
                    const isFk = Boolean(c.is_fk || fkMap[c.name]);
                    const fkTitle = fkMap[c.name] ? ` title="外键 → ${esc(fkMap[c.name])}"` : "";
                    return `<div class="studio-col-item">
                      <div class="studio-col-top">
                        <span class="studio-col-name">${esc(c.name)}</span>
                        ${isPk ? `<span class="studio-tag-pk">PK</span>` : ""}
                        ${isFk ? `<span class="studio-tag-fk"${fkTitle}>FK</span>` : ""}
                        <span class="studio-col-type">${esc(c.data_type || "")}${c.nullable === false ? " · NN" : ""}</span>
                      </div>
                      ${c.comment ? `<div class="studio-col-comment">${esc(c.comment)}</div>` : ""}
                    </div>`;
                  })
                  .join("");

                const samples = Array.isArray(t.sample_rows) ? t.sample_rows.slice(0, 5) : [];
                let sampleHtml = `<div class="muted" style="font-size:10.5px;margin-top:4px;">暂无样本数据</div>`;
                if (samples.length > 0) {
                  const sCols = Object.keys(samples[0]);
                  sampleHtml = `
                    <details class="studio-sample-details">
                      <summary>样本数据预览 (前 ${samples.length} 行)</summary>
                      <div class="studio-sample-wrap">
                        <table class="data-table studio-sample-table">
                          <thead><tr>${sCols.map((k) => `<th>${esc(k)}</th>`).join("")}</tr></thead>
                          <tbody>
                            ${samples
                              .map(
                                (row) =>
                                  `<tr>${sCols
                                    .map((k) => {
                                      const v = row[k];
                                      const txt = v == null ? "NULL" : typeof v === "object" ? JSON.stringify(v) : String(v);
                                      return `<td title="${esc(txt)}">${esc(txt)}</td>`;
                                    })
                                    .join("")}</tr>`
                              )
                              .join("")}
                          </tbody>
                        </table>
                      </div>
                    </details>`;
                }

                detailHtml = `
                  <div class="studio-table-detail">
                    <div class="studio-col-list">${colsHtml || `<div class="muted">无字段信息</div>`}</div>
                    ${sampleHtml}
                    <button type="button" class="btn-small studio-quick-create-btn" data-create-from-table="${esc(t.full_name)}">＋ 以此表创建对象草稿</button>
                  </div>`;
              }

              return `
                <div class="studio-table-item ${isHighlighted ? "is-highlighted" : ""}" data-table-item="${esc(t.full_name)}">
                  <div class="studio-table-row" data-toggle-table="${esc(t.full_name)}">
                    <input type="checkbox" class="studio-tbl-check" data-check-table="${esc(t.full_name)}" ${checked} />
                    <div class="studio-table-info">
                      <div class="studio-table-name" title="${esc(t.full_name)}">
                        <span>${expanded ? "▾" : "▸"}</span>
                        <span>${esc(t.table)}</span>
                      </div>
                      ${t.comment ? `<div class="studio-table-comment" title="${esc(t.comment)}">${esc(t.comment)}</div>` : ""}
                      ${boundBadgesHtml ? `<div>${boundBadgesHtml}</div>` : ""}
                    </div>
                  </div>
                  ${detailHtml}
                </div>`;
            })
            .join("");

      return `
        <div class="studio-schema-group">
          <div class="studio-schema-group-head" data-toggle-schema="${esc(sc)}">
            <span>${collapsed ? "▸" : "▾"} ${esc(sc)}</span>
            <span>${grpTables.length} 表</span>
          </div>
          ${itemsHtml}
        </div>`;
    })
    .join("");

  // Bind schema group collapse
  listEl.querySelectorAll("[data-toggle-schema]").forEach((el) => {
    el.addEventListener("click", () => {
      const sc = el.dataset.toggleSchema;
      if (studio.collapsedSchemas.has(sc)) studio.collapsedSchemas.delete(sc);
      else studio.collapsedSchemas.add(sc);
      renderStudioSchema();
    });
  });

  // Bind table checkboxes (stop propagation so row doesn't toggle)
  listEl.querySelectorAll("[data-check-table]").forEach((chk) => {
    chk.addEventListener("click", (ev) => ev.stopPropagation());
    chk.addEventListener("change", () => {
      const fn = chk.dataset.checkTable;
      if (chk.checked) studio.selectedTables.add(fn);
      else studio.selectedTables.delete(fn);
      renderStudioHeader();
    });
  });

  // Bind bound-object jump badge
  listEl.querySelectorAll("[data-jump-obj]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const objName = btn.dataset.jumpObj;
      selectStudioItem("object", objName, { centerCanvas: true, openInspector: true });
    });
  });

  // Bind table expand/collapse
  listEl.querySelectorAll("[data-toggle-table]").forEach((row) => {
    row.addEventListener("click", () => {
      const fn = row.dataset.toggleTable;
      if (studio.expandedTables.has(fn)) studio.expandedTables.delete(fn);
      else studio.expandedTables.add(fn);
      renderStudioSchema();
    });
  });

  // Bind quick create object from PG table
  listEl.querySelectorAll("[data-create-from-table]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      createNewStudioObjectFromTable(btn.dataset.createFromTable);
    });
  });

  renderStudioHeader();
}

/* ---------- Center Canvas: Native SVG Meta-Model ---------- */
function computeStudioLayout(force = false) {
  const objs = studio.working.objects || [];
  if (!objs.length) return;

  // Group by logical column (0..4) for neat topological reading left-to-right
  const colBuckets = {};
  objs.forEach((o) => {
    const meta = getTypeMeta(o.neo4j_label || o.name);
    const col = meta.col ?? 2;
    (colBuckets[col] ||= []).push(o);
  });

  const sortedCols = Object.keys(colBuckets)
    .map(Number)
    .sort((a, b) => a - b);

  const colGap = 252;
  const rowGap = 114;
  sortedCols.forEach((col, cIdx) => {
    const bucket = colBuckets[col];
    bucket.forEach((o, rIdx) => {
      if (force || !studio.positions[o.name]) {
        studio.positions[o.name] = {
          x: 36 + cIdx * colGap,
          y: 34 + rIdx * rowGap,
        };
      }
    });
  });
}

function getCardEdgePoint(cx, cy, tx, ty, w, h) {
  const dx = tx - cx;
  const dy = ty - cy;
  if (Math.abs(dx) < 0.001 && Math.abs(dy) < 0.001) return { x: cx, y: cy };
  const hw = w / 2 + 2;
  const hh = h / 2 + 2;
  const scale = Math.min(
    Math.abs(dx) > 0.001 ? hw / Math.abs(dx) : Infinity,
    Math.abs(dy) > 0.001 ? hh / Math.abs(dy) : Infinity
  );
  return { x: cx + dx * scale, y: cy + dy * scale };
}

function renderStudioCanvas() {
  const svg = $("#studio-svg");
  if (!svg) return;

  const objs = studio.working.objects || [];
  const rels = studio.working.relations || [];
  computeStudioLayout(false);

  const { x, y, scale } = studio.view;

  // Group relations by unordered pair to fan out parallel/bidirectional edges
  const pairGroups = {};
  const selfLoopCounts = {};
  rels.forEach((r) => {
    if (r.from_object === r.to_object) {
      (selfLoopCounts[r.from_object] ||= []).push(r.name);
    } else {
      const key = [r.from_object, r.to_object].sort().join("::");
      (pairGroups[key] ||= []).push(r.name);
    }
  });

  let edgesMarkup = "";
  for (const r of rels) {
    const pFrom = studio.positions[r.from_object];
    const pTo = studio.positions[r.to_object];
    if (!pFrom || !pTo) continue;

    const itemState = getStudioItemState("relation", r.name);
    const isDraft = Boolean(itemState);
    const isSel = studio.selected?.kind === "relation" && studio.selected?.name === r.name;
    const isMapped = Boolean(r.mapping && r.mapping.source_table);

    const stroke = isSel
      ? "#14B8A6"
      : isDraft
      ? "#F59E0B"
      : isMapped
      ? "#10B981"
      : "#52525B";
    const dash = isDraft ? 'stroke-dasharray="5 3"' : !isMapped && !isSel ? 'stroke-dasharray="3 3"' : "";
    const strokeWidth = isSel ? 2.4 : isDraft ? 2 : isMapped ? 1.7 : 1.3;
    const markerId = isSel
      ? "studio-arrow-sel"
      : isDraft
      ? "studio-arrow-draft"
      : isMapped
      ? "studio-arrow-mapped"
      : "studio-arrow";

    let pathD = "";
    let labelX = 0;
    let labelY = 0;

    if (r.from_object === r.to_object) {
      // Self-loop above top edge of card
      const idx = (selfLoopCounts[r.from_object] || []).indexOf(r.name);
      const lift = 40 + idx * 34;
      const sx = pFrom.x + STUDIO_CARD_W * 0.34;
      const sy = pFrom.y;
      const ex = pFrom.x + STUDIO_CARD_W * 0.68;
      const ey = pFrom.y;
      pathD = `M ${sx} ${sy} C ${sx - 18} ${sy - lift}, ${ex + 18} ${ey - lift}, ${ex} ${ey}`;
      labelX = (sx + ex) / 2;
      labelY = sy - lift * 0.78;
    } else {
      const c1x = pFrom.x + STUDIO_CARD_W / 2;
      const c1y = pFrom.y + STUDIO_CARD_H / 2;
      const c2x = pTo.x + STUDIO_CARD_W / 2;
      const c2y = pTo.y + STUDIO_CARD_H / 2;

      const pairKey = [r.from_object, r.to_object].sort().join("::");
      const siblings = pairGroups[pairKey] || [r.name];
      const idx = siblings.indexOf(r.name);
      const centered = idx - (siblings.length - 1) / 2;
      const curveOffset = centered * 38;

      const mx = (c1x + c2x) / 2;
      const my = (c1y + c2y) / 2;
      const dx = c2x - c1x;
      const dy = c2y - c1y;
      const len = Math.hypot(dx, dy) || 1;
      // Normal vector consistent with canonical direction
      const dirSign = r.from_object < r.to_object ? 1 : -1;
      const nx = (-dy / len) * dirSign;
      const ny = (dx / len) * dirSign;

      const ctrlX = mx + nx * curveOffset;
      const ctrlY = my + ny * curveOffset;

      const startPt = getCardEdgePoint(c1x, c1y, ctrlX, ctrlY, STUDIO_CARD_W, STUDIO_CARD_H);
      const endPt = getCardEdgePoint(c2x, c2y, ctrlX, ctrlY, STUDIO_CARD_W, STUDIO_CARD_H);

      pathD = `M ${startPt.x.toFixed(1)} ${startPt.y.toFixed(1)} Q ${ctrlX.toFixed(1)} ${ctrlY.toFixed(1)} ${endPt.x.toFixed(1)} ${endPt.y.toFixed(1)}`;
      // Midpoint of quadratic bezier at t=0.5
      labelX = 0.25 * startPt.x + 0.5 * ctrlX + 0.25 * endPt.x;
      labelY = 0.25 * startPt.y + 0.5 * ctrlY + 0.25 * endPt.y;
    }

    const shortRel = r.name.length > 20 ? r.name.slice(0, 19) + "…" : r.name;
    const pillW = Math.max(58, shortRel.length * 6.2 + 20);
    const pillBg = isSel ? "#132A28" : isDraft ? "#292112" : "#18181B";
    const pillStroke = isSel ? "#14B8A6" : isDraft ? "#F59E0B" : "#27272A";

    edgesMarkup += `
      <g class="studio-edge" data-rel-name="${esc(r.name)}" style="cursor:pointer;">
        <path d="${pathD}" fill="none" stroke="transparent" stroke-width="14" />
        <path d="${pathD}" fill="none" stroke="${stroke}" stroke-width="${strokeWidth}" ${dash} marker-end="url(#${markerId})" />
        <g transform="translate(${labelX.toFixed(1)}, ${labelY.toFixed(1)})">
          <rect x="${(-pillW / 2).toFixed(1)}" y="-9" width="${pillW.toFixed(1)}" height="18" rx="3" fill="${pillBg}" stroke="${pillStroke}" stroke-width="1" />
          <circle cx="${(-pillW / 2 + 7).toFixed(1)}" cy="0" r="2.6" fill="${isMapped ? "#10B981" : "#52525B"}" />
          <text x="4" y="3.5" text-anchor="middle" font-size="9" font-family="var(--mono)" fill="${isSel ? "#2DD4BF" : isDraft ? "#FBBF24" : "#A1A1AA"}" font-weight="${isSel ? 700 : 500}">${esc(shortRel)}</text>
        </g>
        <title>${esc(r.name)} (${esc(r.from_object)} → ${esc(r.to_object)})${isMapped ? ` · mapping: ${r.mapping.source_table}` : " · 未配置 mapping"}</title>
      </g>`;
  }

  let nodesMarkup = "";
  for (const o of objs) {
    const pos = studio.positions[o.name];
    if (!pos) continue;
    const meta = getTypeMeta(o.neo4j_label || o.name);
    const itemState = getStudioItemState("object", o.name);
    const isDraft = Boolean(itemState);
    const isSel = studio.selected?.kind === "object" && studio.selected?.name === o.name;

    const borderStroke = isSel ? "#14B8A6" : isDraft ? "#F59E0B" : "#27272A";
    const borderWidth = isSel ? 2.0 : isDraft ? 1.8 : 1.0;
    const borderDash = isDraft && !isSel ? 'stroke-dasharray="5 3"' : "";
    const cardFill = isDraft ? "#221D14" : "#18181B";
    const selHalo = isSel
      ? `<rect x="-3" y="-3" width="${STUDIO_CARD_W + 6}" height="${STUDIO_CARD_H + 6}" rx="6" fill="none" stroke="rgba(20,184,166,0.28)" stroke-width="2" />`
      : "";

    const badgeText = itemState === "draft" ? "DRAFT" : itemState === "new" ? "新增" : itemState === "modified" ? "已改" : "";
    const statusPill = badgeText
      ? `<rect x="${STUDIO_CARD_W - 44}" y="7" width="37" height="15" rx="2" fill="rgba(245,158,11,0.16)" stroke="#F59E0B" stroke-width="0.9" />
         <text x="${STUDIO_CARD_W - 25.5}" y="17.5" text-anchor="middle" font-size="8.5" font-family="var(--mono)" font-weight="600" fill="#FBBF24">${badgeText}</text>`
      : "";

    const dispName = (o.display_name || o.name).length > 11 ? (o.display_name || o.name).slice(0, 10) + "…" : (o.display_name || o.name);
    const tblShort = (o.gold_table || "未绑定表").length > 24 ? (o.gold_table || "").slice(0, 23) + "…" : (o.gold_table || "未绑定表");
    const pkShort = (o.primary_key || "-").length > 16 ? (o.primary_key || "").slice(0, 15) + "…" : (o.primary_key || "-");
    const propCnt = (o.properties || []).length;

    nodesMarkup += `
      <g class="studio-node" data-obj-name="${esc(o.name)}" transform="translate(${pos.x.toFixed(1)}, ${pos.y.toFixed(1)})" style="cursor:grab;">
        ${selHalo}
        <rect x="0" y="0" width="${STUDIO_CARD_W}" height="${STUDIO_CARD_H}" rx="5" fill="${cardFill}" stroke="${borderStroke}" stroke-width="${borderWidth}" ${borderDash} />
        <rect x="0" y="0" width="4" height="${STUDIO_CARD_H}" rx="2" fill="${meta.color}" />
        ${statusPill}
        <text x="13" y="20" font-size="12" font-family="var(--sans)" font-weight="600" fill="#F4F4F5">${esc(dispName)}</text>
        <text x="13" y="36" font-size="10.5" font-family="var(--mono)" font-weight="500" fill="#A1A1AA">${esc(o.name)}</text>
        <text x="13" y="52" font-size="9.5" font-family="var(--mono)" fill="#2DD4BF">${esc(tblShort)}</text>
        <text x="13" y="68" font-size="9.5" font-family="var(--mono)" fill="#D4D4D8">PK: ${esc(pkShort)}</text>
        <text x="${STUDIO_CARD_W - 9}" y="68" text-anchor="end" font-size="9" font-family="var(--mono)" fill="#71717A">${propCnt} 字段</text>
        <title>${esc(o.display_name || o.name)} (${esc(o.name)})\nTable: ${esc(o.gold_table || "-")}\nPK: ${esc(o.primary_key || "-")}</title>
      </g>`;
  }

  svg.innerHTML = `
    <defs>
      <filter id="studio-card-shadow" x="-8%" y="-8%" width="118%" height="122%">
        <feDropShadow dx="0" dy="2" stdDeviation="2.5" flood-color="#0F172A" flood-opacity="0.08" />
      </filter>
      <marker id="studio-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#52525B" />
      </marker>
      <marker id="studio-arrow-mapped" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#10B981" />
      </marker>
      <marker id="studio-arrow-sel" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#14B8A6" />
      </marker>
      <marker id="studio-arrow-draft" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#F59E0B" />
      </marker>
    </defs>
    <g id="studio-viewport" transform="translate(${x.toFixed(1)},${y.toFixed(1)}) scale(${scale.toFixed(3)})">
      ${edgesMarkup}
      ${nodesMarkup}
    </g>`;

  // Bind node drag & click
  svg.querySelectorAll(".studio-node").forEach((el) => {
    el.addEventListener("mousedown", (ev) => {
      ev.stopPropagation();
      const name = el.dataset.objName;
      studio.draggingNode = name;
      studio.dragMoved = false;
      studio.dragStartClient = { x: ev.clientX, y: ev.clientY };
      studio.dragOriginPos = { ...(studio.positions[name] || { x: 40, y: 40 }) };
    });
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (studio.dragMoved) return;
      selectStudioItem("object", el.dataset.objName, { openInspector: true });
    });
  });

  // Bind edge click
  svg.querySelectorAll(".studio-edge").forEach((el) => {
    el.addEventListener("mousedown", (ev) => ev.stopPropagation());
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      selectStudioItem("relation", el.dataset.relName, { openInspector: true });
    });
  });
}

function setupStudioCanvasInteraction() {
  const stage = $("#studio-svg-stage");
  if (!stage) return;

  stage.addEventListener("mousedown", (ev) => {
    if (studio.draggingNode) return;
    studio.panning = true;
    studio.panStart = { x: ev.clientX - studio.view.x, y: ev.clientY - studio.view.y };
  });

  window.addEventListener("mousemove", (ev) => {
    if (studio.draggingNode) {
      const dx = ev.clientX - studio.dragStartClient.x;
      const dy = ev.clientY - studio.dragStartClient.y;
      if (Math.hypot(dx, dy) > 4) studio.dragMoved = true;
      studio.positions[studio.draggingNode] = {
        x: studio.dragOriginPos.x + dx / studio.view.scale,
        y: studio.dragOriginPos.y + dy / studio.view.scale,
      };
      renderStudioCanvas();
    } else if (studio.panning) {
      studio.view.x = ev.clientX - studio.panStart.x;
      studio.view.y = ev.clientY - studio.panStart.y;
      renderStudioCanvas();
    }
  });

  window.addEventListener("mouseup", () => {
    studio.draggingNode = null;
    studio.panning = false;
  });

  stage.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const rect = stage.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const oldScale = studio.view.scale;
      const factor = ev.deltaY < 0 ? 1.1 : 0.9;
      const newScale = Math.min(Math.max(oldScale * factor, 0.38), 2.0);
      // Zoom smoothly around mouse cursor
      studio.view.x = mx - ((mx - studio.view.x) / oldScale) * newScale;
      studio.view.y = my - ((my - studio.view.y) / oldScale) * newScale;
      studio.view.scale = newScale;
      renderStudioCanvas();
    },
    { passive: false }
  );
}

/* ---------- Bottom Metrics Drawer ---------- */
function renderStudioMetrics() {
  const countEl = $("#studio-metrics-count");
  const bodyEl = $("#studio-metrics-body");
  const drawerEl = $("#studio-metrics-drawer");
  const arrowEl = $("#studio-metrics-arrow");
  if (!bodyEl) return;

  const metrics = studio.working.metrics || [];
  if (countEl) countEl.textContent = String(metrics.length);
  if (drawerEl) drawerEl.classList.toggle("collapsed", studio.metricsCollapsed);
  if (arrowEl) arrowEl.textContent = studio.metricsCollapsed ? "▸" : "▾";

  if (!metrics.length) {
    bodyEl.innerHTML = `<div class="studio-empty-hint" style="grid-column:1/-1;">暂无受控指标定义，点击右侧「＋ 新建指标」创建。</div>`;
    return;
  }

  bodyEl.innerHTML = metrics
    .map((m) => {
      const st = getStudioItemState("metric", m.name);
      const isSel = studio.selected?.kind === "metric" && studio.selected?.name === m.name;
      const filtersHtml = (m.mandatory_filters || [])
        .map((f) => `<span class="studio-filter-chip">${esc(f)}</span>`)
        .join("");
      return `
        <div class="studio-metric-card ${isSel ? "is-selected" : ""} ${st ? "is-draft" : ""}" data-metric-name="${esc(m.name)}">
          <div class="studio-metric-top">
            <span class="studio-metric-name">${esc(m.display_name || m.name)}</span>
            <span class="studio-mini-pill">${esc(m.unit || "-")}</span>
          </div>
          <div class="muted" style="font-family:var(--mono);font-size:10px;">
            <code>${esc(m.name)}</code> · ${esc(m.source_table || "未绑定表")}
            ${st ? `<span class="kpi-badge badge-amber" style="margin-left:4px;">${st === "draft" ? "DRAFT" : "已改"}</span>` : ""}
          </div>
          <div class="studio-metric-sql" title="${esc(m.sql_expression || "")}">${esc(m.sql_expression || "")}</div>
          ${filtersHtml ? `<div class="studio-metric-filters">${filtersHtml}</div>` : ""}
          ${m.pitfall_note ? `<div class="studio-metric-pitfall">⚠ ${esc(m.pitfall_note)}</div>` : ""}
        </div>`;
    })
    .join("");

  bodyEl.querySelectorAll("[data-metric-name]").forEach((card) => {
    card.addEventListener("click", () => {
      selectStudioItem("metric", card.dataset.metricName, { openInspector: true });
    });
  });
}

/* ---------- Selection & Navigation ---------- */
function selectStudioItem(kind, name, { centerCanvas = false, openInspector = true } = {}) {
  studio.selected = { kind, name };
  if (kind === "object") {
    const obj = studio.working.objects.find((o) => o.name === name);
    studio.highlightedTable = obj?.gold_table || null;
    if (studio.highlightedTable) {
      studio.expandedTables.add(studio.highlightedTable);
    }
    if (centerCanvas && studio.positions[name]) {
      const stage = $("#studio-svg-stage");
      const sw = stage?.clientWidth || 420;
      const sh = stage?.clientHeight || 300;
      const pos = studio.positions[name];
      studio.view.x = sw / 2 - (pos.x + STUDIO_CARD_W / 2) * studio.view.scale;
      studio.view.y = sh / 2 - (pos.y + STUDIO_CARD_H / 2) * studio.view.scale;
    }
  } else {
    studio.highlightedTable = null;
  }

  if (openInspector) {
    studio.rightView = "inspector";
    if (studio.rightCollapsed) setStudioDrawerCollapsed("right", false);
  }
  renderStudioSchema();
  renderStudioCanvas();
  renderStudioMetrics();
  renderStudioRightPanel();

  if (studio.highlightedTable) {
    const row = document.querySelector(`[data-table-item="${CSS.escape(studio.highlightedTable)}"]`);
    if (row) row.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

function switchStudioRightView(viewName) {
  studio.rightView = viewName;
  if (studio.rightCollapsed) setStudioDrawerCollapsed("right", false);
  renderStudioRightPanel();
}

function renderStudioRightPanel() {
  $$(".studio-subtab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.studioView === studio.rightView);
  });
  $$(".studio-subpanel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `studio-view-${studio.rightView}`);
  });

  if (studio.rightView === "inspector") renderStudioInspector();
  else if (studio.rightView === "drafts") renderStudioDrafts();
  else if (studio.rightView === "validate") renderStudioValidate();
  else if (studio.rightView === "evolution" && window.StudioV2UI) {
    window.StudioV2UI.renderEvolutionTab(studio);
  }
}

/* ---------- Create New Items (Draft Only) ---------- */
function createNewStudioObject() {
  let idx = studio.working.objects.length + 1;
  let name = `NewObject${idx}`;
  while (studio.working.objects.some((o) => o.name === name)) {
    idx += 1;
    name = `NewObject${idx}`;
  }
  const newObj = {
    name,
    display_name: "新建业务对象",
    primary_key: "id",
    gold_table: "gold.dim_new_object",
    neo4j_label: name,
    description: "新建本体对象描述",
    properties: [{ name: "id", type: "string", description: "主键唯一编码" }],
  };
  studio.working.objects.push(newObj);
  studio.positions[name] = {
    x: 60 + ((studio.working.objects.length - 1) % 3) * 230,
    y: 40 + Math.floor((studio.working.objects.length - 1) / 3) * 114,
  };
  markStudioDirty();
  selectStudioItem("object", name, { centerCanvas: true, openInspector: true });
  showToast(`已新建对象草稿 ${name}（需校验并认证后写入 YAML）`);
}

function createNewStudioObjectFromTable(fullTableName) {
  const tbl = (studio.schema.tables || []).find((t) => t.full_name === fullTableName);
  if (!tbl) return;
  let baseName = toPascalCase(tbl.table);
  let name = baseName;
  let seq = 2;
  while (studio.working.objects.some((o) => o.name === name)) {
    name = `${baseName}${seq++}`;
  }
  const pk = (tbl.primary_keys && tbl.primary_keys[0]) || (tbl.columns?.[0]?.name) || "id";
  const props = (tbl.columns || []).slice(0, 12).map((c) => ({
    name: c.name,
    type: mapPgTypeToOntologyType(c.data_type),
    description: c.comment || c.name,
  }));
  if (!props.length) props.push({ name: pk, type: "string", description: "主键" });

  const newObj = {
    name,
    display_name: tbl.comment ? tbl.comment.slice(0, 18) : name,
    primary_key: pk,
    gold_table: tbl.full_name,
    neo4j_label: name,
    description: tbl.comment || `映射自数仓表 ${tbl.full_name}`,
    properties: props,
  };
  studio.working.objects.push(newObj);
  studio.positions[name] = {
    x: 80 + ((studio.working.objects.length - 1) % 3) * 230,
    y: 44 + Math.floor((studio.working.objects.length - 1) / 3) * 114,
  };
  markStudioDirty();
  selectStudioItem("object", name, { centerCanvas: true, openInspector: true });
  showToast(`已基于 ${fullTableName} 创建对象草稿 ${name}`);
}

function createNewStudioRelation() {
  if (studio.working.objects.length < 1) {
    showToast("请先至少创建一个本体对象", "error");
    return;
  }
  let idx = studio.working.relations.length + 1;
  let name = `NEW_RELATION_${idx}`;
  while (studio.working.relations.some((r) => r.name === name)) {
    idx += 1;
    name = `NEW_RELATION_${idx}`;
  }
  const fromObj =
    (studio.selected?.kind === "object" && studio.selected.name) || studio.working.objects[0].name;
  const toObj =
    studio.working.objects.find((o) => o.name !== fromObj)?.name || studio.working.objects[0].name;
  const newRel = {
    name,
    from_object: fromObj,
    to_object: toObj,
    description: "新建对象关联关系",
    properties: [],
    mapping: {
      source_table: "",
      from_column: "",
      to_column: "",
      property_columns: {},
    },
  };
  studio.working.relations.push(newRel);
  markStudioDirty();
  selectStudioItem("relation", name, { openInspector: true });
  showToast(`已新建关系草稿 ${name}`);
}

function createNewStudioMetric() {
  let idx = studio.working.metrics.length + 1;
  let name = `new_metric_${idx}`;
  while (studio.working.metrics.some((m) => m.name === name)) {
    idx += 1;
    name = `new_metric_${idx}`;
  }
  const newMetric = {
    name,
    display_name: "新建受控指标",
    unit: "ratio",
    description: "受控业务指标说明",
    source_table: "gold.fact_production_daily",
    sql_expression: "COUNT(*)",
    mandatory_filters: ["1 = 1"],
    allowed_dimensions: ["prod_date"],
    pitfall_note: "请补充该指标的口径禁忌与过滤说明。",
  };
  studio.working.metrics.push(newMetric);
  studio.metricsCollapsed = false;
  markStudioDirty();
  selectStudioItem("metric", name, { openInspector: true });
  showToast(`已新建指标草稿 ${name}`);
}

/* ---------- Right Panel Sub-View 1: Attribute Inspector ---------- */
function renderStudioInspector() {
  const box = $("#studio-view-inspector");
  if (!box) return;

  if (!studio.selected) {
    const dirty = hasStudioUnsavedChanges();
    box.innerHTML = `
      <div class="card-box">
        <div style="font-weight:700;margin-bottom:4px;">本体元模型属性检查器</div>
        <p class="muted">点击左侧 PG 数仓表的绑定徽章、中间画布的对象卡片/关系边，或底部的受控指标卡片即可在此精细编辑。</p>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:9px;">
          <button type="button" class="btn-small" id="insp-quick-obj">＋ 新建对象</button>
          <button type="button" class="btn-small" id="insp-quick-rel">＋ 新建关系</button>
          <button type="button" class="btn-small" id="insp-quick-met">＋ 新建指标</button>
        </div>
      </div>
      <div class="studio-sec-box">
        <div class="studio-sec-head"><span>当前本体元信息</span></div>
        <div class="muted" style="font-family:var(--mono);font-size:11px;line-height:1.6;">
          Domain: <strong>${esc(studio.meta.objects_meta?.domain || "-")}</strong><br/>
          Objects v${esc(studio.meta.objects_meta?.version || "-")} (${studio.working.objects.length})<br/>
          Relations v${esc(studio.meta.relations_meta?.version || "-")} (${studio.working.relations.length}) · max_hops=${esc(studio.meta.relations_meta?.max_traversal_hops ?? 3)}<br/>
          Metrics v${esc(studio.meta.metrics_meta?.version || "-")} (${studio.working.metrics.length})
        </div>
        ${
          dirty
            ? `<button type="button" class="btn-reject" id="insp-discard-all" style="margin-top:6px;">↺ 放弃全部未保存草稿修改</button>`
            : ""
        }
      </div>`;
    $("#insp-quick-obj")?.addEventListener("click", createNewStudioObject);
    $("#insp-quick-rel")?.addEventListener("click", createNewStudioRelation);
    $("#insp-quick-met")?.addEventListener("click", createNewStudioMetric);
    $("#insp-discard-all")?.addEventListener("click", () => {
      studio.working = deepClone(studio.certified);
      studio.adoptedDraftKeys.clear();
      studio.validation = null;
      studio.validationStale = false;
      studio.selected = null;
      renderStudioAll();
      showToast("已恢复为最近一次认证的本体配置");
    });
    return;
  }

  if (studio.selected.kind === "object") {
    renderObjectInspector(box, studio.selected.name);
  } else if (studio.selected.kind === "relation") {
    renderRelationInspector(box, studio.selected.name);
  } else if (studio.selected.kind === "metric") {
    renderMetricInspector(box, studio.selected.name);
  }
}

function renderObjectInspector(box, objName) {
  const obj = studio.working.objects.find((o) => o.name === objName);
  if (!obj) {
    studio.selected = null;
    renderStudioInspector();
    return;
  }
  updateStudioColumnDatalist(obj.gold_table);
  const st = getStudioItemState("object", obj.name);
  const badgeHtml = st
    ? `<span class="kpi-badge badge-amber">${st === "draft" ? "DRAFT" : st === "new" ? "新增草稿" : "已修改"}</span>`
    : `<span class="kpi-badge badge-green">已认证</span>`;

  const propsRowsHtml = (obj.properties || [])
    .map(
      (p, idx) => `
      <div class="studio-prop-row" data-prop-idx="${idx}">
        <div class="studio-prop-top">
          <input type="text" class="studio-input mono prop-name" list="dl-studio-columns" value="${esc(p.name || "")}" placeholder="属性名" />
          <select class="studio-select prop-type">
            ${STUDIO_PROP_TYPES.map((t) => `<option value="${t}" ${p.type === t ? "selected" : ""}>${t}</option>`).join("")}
            ${!STUDIO_PROP_TYPES.includes(p.type) && p.type ? `<option value="${esc(p.type)}" selected>${esc(p.type)}</option>` : ""}
          </select>
          <button type="button" class="studio-icon-del" data-del-prop="${idx}" title="删除属性">×</button>
        </div>
        <input type="text" class="studio-input prop-desc" value="${esc(p.description || "")}" placeholder="属性业务含义说明" />
        <input type="text" class="studio-input mono prop-enum" value="${esc(Array.isArray(p.enum) ? p.enum.join(", ") : "")}" placeholder="可选枚举值（英文逗号分隔，如 ACTIVE, ALARM）" />
      </div>`
    )
    .join("");

  box.innerHTML = `
    <div class="studio-form-head">
      <div class="studio-form-title">
        <span>对象 · ${esc(obj.name)}</span>
        ${badgeHtml}
      </div>
      <button type="button" class="btn-reject" id="btn-del-obj" style="padding:3px 8px;font-size:11px;">删除</button>
    </div>

    <div class="studio-field-row">
      <div class="studio-field">
        <label>英文标识 (name)</label>
        <input id="f-obj-name" class="studio-input mono" value="${esc(obj.name)}" />
      </div>
      <div class="studio-field">
        <label>中文名称 (display_name)</label>
        <input id="f-obj-disp" class="studio-input" value="${esc(obj.display_name)}" />
      </div>
    </div>

    <div class="studio-field-row">
      <div class="studio-field">
        <label>数仓物理表 (gold_table)</label>
        <input id="f-obj-table" class="studio-input mono" list="dl-studio-tables" value="${esc(obj.gold_table)}" placeholder="gold.dim_xxx" />
      </div>
      <div class="studio-field">
        <label>主键列 (primary_key)</label>
        <input id="f-obj-pk" class="studio-input mono" list="dl-studio-columns" value="${esc(obj.primary_key)}" placeholder="id" />
      </div>
    </div>

    <div class="studio-field">
      <label>Neo4j 标签 (neo4j_label)</label>
      <input id="f-obj-label" class="studio-input mono" value="${esc(obj.neo4j_label)}" />
    </div>

    <div class="studio-field">
      <label>业务语义说明 (description)</label>
      <textarea id="f-obj-desc" class="studio-textarea">${esc(obj.description)}</textarea>
    </div>

    <div class="studio-sec-box">
      <div class="studio-sec-head">
        <span>属性字段 (${(obj.properties || []).length})</span>
        <div style="display:flex;gap:4px;">
          <button type="button" class="btn-small" id="btn-obj-sync-cols" title="从左侧已探查的 PG 数仓表补齐缺失列">↓ 从 PG 补列</button>
          <button type="button" class="btn-small" id="btn-obj-add-prop">＋ 属性</button>
        </div>
      </div>
      <div id="obj-props-list" style="display:flex;flex-direction:column;gap:5px;">
        ${propsRowsHtml || `<div class="muted">请至少保留一个主键属性</div>`}
      </div>
    </div>

    <div class="studio-form-actions">
      <span class="muted" style="font-size:10.5px;">修改自动保存在前端草稿态</span>
      <button type="button" class="btn-primary studio-btn-sm" id="btn-obj-apply">应用到画布</button>
    </div>`;

  const applyObjectForm = ({ rerenderInspector = false } = {}) => {
    const newName = $("#f-obj-name").value.trim() || obj.name;
    const oldName = obj.name;
    if (newName !== oldName && studio.working.objects.some((o) => o.name === newName)) {
      showToast(`对象名 ${newName} 已存在，请更换`, "error");
      $("#f-obj-name").value = oldName;
      return false;
    }
    const props = Array.from(box.querySelectorAll(".studio-prop-row"))
      .map((row) => {
        const enumRaw = row.querySelector(".prop-enum").value.trim();
        const enumList = enumRaw ? enumRaw.split(",").map((s) => s.trim()).filter(Boolean) : [];
        const p = {
          name: row.querySelector(".prop-name").value.trim(),
          type: row.querySelector(".prop-type").value.trim() || "string",
          description: row.querySelector(".prop-desc").value.trim(),
        };
        if (enumList.length) p.enum = enumList;
        return p;
      })
      .filter((p) => p.name);

    obj.name = newName;
    obj.display_name = $("#f-obj-disp").value.trim();
    obj.gold_table = $("#f-obj-table").value.trim();
    obj.primary_key = $("#f-obj-pk").value.trim();
    obj.neo4j_label = $("#f-obj-label").value.trim() || newName;
    obj.description = $("#f-obj-desc").value.trim();
    obj.properties = props;

    if (newName !== oldName) {
      // Cascade rename to relation endpoints and canvas position
      if (studio.positions[oldName]) {
        studio.positions[newName] = studio.positions[oldName];
        delete studio.positions[oldName];
      }
      studio.working.relations.forEach((r) => {
        if (r.from_object === oldName) r.from_object = newName;
        if (r.to_object === oldName) r.to_object = newName;
      });
      if (studio.adoptedDraftKeys.has(`object:${oldName}`)) {
        studio.adoptedDraftKeys.delete(`object:${oldName}`);
        studio.adoptedDraftKeys.add(`object:${newName}`);
      }
      studio.selected = { kind: "object", name: newName };
    }
    studio.highlightedTable = obj.gold_table || null;
    updateStudioColumnDatalist(obj.gold_table);
    markStudioDirty();
    if (rerenderInspector) renderStudioInspector();
    return true;
  };

  box.querySelectorAll("input, select, textarea").forEach((el) => {
    el.addEventListener("change", () => applyObjectForm({ rerenderInspector: false }));
  });
  $("#f-obj-table").addEventListener("input", (ev) => {
    updateStudioColumnDatalist(ev.target.value.trim());
  });
  $("#btn-obj-apply").addEventListener("click", () => {
    if (applyObjectForm({ rerenderInspector: true })) showToast(`已更新对象草稿 ${obj.name}`);
  });
  $("#btn-obj-add-prop").addEventListener("click", () => {
    applyObjectForm({ rerenderInspector: false });
    obj.properties.push({ name: "new_field", type: "string", description: "" });
    markStudioDirty();
    renderStudioInspector();
  });
  $("#btn-obj-sync-cols").addEventListener("click", () => {
    applyObjectForm({ rerenderInspector: false });
    const tbl = (studio.schema.tables || []).find((t) => t.full_name === obj.gold_table);
    if (!tbl) {
      showToast(`未在左侧 PG Schema 中找到表 ${obj.gold_table}`, "error");
      return;
    }
    const existing = new Set((obj.properties || []).map((p) => p.name));
    let added = 0;
    for (const c of tbl.columns || []) {
      if (!existing.has(c.name)) {
        obj.properties.push({
          name: c.name,
          type: mapPgTypeToOntologyType(c.data_type),
          description: c.comment || c.name,
        });
        added += 1;
      }
    }
    markStudioDirty();
    renderStudioInspector();
    showToast(added > 0 ? `已从 ${tbl.full_name} 补齐 ${added} 个字段` : "所有数仓列均已存在");
  });
  box.querySelectorAll("[data-del-prop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.delProp);
      applyObjectForm({ rerenderInspector: false });
      obj.properties.splice(idx, 1);
      markStudioDirty();
      renderStudioInspector();
    });
  });
  $("#btn-del-obj").addEventListener("click", () => {
    const linkedRels = studio.working.relations.filter(
      (r) => r.from_object === obj.name || r.to_object === obj.name
    );
    const msg = linkedRels.length
      ? `确定删除对象 ${obj.name} 吗？同时将移除与其相连的 ${linkedRels.length} 条关系（仅草稿态生效）。`
      : `确定删除对象 ${obj.name} 吗？（仅草稿态生效）`;
    if (!window.confirm(msg)) return;
    studio.working.objects = studio.working.objects.filter((o) => o.name !== obj.name);
    studio.working.relations = studio.working.relations.filter(
      (r) => r.from_object !== obj.name && r.to_object !== obj.name
    );
    delete studio.positions[obj.name];
    studio.selected = null;
    markStudioDirty();
    renderStudioInspector();
    showToast(`已从草稿画布删除对象 ${obj.name}`);
  });
}

function renderRelationInspector(box, relName) {
  const rel = studio.working.relations.find((r) => r.name === relName);
  if (!rel) {
    studio.selected = null;
    renderStudioInspector();
    return;
  }
  const hasMapping = Boolean(rel.mapping);
  const mapping = rel.mapping || { source_table: "", from_column: "", to_column: "", property_columns: {} };
  updateStudioColumnDatalist(mapping.source_table || "");

  const st = getStudioItemState("relation", rel.name);
  const badgeHtml = st
    ? `<span class="kpi-badge badge-amber">${st === "draft" ? "DRAFT" : st === "new" ? "新增草稿" : "已修改"}</span>`
    : `<span class="kpi-badge badge-green">已认证</span>`;

  const objOptions = (selectedVal) =>
    studio.working.objects
      .map((o) => `<option value="${esc(o.name)}" ${o.name === selectedVal ? "selected" : ""}>${esc(o.name)} (${esc(o.display_name)})</option>`)
      .join("");

  const propColsEntries = Object.entries(mapping.property_columns || {});
  const propColsHtml = propColsEntries
    .map(
      ([rk, tc], idx) => `
      <div class="studio-kv-row" data-map-col-idx="${idx}">
        <input type="text" class="studio-input mono map-rel-prop" value="${esc(rk)}" placeholder="关系属性名" />
        <input type="text" class="studio-input mono map-tbl-col" list="dl-studio-columns" value="${esc(tc)}" placeholder="物理表列名" />
        <button type="button" class="studio-icon-del" data-del-map-col="${idx}" title="删除列映射">×</button>
      </div>`
    )
    .join("");

  const relPropsHtml = (rel.properties || [])
    .map(
      (p, idx) => `
      <div class="studio-prop-row" data-rprop-idx="${idx}">
        <div class="studio-prop-top">
          <input type="text" class="studio-input mono rprop-name" value="${esc(p.name || "")}" placeholder="边属性名" />
          <select class="studio-select rprop-type">
            ${STUDIO_PROP_TYPES.map((t) => `<option value="${t}" ${p.type === t ? "selected" : ""}>${t}</option>`).join("")}
          </select>
          <button type="button" class="studio-icon-del" data-del-rprop="${idx}" title="删除属性">×</button>
        </div>
        <input type="text" class="studio-input rprop-desc" value="${esc(p.description || "")}" placeholder="边属性说明" />
      </div>`
    )
    .join("");

  box.innerHTML = `
    <div class="studio-form-head">
      <div class="studio-form-title">
        <span>关系 · ${esc(rel.name)}</span>
        ${badgeHtml}
      </div>
      <button type="button" class="btn-reject" id="btn-del-rel" style="padding:3px 8px;font-size:11px;">删除</button>
    </div>

    <div class="studio-field">
      <label>关系名 (name, UPPER_SNAKE_CASE)</label>
      <input id="f-rel-name" class="studio-input mono" value="${esc(rel.name)}" />
    </div>

    <div class="studio-field-row">
      <div class="studio-field">
        <label>起点对象 (from_object)</label>
        <select id="f-rel-from" class="studio-select">${objOptions(rel.from_object)}</select>
      </div>
      <div class="studio-field">
        <label>终点对象 (to_object)</label>
        <select id="f-rel-to" class="studio-select">${objOptions(rel.to_object)}</select>
      </div>
    </div>

    <div class="studio-field">
      <label>关系语义说明 (description)</label>
      <textarea id="f-rel-desc" class="studio-textarea">${esc(rel.description)}</textarea>
    </div>

    <div class="studio-sec-box">
      <div class="studio-sec-head">
        <label class="studio-check-label" style="font-weight:700;">
          <input type="checkbox" id="f-rel-has-mapping" ${hasMapping ? "checked" : ""} />
          <span>物理数仓映射 (mapping · 增量同步 Neo4j)</span>
        </label>
      </div>
      <div id="rel-mapping-fields" style="display:${hasMapping ? "flex" : "none"};flex-direction:column;gap:6px;">
        <div class="studio-field">
          <label>来源物理表 (source_table)</label>
          <input id="f-rel-map-table" class="studio-input mono" list="dl-studio-tables" value="${esc(mapping.source_table || "")}" placeholder="gold.dim_xxx" />
        </div>
        <div class="studio-field-row">
          <div class="studio-field">
            <label>起点主键列 (from_column)</label>
            <input id="f-rel-map-from" class="studio-input mono" list="dl-studio-columns" value="${esc(mapping.from_column || "")}" placeholder="from_id" />
          </div>
          <div class="studio-field">
            <label>终点主键列 (to_column)</label>
            <input id="f-rel-map-to" class="studio-input mono" list="dl-studio-columns" value="${esc(mapping.to_column || "")}" placeholder="to_id" />
          </div>
        </div>
        <div class="studio-sec-head" style="margin-top:2px;">
          <span>边属性列映射 (property_columns)</span>
          <button type="button" class="btn-small" id="btn-rel-add-map-col">＋ 映射列</button>
        </div>
        <div id="rel-map-cols-list" style="display:flex;flex-direction:column;gap:4px;">
          ${propColsHtml || `<div class="muted" style="font-size:10.5px;">暂无边属性列映射（可选）</div>`}
        </div>
      </div>
    </div>

    <div class="studio-sec-box">
      <div class="studio-sec-head">
        <span>关系属性定义 (${(rel.properties || []).length})</span>
        <button type="button" class="btn-small" id="btn-rel-add-prop">＋ 属性</button>
      </div>
      <div style="display:flex;flex-direction:column;gap:5px;">
        ${relPropsHtml || `<div class="muted" style="font-size:10.5px;">无关系属性</div>`}
      </div>
    </div>

    <div class="studio-form-actions">
      <span class="muted" style="font-size:10.5px;">修改自动保存在前端草稿态</span>
      <button type="button" class="btn-primary studio-btn-sm" id="btn-rel-apply">应用到画布</button>
    </div>`;

  const applyRelationForm = ({ rerenderInspector = false } = {}) => {
    const newName = $("#f-rel-name").value.trim() || rel.name;
    const oldName = rel.name;
    if (newName !== oldName && studio.working.relations.some((r) => r.name === newName)) {
      showToast(`关系名 ${newName} 已存在，请更换`, "error");
      $("#f-rel-name").value = oldName;
      return false;
    }

    rel.name = newName;
    rel.from_object = $("#f-rel-from").value;
    rel.to_object = $("#f-rel-to").value;
    rel.description = $("#f-rel-desc").value.trim();

    rel.properties = Array.from(box.querySelectorAll("[data-rprop-idx]"))
      .map((row) => ({
        name: row.querySelector(".rprop-name").value.trim(),
        type: row.querySelector(".rprop-type").value.trim() || "string",
        description: row.querySelector(".rprop-desc").value.trim(),
      }))
      .filter((p) => p.name);

    const enabled = $("#f-rel-has-mapping").checked;
    if (enabled) {
      const propCols = {};
      box.querySelectorAll("[data-map-col-idx]").forEach((row) => {
        const k = row.querySelector(".map-rel-prop").value.trim();
        const v = row.querySelector(".map-tbl-col").value.trim();
        if (k || v) propCols[k] = v;
      });
      rel.mapping = {
        source_table: $("#f-rel-map-table").value.trim(),
        from_column: $("#f-rel-map-from").value.trim(),
        to_column: $("#f-rel-map-to").value.trim(),
        property_columns: propCols,
      };
      updateStudioColumnDatalist(rel.mapping.source_table);
    } else {
      rel.mapping = null;
    }

    if (newName !== oldName) {
      if (studio.adoptedDraftKeys.has(`relation:${oldName}`)) {
        studio.adoptedDraftKeys.delete(`relation:${oldName}`);
        studio.adoptedDraftKeys.add(`relation:${newName}`);
      }
      studio.selected = { kind: "relation", name: newName };
    }
    markStudioDirty();
    if (rerenderInspector) renderStudioInspector();
    return true;
  };

  $("#f-rel-has-mapping").addEventListener("change", (ev) => {
    const enabled = ev.target.checked;
    $("#rel-mapping-fields").style.display = enabled ? "flex" : "none";
    if (enabled && !rel.mapping) {
      rel.mapping = { source_table: "", from_column: "", to_column: "", property_columns: {} };
    }
    applyRelationForm({ rerenderInspector: false });
  });
  $("#f-rel-map-table").addEventListener("input", (ev) => {
    updateStudioColumnDatalist(ev.target.value.trim());
  });
  box.querySelectorAll("input:not(#f-rel-has-mapping), select, textarea").forEach((el) => {
    el.addEventListener("change", () => applyRelationForm({ rerenderInspector: false }));
  });
  $("#btn-rel-apply").addEventListener("click", () => {
    if (applyRelationForm({ rerenderInspector: true })) showToast(`已更新关系草稿 ${rel.name}`);
  });
  $("#btn-rel-add-prop").addEventListener("click", () => {
    applyRelationForm({ rerenderInspector: false });
    rel.properties.push({ name: "rel_attr", type: "string", description: "" });
    markStudioDirty();
    renderStudioInspector();
  });
  $("#btn-rel-add-map-col").addEventListener("click", () => {
    applyRelationForm({ rerenderInspector: false });
    if (!rel.mapping) rel.mapping = { source_table: "", from_column: "", to_column: "", property_columns: {} };
    const k = `prop_${Object.keys(rel.mapping.property_columns || {}).length + 1}`;
    rel.mapping.property_columns[k] = "";
    markStudioDirty();
    renderStudioInspector();
  });
  box.querySelectorAll("[data-del-rprop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.delRprop);
      applyRelationForm({ rerenderInspector: false });
      rel.properties.splice(idx, 1);
      markStudioDirty();
      renderStudioInspector();
    });
  });
  box.querySelectorAll("[data-del-map-col]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.delMapCol);
      applyRelationForm({ rerenderInspector: false });
      const entries = Object.entries(rel.mapping?.property_columns || {});
      entries.splice(idx, 1);
      if (rel.mapping) rel.mapping.property_columns = Object.fromEntries(entries);
      markStudioDirty();
      renderStudioInspector();
    });
  });
  $("#btn-del-rel").addEventListener("click", () => {
    if (!window.confirm(`确定删除关系 ${rel.name} 吗？（仅草稿态生效）`)) return;
    studio.working.relations = studio.working.relations.filter((r) => r.name !== rel.name);
    studio.selected = null;
    markStudioDirty();
    renderStudioInspector();
    showToast(`已从草稿画布删除关系 ${rel.name}`);
  });
}

function renderMetricInspector(box, metricName) {
  const m = studio.working.metrics.find((x) => x.name === metricName);
  if (!m) {
    studio.selected = null;
    renderStudioInspector();
    return;
  }
  updateStudioColumnDatalist(m.source_table || "");

  const st = getStudioItemState("metric", m.name);
  const badgeHtml = st
    ? `<span class="kpi-badge badge-amber">${st === "draft" ? "DRAFT" : st === "new" ? "新增草稿" : "已修改"}</span>`
    : `<span class="kpi-badge badge-green">已认证</span>`;

  const filtersHtml = (m.mandatory_filters || [])
    .map(
      (f, idx) => `
      <div class="studio-list-row" data-mfilter-idx="${idx}">
        <input type="text" class="studio-input mono mfilter-val" value="${esc(f)}" placeholder="例如 order_type = 'MP'" />
        <button type="button" class="studio-icon-del" data-del-mfilter="${idx}" title="删除过滤条件">×</button>
      </div>`
    )
    .join("");

  const dimsHtml = (m.allowed_dimensions || [])
    .map(
      (d, idx) => `
      <div class="studio-list-row" data-mdim-idx="${idx}">
        <input type="text" class="studio-input mono mdim-val" list="dl-studio-columns" value="${esc(d)}" placeholder="维度列名" />
        <button type="button" class="studio-icon-del" data-del-mdim="${idx}" title="删除维度">×</button>
      </div>`
    )
    .join("");

  box.innerHTML = `
    <div class="studio-form-head">
      <div class="studio-form-title">
        <span>指标 · ${esc(m.name)}</span>
        ${badgeHtml}
      </div>
      <button type="button" class="btn-reject" id="btn-del-metric" style="padding:3px 8px;font-size:11px;">删除</button>
    </div>

    <div class="studio-field-row">
      <div class="studio-field">
        <label>指标标识 (name)</label>
        <input id="f-met-name" class="studio-input mono" value="${esc(m.name)}" />
      </div>
      <div class="studio-field">
        <label>单位 (unit)</label>
        <input id="f-met-unit" class="studio-input mono" value="${esc(m.unit)}" placeholder="ratio / hours / count" />
      </div>
    </div>

    <div class="studio-field">
      <label>中文名称 (display_name)</label>
      <input id="f-met-disp" class="studio-input" value="${esc(m.display_name)}" />
    </div>

    <div class="studio-field">
      <label>来源事实表 (source_table)</label>
      <input id="f-met-table" class="studio-input mono" list="dl-studio-tables" value="${esc(m.source_table)}" placeholder="gold.fact_xxx" />
    </div>

    <div class="studio-field">
      <label>SQL 聚合表达式 (sql_expression)</label>
      <textarea id="f-met-sql" class="studio-textarea mono">${esc(m.sql_expression)}</textarea>
    </div>

    <div class="studio-field">
      <label>指标口径说明 (description)</label>
      <textarea id="f-met-desc" class="studio-textarea">${esc(m.description)}</textarea>
    </div>

    <div class="studio-sec-box">
      <div class="studio-sec-head">
        <span>强制过滤条件 (mandatory_filters)</span>
        <button type="button" class="btn-small" id="btn-met-add-filter">＋ 条件</button>
      </div>
      <div style="display:flex;flex-direction:column;gap:4px;">
        ${filtersHtml || `<div class="muted">至少需要 1 条强制过滤条件</div>`}
      </div>
    </div>

    <div class="studio-sec-box">
      <div class="studio-sec-head">
        <span>允许下钻维度 (allowed_dimensions)</span>
        <button type="button" class="btn-small" id="btn-met-add-dim">＋ 维度</button>
      </div>
      <div style="display:flex;flex-direction:column;gap:4px;">
        ${dimsHtml || `<div class="muted">至少需要 1 个允许维度</div>`}
      </div>
    </div>

    <div class="studio-field">
      <label>口径坑位警示 (pitfall_note)</label>
      <textarea id="f-met-pitfall" class="studio-textarea">${esc(m.pitfall_note)}</textarea>
    </div>

    <div class="studio-form-actions">
      <span class="muted" style="font-size:10.5px;">修改自动保存在前端草稿态</span>
      <button type="button" class="btn-primary studio-btn-sm" id="btn-met-apply">应用草稿变更</button>
    </div>`;

  const applyMetricForm = ({ rerenderInspector = false } = {}) => {
    const newName = $("#f-met-name").value.trim() || m.name;
    const oldName = m.name;
    if (newName !== oldName && studio.working.metrics.some((x) => x.name === newName)) {
      showToast(`指标名 ${newName} 已存在，请更换`, "error");
      $("#f-met-name").value = oldName;
      return false;
    }
    m.name = newName;
    m.display_name = $("#f-met-disp").value.trim();
    m.unit = $("#f-met-unit").value.trim();
    m.source_table = $("#f-met-table").value.trim();
    m.sql_expression = $("#f-met-sql").value.trim();
    m.description = $("#f-met-desc").value.trim();
    m.pitfall_note = $("#f-met-pitfall").value.trim();
    m.mandatory_filters = Array.from(box.querySelectorAll(".mfilter-val"))
      .map((i) => i.value.trim())
      .filter(Boolean);
    m.allowed_dimensions = Array.from(box.querySelectorAll(".mdim-val"))
      .map((i) => i.value.trim())
      .filter(Boolean);

    if (newName !== oldName) {
      if (studio.adoptedDraftKeys.has(`metric:${oldName}`)) {
        studio.adoptedDraftKeys.delete(`metric:${oldName}`);
        studio.adoptedDraftKeys.add(`metric:${newName}`);
      }
      studio.selected = { kind: "metric", name: newName };
    }
    updateStudioColumnDatalist(m.source_table);
    markStudioDirty();
    if (rerenderInspector) renderStudioInspector();
    return true;
  };

  $("#f-met-table").addEventListener("input", (ev) => {
    updateStudioColumnDatalist(ev.target.value.trim());
  });
  box.querySelectorAll("input, textarea").forEach((el) => {
    el.addEventListener("change", () => applyMetricForm({ rerenderInspector: false }));
  });
  $("#btn-met-apply").addEventListener("click", () => {
    if (applyMetricForm({ rerenderInspector: true })) showToast(`已更新指标草稿 ${m.name}`);
  });
  $("#btn-met-add-filter").addEventListener("click", () => {
    applyMetricForm({ rerenderInspector: false });
    m.mandatory_filters.push("");
    renderStudioInspector();
  });
  $("#btn-met-add-dim").addEventListener("click", () => {
    applyMetricForm({ rerenderInspector: false });
    m.allowed_dimensions.push("");
    renderStudioInspector();
  });
  box.querySelectorAll("[data-del-mfilter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.delMfilter);
      applyMetricForm({ rerenderInspector: false });
      m.mandatory_filters.splice(idx, 1);
      markStudioDirty();
      renderStudioInspector();
    });
  });
  box.querySelectorAll("[data-del-mdim]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.delMdim);
      applyMetricForm({ rerenderInspector: false });
      m.allowed_dimensions.splice(idx, 1);
      markStudioDirty();
      renderStudioInspector();
    });
  });
  $("#btn-del-metric").addEventListener("click", () => {
    if (!window.confirm(`确定删除指标 ${m.name} 吗？（仅草稿态生效）`)) return;
    studio.working.metrics = studio.working.metrics.filter((x) => x.name !== m.name);
    studio.selected = null;
    markStudioDirty();
    renderStudioInspector();
    showToast(`已从草稿列表删除指标 ${m.name}`);
  });
}

/* ---------- Right Panel Sub-View 2: AI DRAFT Review ---------- */
async function runStudioAiDraft() {
  const tables = Array.from(studio.selectedTables);
  if (!tables.length) {
    showToast("请先在左侧 PG 数仓抽屉中勾选至少 1 张表", "error");
    return;
  }
  const hint = ($("#studio-ai-hint")?.value || "").trim();
  studio.runningAiDraft = true;
  studio.aiError = null;
  const runBtn = $("#btn-studio-ai-run");
  if (runBtn) {
    runBtn.disabled = true;
    runBtn.textContent = "生成 DRAFT 中...";
  }

  try {
    const res = await fetch("/api/studio/ai-draft", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tables, hint }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    studio.aiWarnings = Array.isArray(data.warnings) ? data.warnings : [];
    studio.aiError = data.error || null;

    const draft = data.draft || {};
    const incoming = [];
    const pushItems = (kind, arr) => {
      for (const raw of arr || []) {
        incoming.push({
          uid: `draft-${studio.aiUidSeq++}`,
          kind,
          status: raw.status || data.status || "DRAFT",
          confidence: raw.confidence,
          rationale: raw.rationale || "",
          warnings: Array.isArray(raw.warnings) ? raw.warnings : [],
          item: deepClone(raw),
        });
      }
    };
    pushItems("object", draft.objects);
    pushItems("relation", draft.relations);
    pushItems("metric", draft.metrics);

    if (incoming.length > 0) {
      studio.aiDrafts = [...studio.aiDrafts, ...incoming];
      showToast(`AI 已生成 ${incoming.length} 条 DRAFT 候选草案，请在右侧逐条审修`);
    } else if (studio.aiError) {
      showToast(`AI 草案生成提示: ${studio.aiError}`, "error");
    } else {
      showToast("AI 未返回新增草案条目，请查看告警或调整提示词", "error");
    }

    const aiBar = $("#studio-ai-bar");
    if (aiBar) aiBar.hidden = true;
    studio.rightView = "drafts";
    if (studio.rightCollapsed) setStudioDrawerCollapsed("right", false);
    renderStudioHeader();
    renderStudioRightPanel();
  } catch (err) {
    studio.aiError = err.message || "AI 草案服务调用失败";
    studio.rightView = "drafts";
    if (studio.rightCollapsed) setStudioDrawerCollapsed("right", false);
    renderStudioHeader();
    renderStudioRightPanel();
    showToast(`AI 生成失败: ${studio.aiError}`, "error");
  } finally {
    studio.runningAiDraft = false;
    if (runBtn) {
      runBtn.disabled = false;
      runBtn.textContent = "生成 DRAFT 草案";
    }
  }
}

function adoptAiDraft(uid, openEditor = false) {
  const idx = studio.aiDrafts.findIndex((d) => d.uid === uid);
  if (idx < 0) return;
  const entry = studio.aiDrafts[idx];
  const { kind, item } = entry;

  let cleaned;
  let listKey;
  if (kind === "object") {
    cleaned = cleanObjectForApi(item);
    listKey = "objects";
  } else if (kind === "relation") {
    cleaned = cleanRelationForApi(item);
    listKey = "relations";
  } else {
    cleaned = cleanMetricForApi(item);
    listKey = "metrics";
  }

  if (!cleaned.name) {
    showToast("该草案缺少名称标识，无法采纳", "error");
    return;
  }

  const list = studio.working[listKey];
  const existingIdx = list.findIndex((x) => x.name === cleaned.name);
  if (existingIdx >= 0) {
    list[existingIdx] = cleaned;
  } else {
    list.push(cleaned);
  }
  studio.adoptedDraftKeys.add(`${kind}:${cleaned.name}`);
  studio.aiDrafts.splice(idx, 1);

  if (kind === "object" && !studio.positions[cleaned.name]) {
    studio.positions[cleaned.name] = {
      x: 70 + ((studio.working.objects.length - 1) % 3) * 230,
      y: 44 + Math.floor((studio.working.objects.length - 1) / 3) * 114,
    };
  }
  if (kind === "metric") studio.metricsCollapsed = false;

  markStudioDirty();
  if (openEditor) {
    selectStudioItem(kind, cleaned.name, { centerCanvas: kind === "object", openInspector: true });
    showToast(`已采纳 ${cleaned.name} 并打开属性检查器`);
  } else {
    studio.selected = { kind, name: cleaned.name };
    renderStudioCanvas();
    renderStudioMetrics();
    renderStudioRightPanel();
    showToast(`已采纳 DRAFT 草案 ${cleaned.name} 到画布（待校验认证）`);
  }
}

function discardAiDraft(uid) {
  studio.aiDrafts = studio.aiDrafts.filter((d) => d.uid !== uid);
  renderStudioHeader();
  renderStudioDrafts();
}

function formatConfidence(c) {
  if (c == null || c === "") return "";
  const num = Number(c);
  if (!Number.isNaN(num)) {
    return num <= 1 ? `${Math.round(num * 100)}%` : `${num}`;
  }
  return String(c);
}

function renderStudioDrafts() {
  const box = $("#studio-view-drafts");
  if (!box) return;

  const errorBanner = studio.aiError
    ? `<div class="studio-val-banner err">AI 草案生成异常：${esc(studio.aiError)}</div>`
    : "";

  const warnsBanner = studio.aiWarnings.length
    ? `<div class="studio-val-banner warn">
         <div>提示与告警 (${studio.aiWarnings.length})：</div>
         <ul class="studio-msg-list warnings">${studio.aiWarnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>
       </div>`
    : "";

  if (!studio.aiDrafts.length) {
    box.innerHTML = `
      ${errorBanner}
      ${warnsBanner}
      <div class="card-box">
        <div style="font-weight:700;margin-bottom:4px;">AI DRAFT 草案审核流</div>
        <p class="muted">暂无待审核的 AI 草案。请在左侧 PG 数仓抽屉勾选 1 张或多张表，点击顶部「✨ AI 生成本体草案」，模型生成的候选对象、关系（含 mapping）与指标将强制以 <code>DRAFT</code> 状态进入此处等待人工审修。</p>
      </div>`;
    return;
  }

  const kindLabelMap = { object: "对象 Object", relation: "关系 Relation", metric: "指标 Metric" };

  const cardsHtml = studio.aiDrafts
    .map((d) => {
      const it = d.item || {};
      const confStr = formatConfidence(d.confidence);
      let summaryHtml = "";
      if (d.kind === "object") {
        summaryHtml = `
          <div><strong>${esc(it.display_name || it.name)}</strong> · <code>${esc(it.name)}</code></div>
          <div class="studio-draft-meta">表: ${esc(it.gold_table || "-")} · PK: ${esc(it.primary_key || "-")} · ${(it.properties || []).length} 属性</div>`;
      } else if (d.kind === "relation") {
        const mapDesc = it.mapping?.source_table
          ? `mapping: ${it.mapping.source_table} (${it.mapping.from_column} → ${it.mapping.to_column})`
          : "未配置 mapping";
        summaryHtml = `
          <div><strong><code>${esc(it.name)}</code></strong> · ${esc(it.from_object)} → ${esc(it.to_object)}</div>
          <div class="studio-draft-meta">${esc(mapDesc)}</div>`;
      } else {
        summaryHtml = `
          <div><strong>${esc(it.display_name || it.name)}</strong> · <code>${esc(it.name)}</code> (${esc(it.unit || "-")})</div>
          <div class="studio-draft-meta">表: ${esc(it.source_table || "-")} · SQL: ${esc(it.sql_expression || "-")}</div>`;
      }

      const itemWarns = (d.warnings || []).length
        ? `<ul class="studio-msg-list warnings">${d.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`
        : "";

      return `
        <div class="studio-draft-card" data-draft-uid="${esc(d.uid)}">
          <div class="studio-draft-head">
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
              <span class="studio-draft-tag">${esc(d.status || "DRAFT")}</span>
              <span class="studio-kind-tag">${esc(kindLabelMap[d.kind] || d.kind)}</span>
            </div>
            ${confStr ? `<span class="studio-conf-tag">置信度 ${esc(confStr)}</span>` : ""}
          </div>
          ${summaryHtml}
          ${d.rationale ? `<div class="studio-rationale"><strong>推理依据：</strong>${esc(d.rationale)}</div>` : ""}
          ${itemWarns}
          <div class="studio-draft-btns">
            <button type="button" class="btn-approve" data-adopt-uid="${esc(d.uid)}" style="padding:4px 9px;font-size:11.5px;">✓ 采纳到画布</button>
            <button type="button" class="btn-small" data-edit-adopt-uid="${esc(d.uid)}">✎ 编辑后采纳</button>
            <button type="button" class="btn-reject" data-discard-uid="${esc(d.uid)}" style="padding:4px 8px;font-size:11.5px;">✕ 丢弃</button>
          </div>
        </div>`;
    })
    .join("");

  box.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
      <span class="muted">待人工审核 <strong>${studio.aiDrafts.length}</strong> 条（采纳后进入画布草稿，仍需校验认证）</span>
      <button type="button" class="btn-small" id="btn-discard-all-drafts">清空全部</button>
    </div>
    ${errorBanner}
    ${warnsBanner}
    ${cardsHtml}`;

  box.querySelectorAll("[data-adopt-uid]").forEach((btn) => {
    btn.addEventListener("click", () => adoptAiDraft(btn.dataset.adoptUid, false));
  });
  box.querySelectorAll("[data-edit-adopt-uid]").forEach((btn) => {
    btn.addEventListener("click", () => adoptAiDraft(btn.dataset.editAdoptUid, true));
  });
  box.querySelectorAll("[data-discard-uid]").forEach((btn) => {
    btn.addEventListener("click", () => discardAiDraft(btn.dataset.discardUid));
  });
  $("#btn-discard-all-drafts")?.addEventListener("click", () => {
    studio.aiDrafts = [];
    renderStudioHeader();
    renderStudioDrafts();
  });
}

/* ---------- Right Panel Sub-View 3: Validate, Diff & Certify ---------- */
function renderUnifiedDiffHtml(diffText) {
  const txt = String(diffText || "").trim();
  if (!txt) {
    return `<div class="muted" style="padding:7px 9px;font-size:11px;">无变更（与当前已认证 YAML 完全一致）</div>`;
  }
  const lines = txt.split("\n");
  const html = lines
    .map((line) => {
      let cls = "diff-line";
      if (line.startsWith("+++") || line.startsWith("---")) cls += " diff-meta";
      else if (line.startsWith("@@")) cls += " diff-hunk";
      else if (line.startsWith("+")) cls += " diff-add";
      else if (line.startsWith("-")) cls += " diff-del";
      return `<span class="${cls}">${esc(line)}</span>`;
    })
    .join("");
  return `<pre class="studio-diff-pre">${html}</pre>`;
}

async function runStudioValidate() {
  studio.runningValidate = true;
  studio.rightView = "validate";
  if (studio.rightCollapsed) setStudioDrawerCollapsed("right", false);
  renderStudioRightPanel();

  try {
    const payload = {
      ...buildStudioCandidatePayload(),
      check_db: Boolean(studio.checkDb),
    };
    const res = await fetch("/api/studio/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    studio.validation = data;
    studio.validationStale = false;
    if (data.valid) {
      showToast("✓ 三重校验通过，可确认认证并写入 YAML");
    } else {
      showToast(`校验发现 ${(data.errors || []).length} 项错误，已阻断写入`, "error");
    }
  } catch (err) {
    studio.validation = {
      valid: false,
      errors: [err.message || "校验接口请求失败"],
      warnings: [],
      diffs: { objects: "", relations: "", metrics: "" },
      summary: null,
    };
    studio.validationStale = false;
    showToast(`校验失败: ${err.message}`, "error");
  } finally {
    studio.runningValidate = false;
    renderStudioHeader();
    renderStudioValidate();
  }
}

async function runStudioCertify() {
  // Hard UI guard: never allow certifying without a fresh valid result
  if (!studio.validation || studio.validation.valid !== true || studio.validationStale) {
    showToast("请先完成最新草稿的三重校验并确保全部通过后再认证", "error");
    return;
  }

  studio.runningCertify = true;
  renderStudioValidate();

  try {
    const payload = {
      ...buildStudioCandidatePayload(),
      check_db: Boolean(studio.checkDb),
      sync_neo4j: Boolean(studio.syncAfterCertify),
      sync_object_names: null,
      sync_relation_names: null,
    };
    const res = await fetch("/api/studio/certify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    studio.lastCertifyResult = data;
    studio.lastSyncResult = data.sync_result || null;
    studio.adoptedDraftKeys.clear();
    studio.validationStale = false;

    const syncFailed = data.certified === true && data.sync_result?.status === "failed";
    if (syncFailed) {
      const errDetail = data.sync_result?.error || "未知错误";
      showToast(
        `YAML 认证已生效并热刷新，但 Neo4j 增量入图失败（${errDetail}），可稍后点击“同步入 Neo4j”重试`,
        "error"
      );
    } else {
      showToast(
        studio.syncAfterCertify
          ? "✓ 认证写入 YAML 并完成无损增量同步入 Neo4j"
          : "✓ 已认证写入 YAML 并热刷新后端运行态"
      );
    }

    // Refresh certified baseline, topbar KPIs/counts, and live Neo4j graph (resetting layout for new types)
    state.positions = {};
    await Promise.allSettled([
      loadStudioOntology({ silent: true, preserveDraft: false }),
      loadOverview(),
      loadGraph(),
    ]);
    studio.rightView = "validate";
    renderStudioRightPanel();
  } catch (err) {
    showToast(`认证写入失败: ${err.message}`, "error");
  } finally {
    studio.runningCertify = false;
    renderStudioHeader();
    renderStudioValidate();
  }
}

async function runStudioSyncNeo4j() {
  if (studio.runningSync) return;
  if (hasStudioUnsavedChanges()) {
    const ok = window.confirm(
      "画布中存在尚未认证写入 YAML 的草稿修改。本次增量同步只会同步服务端已认证的本体配置，是否继续？"
    );
    if (!ok) return;
  }
  studio.runningSync = true;
  const btn = $("#btn-studio-sync-neo4j");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⟳ 同步中...";
  }
  try {
    const res = await fetch("/api/studio/sync-neo4j", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ object_names: null, relation_names: null }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    studio.lastSyncResult = data;
    const objTotal = Object.values(data.synced_objects || {}).reduce((a, b) => a + Number(b || 0), 0);
    const relTotal = Object.values(data.synced_relations || {}).reduce((a, b) => a + Number(b || 0), 0);
    showToast(`⚡ 无损增量同步完成：${objTotal} 个节点、${relTotal} 条关系已 MERGE 入 Neo4j`);

    state.positions = {};
    await Promise.allSettled([loadGraph(), loadOverview()]);
    studio.rightView = "validate";
    renderStudioRightPanel();
  } catch (err) {
    showToast(`增量同步 Neo4j 失败: ${err.message}`, "error");
  } finally {
    studio.runningSync = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⚡ 同步入 Neo4j";
    }
  }
}

function renderSyncResultSummaryHtml(syncRes) {
  if (!syncRes) return "";
  if (syncRes.status === "failed") {
    return `
      <div class="studio-certify-result" style="background:var(--amber-soft);border-color:var(--amber-border);border-left-color:var(--amber);color:#FDE68A;">
        <div><strong>YAML 认证已生效并热刷新，但 Neo4j 增量入图失败</strong></div>
        <div>失败原因：<code>${esc(syncRes.error || "未知错误")}</code></div>
        <div class="muted" style="color:#FDE68A;">无需重复认证，可稍后点击“同步入 Neo4j”重试。</div>
      </div>`;
  }
  const objPairs = Object.entries(syncRes.synced_objects || {})
    .map(([k, v]) => `<code>${esc(k)}:${v}</code>`)
    .join(" ");
  const relPairs = Object.entries(syncRes.synced_relations || {})
    .map(([k, v]) => `<code>${esc(k)}:${v}</code>`)
    .join(" ");
  const skipped = syncRes.skipped_relations_without_mapping || [];
  return `
    <div class="studio-certify-result" style="background:var(--cobalt-soft);border-color:var(--cobalt-border);border-left-color:var(--cobalt);color:#CCFBF1;">
      <div><strong>声明式无损 MERGE 同步结果</strong></div>
      <div>已同步对象节点：${objPairs || "无"}</div>
      <div>已同步关系边：${relPairs || "无"}</div>
      ${skipped.length ? `<div class="muted">跳过未配置 mapping 的关系 (${skipped.length})：${esc(skipped.join(", "))}</div>` : ""}
    </div>`;
}

function renderStudioValidate() {
  const box = $("#studio-view-validate");
  if (!box) return;

  const v = studio.validation;
  const canCertify = Boolean(v && v.valid === true && !studio.validationStale && !studio.runningCertify && !studio.runningValidate);

  let statusBanner = "";
  if (studio.runningValidate) {
    statusBanner = `<div class="studio-val-banner warn">⟳ 正在执行三重校验（Pydantic 交叉引用 + sqlglot + ${studio.checkDb ? "PG 实表实列核验" : "跳过 PG 核验"}）...</div>`;
  } else if (v && studio.validationStale) {
    statusBanner = `<div class="studio-val-banner warn">⚠ 画布存在新的草稿修改，上次校验结果已过期，请重新运行校验后才能认证写入。</div>`;
  } else if (v && v.valid) {
    const s = v.summary || {};
    statusBanner = `<div class="studio-val-banner ok">✓ 三重校验全部通过（对象 ${s.objects_count ?? studio.working.objects.length} · 关系 ${s.relations_count ?? studio.working.relations.length} · 指标 ${s.metrics_count ?? studio.working.metrics.length}），已解锁认证写入按钮。</div>`;
  } else if (v && !v.valid) {
    statusBanner = `<div class="studio-val-banner err">✕ 校验未通过（发现 ${(v.errors || []).length} 项错误），认证写入按钮已锁定。</div>`;
  } else {
    statusBanner = `<div class="card-box muted">点击下方「✓ 运行三重校验并生成 Diff」检查对象/关系交叉引用、指标 SQL 合法性与数仓映射，全绿后即可人工确认写入 YAML。</div>`;
  }

  const errorsHtml =
    v?.errors?.length
      ? `<div class="studio-sec-box" style="border-color:var(--crimson-border);background:var(--crimson-soft);">
           <div class="studio-sec-head" style="color:#FCA5A5;"><span>阻断错误 (${v.errors.length})</span></div>
           <ul class="studio-msg-list errors">${v.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
         </div>`
      : "";

  const warningsHtml =
    v?.warnings?.length
      ? `<div class="studio-sec-box" style="border-color:var(--amber-border);background:var(--amber-soft);">
           <div class="studio-sec-head" style="color:#FDE68A;"><span>告警提示 (${v.warnings.length})</span></div>
           <ul class="studio-msg-list warnings">${v.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>
         </div>`
      : "";

  const diffs = v?.diffs || {};
  const diffsHtml = v
    ? [
        { key: "objects", file: "ontology/objects.yaml" },
        { key: "relations", file: "ontology/relations.yaml" },
        { key: "metrics", file: "ontology/metrics.yaml" },
      ]
        .map(({ key, file }) => {
          const text = diffs[key] || "";
          const changed = Boolean(String(text).trim());
          return `
            <div class="studio-diff-block">
              <div class="studio-diff-head">
                <span>${esc(file)}</span>
                <span class="kpi-badge ${changed ? "badge-amber" : "badge-green"}">${changed ? "有变更" : "无变更"}</span>
              </div>
              ${renderUnifiedDiffHtml(text)}
            </div>`;
        })
        .join("")
    : "";

  const certifyResHtml = studio.lastCertifyResult
    ? `<div class="studio-certify-result">
         <div><strong>✓ 最近一次认证落盘成功</strong></div>
         <div>备份目录：<code>${esc(studio.lastCertifyResult.backup_dir || "-")}</code></div>
         <div>写入文件：${(studio.lastCertifyResult.written_files || []).map((f) => `<code>${esc(f)}</code>`).join(" ")}</div>
         <div>生效统计：${esc(studio.lastCertifyResult.ontology_counts?.objects ?? "-")} 对象 · ${esc(studio.lastCertifyResult.ontology_counts?.relations ?? "-")} 关系 · ${esc(studio.lastCertifyResult.ontology_counts?.metrics ?? "-")} 指标</div>
       </div>`
    : "";

  box.innerHTML = `
    <div class="studio-check-row">
      <label class="studio-check-label">
        <input type="checkbox" id="studio-check-db" ${studio.checkDb ? "checked" : ""} />
        <span>核验 PG 真实表/列存在性 (<code>check_db</code>)</span>
      </label>
      <label class="studio-check-label">
        <input type="checkbox" id="studio-sync-after-certify" ${studio.syncAfterCertify ? "checked" : ""} />
        <span>认证后同步增量入 Neo4j (<code>sync_neo4j</code>)</span>
      </label>
      <div style="display:flex;gap:6px;margin-top:3px;">
        <button type="button" id="btn-studio-run-validate" class="btn-primary studio-btn-sm" style="flex:1;" ${studio.runningValidate ? "disabled" : ""}>
          ${studio.runningValidate ? "⟳ 校验中..." : "✓ 运行三重校验并生成 Diff"}
        </button>
      </div>
    </div>

    ${statusBanner}
    ${errorsHtml}
    ${warningsHtml}

    <button type="button" id="btn-studio-certify" class="studio-certify-btn" ${canCertify ? "" : "disabled"}>
      ${studio.runningCertify ? "⟳ 正在备份并原子写入 YAML..." : "✓ 确认认证并写入 YAML"}
    </button>

    ${certifyResHtml}
    ${renderSyncResultSummaryHtml(studio.lastSyncResult)}
    ${diffsHtml}`;

  $("#studio-check-db").addEventListener("change", (ev) => {
    studio.checkDb = ev.target.checked;
    if (studio.validation) studio.validationStale = true;
    renderStudioHeader();
    renderStudioValidate();
  });
  $("#studio-sync-after-certify").addEventListener("change", (ev) => {
    studio.syncAfterCertify = ev.target.checked;
  });
  $("#btn-studio-run-validate").addEventListener("click", runStudioValidate);
  $("#btn-studio-certify").addEventListener("click", runStudioCertify);
}

/* ---------- Studio Viewport Auto-Fit ---------- */
function fitStudioCanvasView() {
  const stage = $("#studio-svg-stage");
  const objs = studio.working.objects || [];
  if (!stage || stage.clientWidth === 0 || stage.clientHeight === 0 || !objs.length) {
    studio.view = { x: 20, y: 18, scale: 0.9 };
    return;
  }
  computeStudioLayout(false);
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const o of objs) {
    const p = studio.positions[o.name];
    if (!p) continue;
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + STUDIO_CARD_W);
    maxY = Math.max(maxY, p.y + STUDIO_CARD_H);
  }
  if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {
    studio.view = { x: 20, y: 18, scale: 0.9 };
    return;
  }
  const padX = 28;
  const padY = 34;
  const contentW = Math.max(maxX - minX, 1);
  const contentH = Math.max(maxY - minY, 1);
  const stageW = stage.clientWidth;
  const stageH = stage.clientHeight;
  const scaleX = (stageW - padX * 2) / contentW;
  const scaleY = (stageH - padY * 2) / contentH;
  const scale = Math.min(Math.max(Math.min(scaleX, scaleY), 0.45), 1.0);
  const x = (stageW - contentW * scale) / 2 - minX * scale;
  const y = Math.max(16, (stageH - contentH * scale) / 2 - minY * scale);
  studio.view = { x, y, scale };
}

/* ---------- Runtime Split Pane & Collapsible Chat ---------- */
function applyRuntimeSplitLayout({ refreshGraph = false } = {}) {
  const ws = $("#workspace-runtime");
  const paneChat = $("#pane-chat");
  if (!ws || !paneChat) return;

  ws.classList.toggle("chat-collapsed", state.chatCollapsed);
  paneChat.classList.toggle("is-collapsed", state.chatCollapsed);

  if (!state.chatCollapsed) {
    const cs = window.getComputedStyle(ws);
    const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    const availW = ws.clientWidth - padX - LAYOUT_DEFAULTS.splitHandlePx;
    if (availW > LAYOUT_DEFAULTS.runtimeChatMinPx + LAYOUT_DEFAULTS.runtimeRightMinPx) {
      const maxChatPx = availW - LAYOUT_DEFAULTS.runtimeRightMinPx;
      const desiredPx = (state.chatWidthPct / 100) * availW;
      const clampedPx = Math.round(Math.min(Math.max(desiredPx, LAYOUT_DEFAULTS.runtimeChatMinPx), maxChatPx));
      paneChat.style.width = `${clampedPx}px`;
    } else if (availW > 0) {
      paneChat.style.width = `${Math.max(LAYOUT_DEFAULTS.runtimeChatMinPx, Math.round(availW * 0.4))}px`;
    } else {
      paneChat.style.width = `${state.chatWidthPct}%`;
    }
  } else {
    paneChat.style.width = "";
  }

  if (refreshGraph) {
    requestAnimationFrame(() => refreshRuntimeGraphViewport());
  }
}

function setChatCollapsed(collapsed) {
  state.chatCollapsed = Boolean(collapsed);
  applyRuntimeSplitLayout({ refreshGraph: true });
}

function setupRuntimeSplitters() {
  $("#btn-collapse-chat")?.addEventListener("click", () => setChatCollapsed(true));
  $("#btn-expand-chat")?.addEventListener("click", () => setChatCollapsed(false));

  const handle = $("#runtime-split-handle");
  const ws = $("#workspace-runtime");
  const paneChat = $("#pane-chat");
  if (!handle || !ws || !paneChat) return;

  let dragging = false;

  handle.addEventListener("mousedown", (ev) => {
    if (state.chatCollapsed) return;
    ev.preventDefault();
    dragging = true;
    handle.classList.add("is-dragging");
    document.body.classList.add("is-resizing");
  });

  window.addEventListener("mousemove", (ev) => {
    if (!dragging) return;
    const rect = ws.getBoundingClientRect();
    const cs = window.getComputedStyle(ws);
    const padLeft = parseFloat(cs.paddingLeft) || 0;
    const padRight = parseFloat(cs.paddingRight) || 0;
    const availW = rect.width - padLeft - padRight - LAYOUT_DEFAULTS.splitHandlePx;
    if (availW <= 0) return;
    const maxChatPx = Math.max(LAYOUT_DEFAULTS.runtimeChatMinPx, availW - LAYOUT_DEFAULTS.runtimeRightMinPx);
    const rawPx = ev.clientX - rect.left - padLeft;
    const clampedPx = Math.min(Math.max(rawPx, LAYOUT_DEFAULTS.runtimeChatMinPx), maxChatPx);
    state.chatWidthPct = Number(((clampedPx / availW) * 100).toFixed(2));
    paneChat.style.width = `${Math.round(clampedPx)}px`;
  });

  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("is-dragging");
    document.body.classList.remove("is-resizing");
    writeStoredNumber(STORAGE_KEYS.runtimeChatPct, state.chatWidthPct);
    requestAnimationFrame(() => refreshRuntimeGraphViewport());
  });

  handle.addEventListener("dblclick", () => {
    state.chatWidthPct = LAYOUT_DEFAULTS.runtimeChatPct;
    writeStoredNumber(STORAGE_KEYS.runtimeChatPct, state.chatWidthPct);
    applyRuntimeSplitLayout({ refreshGraph: true });
    showToast(`已复位问答栏默认宽度 (${LAYOUT_DEFAULTS.runtimeChatPct}%)`);
  });
}

/* ---------- Studio 3-Pane IDE Splitters & Collapsible Drawers ---------- */
function applyStudioSplitLayout({ rerenderCanvas = false } = {}) {
  const wb = $("#studio-workbench");
  const leftEl = $("#studio-schema-drawer");
  const rightEl = $("#studio-right");
  if (!wb || !leftEl || !rightEl) return;

  wb.classList.toggle("left-collapsed", studio.schemaCollapsed);
  wb.classList.toggle("right-collapsed", studio.rightCollapsed);

  $("#btn-studio-toggle-left")?.classList.toggle("active", !studio.schemaCollapsed);
  $("#btn-studio-toggle-right")?.classList.toggle("active", !studio.rightCollapsed);

  const wbW = wb.clientWidth;
  const handlesW =
    (studio.schemaCollapsed ? 0 : LAYOUT_DEFAULTS.splitHandlePx) +
    (studio.rightCollapsed ? 0 : LAYOUT_DEFAULTS.splitHandlePx);

  let leftPx = Math.max(LAYOUT_DEFAULTS.studioLeftMinPx, studio.leftWidthPx);
  let rightPx = Math.max(LAYOUT_DEFAULTS.studioRightMinPx, studio.rightWidthPx);

  if (wbW > 0) {
    if (!studio.schemaCollapsed && !studio.rightCollapsed) {
      const maxLeft = Math.max(
        LAYOUT_DEFAULTS.studioLeftMinPx,
        wbW - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx - LAYOUT_DEFAULTS.studioRightMinPx
      );
      leftPx = Math.min(leftPx, maxLeft);
      const maxRight = Math.max(
        LAYOUT_DEFAULTS.studioRightMinPx,
        wbW - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx - leftPx
      );
      rightPx = Math.min(rightPx, maxRight);
    } else if (!studio.schemaCollapsed) {
      const maxLeft = Math.max(
        LAYOUT_DEFAULTS.studioLeftMinPx,
        wbW - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx
      );
      leftPx = Math.min(leftPx, maxLeft);
    } else if (!studio.rightCollapsed) {
      const maxRight = Math.max(
        LAYOUT_DEFAULTS.studioRightMinPx,
        wbW - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx
      );
      rightPx = Math.min(rightPx, maxRight);
    }
  }

  leftEl.style.width = `${Math.round(leftPx)}px`;
  rightEl.style.width = `${Math.round(rightPx)}px`;

  if (rerenderCanvas) {
    requestAnimationFrame(() => renderStudioCanvas());
  }
}

function setStudioDrawerCollapsed(side, collapsed) {
  if (side === "left") studio.schemaCollapsed = Boolean(collapsed);
  else if (side === "right") studio.rightCollapsed = Boolean(collapsed);
  applyStudioSplitLayout({ rerenderCanvas: true });
}

function setupStudioSplitters() {
  const wb = $("#studio-workbench");
  const leftEl = $("#studio-schema-drawer");
  const rightEl = $("#studio-right");
  const leftHandle = $("#studio-split-left");
  const rightHandle = $("#studio-split-right");

  $("#btn-studio-toggle-left")?.addEventListener("click", () => {
    setStudioDrawerCollapsed("left", !studio.schemaCollapsed);
  });
  $("#btn-studio-collapse-left-head")?.addEventListener("click", () => {
    setStudioDrawerCollapsed("left", true);
  });
  $("#btn-studio-toggle-right")?.addEventListener("click", () => {
    setStudioDrawerCollapsed("right", !studio.rightCollapsed);
  });
  $("#btn-studio-collapse-right-head")?.addEventListener("click", () => {
    setStudioDrawerCollapsed("right", true);
  });

  if (!wb || !leftEl || !rightEl) return;

  let activeDrag = null; // "left" | "right" | null

  leftHandle?.addEventListener("mousedown", (ev) => {
    if (studio.schemaCollapsed) return;
    ev.preventDefault();
    activeDrag = "left";
    leftHandle.classList.add("is-dragging");
    document.body.classList.add("is-resizing");
  });

  rightHandle?.addEventListener("mousedown", (ev) => {
    if (studio.rightCollapsed) return;
    ev.preventDefault();
    activeDrag = "right";
    rightHandle.classList.add("is-dragging");
    document.body.classList.add("is-resizing");
  });

  window.addEventListener("mousemove", (ev) => {
    if (!activeDrag) return;
    const rect = wb.getBoundingClientRect();
    const handlesW =
      (studio.schemaCollapsed ? 0 : LAYOUT_DEFAULTS.splitHandlePx) +
      (studio.rightCollapsed ? 0 : LAYOUT_DEFAULTS.splitHandlePx);

    if (activeDrag === "left") {
      const rightW = studio.rightCollapsed ? 0 : rightEl.getBoundingClientRect().width;
      const maxLeft = Math.max(
        LAYOUT_DEFAULTS.studioLeftMinPx,
        rect.width - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx - rightW
      );
      const rawLeft = ev.clientX - rect.left;
      const clampedLeft = Math.round(Math.min(Math.max(rawLeft, LAYOUT_DEFAULTS.studioLeftMinPx), maxLeft));
      studio.leftWidthPx = clampedLeft;
      leftEl.style.width = `${clampedLeft}px`;
    } else if (activeDrag === "right") {
      const leftW = studio.schemaCollapsed ? 0 : leftEl.getBoundingClientRect().width;
      const maxRight = Math.max(
        LAYOUT_DEFAULTS.studioRightMinPx,
        rect.width - handlesW - LAYOUT_DEFAULTS.studioCenterMinPx - leftW
      );
      const rawRight = rect.right - ev.clientX;
      const clampedRight = Math.round(Math.min(Math.max(rawRight, LAYOUT_DEFAULTS.studioRightMinPx), maxRight));
      studio.rightWidthPx = clampedRight;
      rightEl.style.width = `${clampedRight}px`;
    }
  });

  window.addEventListener("mouseup", () => {
    if (!activeDrag) return;
    const finished = activeDrag;
    activeDrag = null;
    leftHandle?.classList.remove("is-dragging");
    rightHandle?.classList.remove("is-dragging");
    document.body.classList.remove("is-resizing");
    if (finished === "left") {
      writeStoredNumber(STORAGE_KEYS.studioLeftPx, studio.leftWidthPx);
    } else if (finished === "right") {
      writeStoredNumber(STORAGE_KEYS.studioRightPx, studio.rightWidthPx);
    }
    requestAnimationFrame(() => renderStudioCanvas());
  });

  leftHandle?.addEventListener("dblclick", () => {
    studio.leftWidthPx = LAYOUT_DEFAULTS.studioLeftPx;
    writeStoredNumber(STORAGE_KEYS.studioLeftPx, studio.leftWidthPx);
    applyStudioSplitLayout({ rerenderCanvas: true });
    showToast(`已复位左侧数仓抽屉默认宽度 (${LAYOUT_DEFAULTS.studioLeftPx}px)`);
  });

  rightHandle?.addEventListener("dblclick", () => {
    studio.rightWidthPx = LAYOUT_DEFAULTS.studioRightPx;
    writeStoredNumber(STORAGE_KEYS.studioRightPx, studio.rightWidthPx);
    applyStudioSplitLayout({ rerenderCanvas: true });
    showToast(`已复位右侧检查器默认宽度 (${LAYOUT_DEFAULTS.studioRightPx}px)`);
  });
}

/* ---------- Studio Wiring ---------- */
function setupStudio() {
  setupStudioCanvasInteraction();
  setupStudioSplitters();

  $("#btn-studio-refresh-schema")?.addEventListener("click", () => loadStudioSchema({ silent: false }));

  $("#btn-studio-ai-draft")?.addEventListener("click", () => {
    const bar = $("#studio-ai-bar");
    if (!bar) return;
    bar.hidden = !bar.hidden;
    renderStudioHeader();
    if (!bar.hidden) $("#studio-ai-hint")?.focus();
  });
  $("#btn-studio-ai-cancel")?.addEventListener("click", () => {
    const bar = $("#studio-ai-bar");
    if (bar) bar.hidden = true;
  });
  $("#btn-studio-ai-run")?.addEventListener("click", runStudioAiDraft);
  $("#studio-ai-hint")?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      runStudioAiDraft();
    }
  });

  $("#btn-studio-new-obj")?.addEventListener("click", createNewStudioObject);
  $("#btn-studio-new-rel")?.addEventListener("click", createNewStudioRelation);
  $("#btn-studio-new-metric")?.addEventListener("click", createNewStudioMetric);
  $("#btn-studio-metrics-add")?.addEventListener("click", createNewStudioMetric);
  $("#btn-studio-validate")?.addEventListener("click", runStudioValidate);
  $("#btn-studio-sync-neo4j")?.addEventListener("click", runStudioSyncNeo4j);

  $("#btn-studio-auto-layout")?.addEventListener("click", () => {
    computeStudioLayout(true);
    fitStudioCanvasView();
    renderStudioCanvas();
  });

  $("#btn-studio-reset-view")?.addEventListener("click", () => {
    fitStudioCanvasView();
    renderStudioCanvas();
  });

  $("#btn-studio-metrics-toggle")?.addEventListener("click", () => {
    studio.metricsCollapsed = !studio.metricsCollapsed;
    renderStudioMetrics();
  });

  $("#studio-schema-search")?.addEventListener("input", (ev) => {
    studio.schemaSearch = ev.target.value;
    renderStudioSchema();
  });

  $$(".studio-subtab").forEach((btn) => {
    btn.addEventListener("click", () => switchStudioRightView(btn.dataset.studioView));
  });
}

async function ensureStudioLoaded() {
  if (studio.initialized) {
    renderStudioCanvas();
    return;
  }
  studio.initialized = true;
  const tasks = [];
  if (!studio.certified.objects.length) {
    tasks.push(loadStudioOntology({ silent: true, preserveDraft: hasStudioUnsavedChanges() }));
  }
  if (!studio.schema.tables.length) {
    tasks.push(loadStudioSchema({ silent: true }));
  }
  if (tasks.length) await Promise.all(tasks);
  if (!studio.canvasAutoFitted) {
    fitStudioCanvasView();
    studio.canvasAutoFitted = true;
  }
  renderStudioAll();
}

function switchWorkspace(wsName) {
  const target = wsName === "studio" ? "studio" : wsName === "warroom" ? "warroom" : "runtime";
  state.activeWorkspace = target;

  $$(".primary-nav-btn").forEach((btn) => {
    const active = btn.dataset.workspace === target;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });

  $("#workspace-warroom")?.classList.toggle("active", target === "warroom");
  $("#workspace-runtime")?.classList.toggle("active", target === "runtime");
  $("#tab-studio")?.classList.toggle("active", target === "studio");

  if (target === "warroom") {
    window.WarRoomUI?.ensureLoaded();
  } else if (target === "studio") {
    requestAnimationFrame(() => {
      applyStudioSplitLayout({ rerenderCanvas: false });
      ensureStudioLoaded().then(() => {
        if (!studio.canvasAutoFitted) {
          fitStudioCanvasView();
          studio.canvasAutoFitted = true;
        }
        renderStudioCanvas();
        if (studio.rightView === "evolution") {
          window.StudioV2UI?.renderEvolutionTab(studio);
        }
      });
    });
  } else {
    requestAnimationFrame(() => {
      applyRuntimeSplitLayout({ refreshGraph: true });
    });
  }
}

function switchTab(tabName) {
  if (tabName === "studio") {
    switchWorkspace("studio");
    return;
  }
  state.activeTab = tabName;
  if (state.activeWorkspace !== "runtime") {
    switchWorkspace("runtime");
  }
  $$("#pane-right .tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  $$("#pane-right .tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
  if (tabName === "graph") {
    requestAnimationFrame(() => refreshRuntimeGraphViewport());
  }
}

/* ============================================================
 * Bootstrap
 * ============================================================ */
async function init() {
  $$(".primary-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchWorkspace(btn.dataset.workspace));
  });

  $$(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mode = btn.dataset.mode;
      $$(".mode-btn").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  $$("#pane-right .tab-btn").forEach((btn) => {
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
    const tasks = [loadOverview(), loadGraph(), loadStream(), loadActions(), loadEvals(), loadTraces()];
    if (studio.initialized) {
      tasks.push(loadStudioSchema({ silent: true }));
      if (!hasStudioUnsavedChanges()) tasks.push(loadStudioOntology({ silent: true }));
    }
    Promise.all(tasks);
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

  let resizeRaf = null;
  window.addEventListener("resize", () => {
    if (resizeRaf) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => {
      if (state.activeWorkspace === "runtime") {
        applyRuntimeSplitLayout({ refreshGraph: true });
      } else {
        applyStudioSplitLayout({ rerenderCanvas: true });
      }
    });
  });

  setupGraphInteraction();
  setupRuntimeSplitters();
  setupStudio();
  applyRuntimeSplitLayout({ refreshGraph: false });

  await Promise.all([
    loadOverview(),
    loadGraph(),
    loadStream(),
    loadActions(),
    loadEvals(),
    loadTraces(),
    loadStudioOntology({ silent: true }),
  ]);

  // Deep-link support from /intro landing page (/?ws=warroom|runtime|studio&tab=actions|stream|...)
  const params = new URLSearchParams(window.location.search);
  const wsParam = params.get("ws");
  const tabParam = params.get("tab");
  if (wsParam && ["warroom", "runtime", "studio"].includes(wsParam)) {
    switchWorkspace(wsParam);
  }
  if (tabParam && ["graph", "actions", "stream", "evals", "traces"].includes(tabParam)) {
    switchTab(tabParam);
  }
}

window.addEventListener("DOMContentLoaded", init);
