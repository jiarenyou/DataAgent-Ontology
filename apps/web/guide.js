/* DataAgent-Ontology v2.0 · Zero-Build 3-Column Guide Renderer (/guide)
 * Fetches docs/guide/*.md via /api/guide/docs and renders rich industrial documentation
 * with :::try workbench action cards, :::tech open-source cards, and :::callout blocks.
 */

(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const state = {
    docs: [],
    currentSlug: null,
    tocObserver: null,
  };

  let toastTimer = null;
  function showToast(msg) {
    const el = $("#guide-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function slugifyHeading(text, idx) {
    const clean = String(text || "")
      .replace(/[`*_~]/g, "")
      .trim()
      .toLowerCase();
    const slug = clean.replace(/[^\w\u4e00-\u9fff-]+/g, "-").replace(/^-+|-+$/g, "");
    return slug || `sec-${idx}`;
  }

  function parseDirectiveAttrs(rawAttr) {
    const attrs = {};
    const re = /([a-zA-Z0-9_-]+)="([^"]*)"/g;
    let m;
    while ((m = re.exec(rawAttr || "")) !== null) {
      attrs[m[1]] = m[2];
    }
    return attrs;
  }

  /* ------------------------------------------------------------
   * Inline Markdown Formatting (code, bold, italic, links)
   * ------------------------------------------------------------ */
  function renderInline(text) {
    const codeSlots = [];
    let work = escapeHtml(text).replace(/`([^`]+)`/g, (_, code) => {
      const idx = codeSlots.length;
      codeSlots.push(`<code>${code}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });

    work = work.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, href) => {
      const safeHref = href.trim();
      const isExternal = /^https?:\/\//i.test(safeHref);
      if (isExternal) {
        return `<a href="${safeHref}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
      }
      return `<a href="${safeHref}">${label}</a>`;
    });

    work = work.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    work = work.replace(/\*([^*]+)\*/g, "<em>$1</em>");

    work = work.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeSlots[Number(idx)] || "");
    return work;
  }

  /* ------------------------------------------------------------
   * Directive Block Renderers (:::try, :::tech, :::callout)
   * ------------------------------------------------------------ */
  function renderDirective(kind, attrs, bodyLines) {
    const bodyText = bodyLines.join("\n").trim();

    if (kind === "try") {
      const label = escapeHtml(attrs.label || "去工作台实操 →");
      const href = escapeHtml(attrs.href || "/?ws=warroom");
      return `
        <div class="try-card">
          <div class="try-card-body">
            <div class="try-card-kicker">HANDS-ON · 立刻实操</div>
            <div class="try-card-text">${renderInline(bodyText)}</div>
          </div>
          <a class="gbtn gbtn-teal" href="${href}">${label}</a>
        </div>
      `;
    }

    if (kind === "tech") {
      const name = escapeHtml(attrs.name || "核心技术组件");
      const role = escapeHtml(attrs.role || "");
      const url = (attrs.url || "").trim();
      const repo = (attrs.repo || "").trim();
      const files = (attrs.files || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      const linksHtml = [
        url ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">官方文档 ↗</a>` : "",
        repo ? `<a href="${escapeHtml(repo)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>` : "",
      ]
        .filter(Boolean)
        .join("");

      const filesHtml = files.length
        ? `<div class="tech-files">
             <span class="tech-files-label">本仓库落点:</span>
             ${files.map((f) => `<span class="tech-file-chip">${escapeHtml(f)}</span>`).join("")}
           </div>`
        : "";

      return `
        <div class="tech-card">
          <div class="tech-card-head">
            <div class="tech-card-title">
              <span class="tech-name">${name}</span>
              ${role ? `<span class="tech-role">${role}</span>` : ""}
            </div>
            ${linksHtml ? `<div class="tech-links">${linksHtml}</div>` : ""}
          </div>
          ${bodyText ? `<div class="tech-desc">${renderInline(bodyText)}</div>` : ""}
          ${filesHtml}
        </div>
      `;
    }

    // Default: callout
    const isWarn = (attrs.type || "").toLowerCase() === "warn";
    const title = escapeHtml(attrs.title || (isWarn ? "架构权衡提示" : "实用提示"));
    return `
      <div class="callout-card ${isWarn ? "is-warn" : ""}">
        <div class="callout-title">${title}</div>
        <div class="callout-body">${renderInline(bodyText)}</div>
      </div>
    `;
  }

  /* ------------------------------------------------------------
   * Block-Level Markdown Parser
   * ------------------------------------------------------------ */
  function renderMarkdown(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    const seenIds = {};
    let headingIdx = 0;
    let i = 0;

    function nextAnchor(rawTitle) {
      headingIdx += 1;
      const plain = rawTitle.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").trim();
      const base = slugifyHeading(plain, headingIdx);
      const cnt = seenIds[base] || 0;
      seenIds[base] = cnt + 1;
      return cnt === 0 ? base : `${base}-${cnt + 1}`;
    }

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i += 1;
        continue;
      }

      // 1. Custom directive :::try / :::tech / :::callout
      const dirMatch = trimmed.match(/^:::(try|tech|callout)(?:\{(.*)\})?\s*$/);
      if (dirMatch) {
        const kind = dirMatch[1];
        const attrs = parseDirectiveAttrs(dirMatch[2] || "");
        const bodyLines = [];
        i += 1;
        while (i < lines.length && lines[i].trim() !== ":::") {
          bodyLines.push(lines[i]);
          i += 1;
        }
        i += 1; // skip closing :::
        out.push(renderDirective(kind, attrs, bodyLines));
        continue;
      }

      // 2. Fenced Code Block
      const fenceMatch = trimmed.match(/^```([a-zA-Z0-9_-]*)\s*$/);
      if (fenceMatch) {
        const lang = fenceMatch[1] || "text";
        const codeLines = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i += 1;
        }
        i += 1;
        const rawCode = codeLines.join("\n");
        const encoded = encodeURIComponent(rawCode);
        out.push(`
          <div class="code-block-wrap">
            <div class="code-block-head">
              <span>${escapeHtml(lang)}</span>
              <button type="button" class="code-copy-btn" data-copy-code="${encoded}">复制</button>
            </div>
            <pre><code>${escapeHtml(rawCode)}</code></pre>
          </div>
        `);
        continue;
      }

      // 3. Horizontal Rule
      if (/^---+$/.test(trimmed)) {
        out.push("<hr />");
        i += 1;
        continue;
      }

      // 4. Headings (h1, h2, h3)
      const hMatch = trimmed.match(/^(#{1,3})\s+(.+?)\s*$/);
      if (hMatch) {
        const level = hMatch[1].length;
        const text = hMatch[2];
        if (level === 1) {
          out.push(`<h1>${renderInline(text)}</h1>`);
        } else {
          const anchor = nextAnchor(text);
          out.push(`<h${level} id="${escapeHtml(anchor)}">${renderInline(text)}</h${level}>`);
        }
        i += 1;
        continue;
      }

      // 5. Tables
      if (
        trimmed.startsWith("|") &&
        i + 1 < lines.length &&
        /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])
      ) {
        const splitRow = (row) =>
          row
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => c.trim());

        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          rows.push(splitRow(lines[i]));
          i += 1;
        }
        const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h)}</th>`).join("")}</tr></thead>`;
        const tbody = `<tbody>${rows
          .map((r) => `<tr>${r.map((c) => `<td>${renderInline(c)}</td>`).join("")}</tr>`)
          .join("")}</tbody>`;
        out.push(`<div class="table-wrap"><table>${thead}${tbody}</table></div>`);
        continue;
      }

      // 6. Blockquote
      if (trimmed.startsWith(">")) {
        const qLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i += 1;
        }
        out.push(`<blockquote><p>${renderInline(qLines.join(" "))}</p></blockquote>`);
        continue;
      }

      // 7. Unordered / Ordered Lists (with indented sub-items preserved cleanly)
      if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
        const isOrdered = /^\d+\.\s+/.test(trimmed);
        const tag = isOrdered ? "ol" : "ul";
        const items = [];
        while (i < lines.length) {
          const cur = lines[i];
          const t = cur.trim();
          if (!t) {
            i += 1;
            break;
          }
          if (isOrdered && /^\d+\.\s+/.test(t)) {
            items.push(t.replace(/^\d+\.\s+/, ""));
            i += 1;
          } else if (!isOrdered && /^[-*]\s+/.test(t)) {
            items.push(t.replace(/^[-*]\s+/, ""));
            i += 1;
          } else if (/^\s{2,}/.test(cur) && items.length) {
            const sub = t.replace(/^[-*]\s+/, "");
            items[items.length - 1] += `<br />${sub}`;
            i += 1;
          } else {
            break;
          }
        }
        out.push(`<${tag}>${items.map((it) => `<li>${renderInline(it)}</li>`).join("")}</${tag}>`);
        continue;
      }

      // 8. Paragraph
      const pLines = [];
      while (i < lines.length) {
        const cur = lines[i].trim();
        if (
          !cur ||
          cur.startsWith("#") ||
          cur.startsWith("```") ||
          cur.startsWith(":::") ||
          cur.startsWith(">") ||
          cur.startsWith("|") ||
          /^---+$/.test(cur) ||
          /^[-*]\s+/.test(cur) ||
          /^\d+\.\s+/.test(cur)
        ) {
          break;
        }
        pLines.push(cur);
        i += 1;
      }
      out.push(`<p>${renderInline(pLines.join(" "))}</p>`);
    }

    return out.join("\n");
  }

  /* ------------------------------------------------------------
   * Sidebar Tree, TOC Scroll-Spy & Document Navigation
   * ------------------------------------------------------------ */
  function renderNavTree() {
    const container = $("#guide-nav-tree");
    if (!container) return;

    const groups = new Map();
    state.docs.forEach((doc) => {
      if (!groups.has(doc.group)) groups.set(doc.group, []);
      groups.get(doc.group).push(doc);
    });

    const html = [];
    groups.forEach((docs, groupName) => {
      html.push(`<div class="nav-group"><div class="nav-group-title">${escapeHtml(groupName)}</div>`);
      docs.forEach((doc) => {
        const active = doc.slug === state.currentSlug ? "active" : "";
        const num = String(doc.order).padStart(2, "0");
        html.push(`
          <a class="nav-item ${active}" href="/guide?doc=${encodeURIComponent(doc.slug)}" data-doc-slug="${escapeHtml(doc.slug)}">
            <span class="nav-item-num">${num}</span>
            <span>${escapeHtml(doc.title)}</span>
          </a>
        `);
      });
      html.push("</div>");
    });

    container.innerHTML = html.join("");

    $$("[data-doc-slug]", container).forEach((link) => {
      link.addEventListener("click", (ev) => {
        ev.preventDefault();
        closeMobileSidebar();
        loadDoc(link.dataset.docSlug, { pushState: true });
      });
    });
  }

  function renderToc(toc) {
    const tocEl = $("#guide-toc");
    if (!tocEl) return;

    if (!toc || !toc.length) {
      tocEl.innerHTML = `<span class="muted" style="font-size:12px;padding-left:12px;">当前页无子标题</span>`;
      return;
    }

    tocEl.innerHTML = toc
      .map(
        (item) =>
          `<a class="toc-link level-${item.level}" href="#${escapeHtml(item.id)}" data-toc-id="${escapeHtml(item.id)}">${escapeHtml(item.title)}</a>`
      )
      .join("");

    if (state.tocObserver) {
      state.tocObserver.disconnect();
      state.tocObserver = null;
    }

    const headings = toc.map((t) => document.getElementById(t.id)).filter(Boolean);
    if ("IntersectionObserver" in window && headings.length) {
      state.tocObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              const id = entry.target.id;
              $$(".toc-link", tocEl).forEach((a) =>
                a.classList.toggle("active", a.dataset.tocId === id)
              );
            }
          });
        },
        { rootMargin: "-76px 0px -70% 0px", threshold: 0 }
      );
      headings.forEach((h) => state.tocObserver.observe(h));
    }
  }

  function bindArticleInteractions() {
    // Copy buttons
    $$("[data-copy-code]", $("#guide-content")).forEach((btn) => {
      btn.addEventListener("click", async () => {
        const text = decodeURIComponent(btn.dataset.copyCode || "");
        try {
          await navigator.clipboard.writeText(text);
          showToast("代码已复制到剪贴板");
        } catch {
          showToast("复制失败，请手动选中复制");
        }
      });
    });

    // Intercept internal /guide?doc=... links for smooth client transitions
    $$('a[href^="/guide?doc="]', $("#guide-content")).forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        const url = new URL(a.href, window.location.origin);
        const slug = url.searchParams.get("doc");
        if (slug) loadDoc(slug, { pushState: true, hash: url.hash });
      });
    });
  }

  function renderPager(prev, next) {
    const pager = $("#doc-pager");
    if (!pager) return;
    const prevHtml = prev
      ? `<a class="pager-card" href="/guide?doc=${encodeURIComponent(prev.slug)}" data-pager-slug="${escapeHtml(prev.slug)}">
           <span class="pager-label">← 上一篇</span>
           <span class="pager-title">${escapeHtml(prev.title)}</span>
         </a>`
      : `<div></div>`;
    const nextHtml = next
      ? `<a class="pager-card is-next" href="/guide?doc=${encodeURIComponent(next.slug)}" data-pager-slug="${escapeHtml(next.slug)}">
           <span class="pager-label">下一篇 →</span>
           <span class="pager-title">${escapeHtml(next.title)}</span>
         </a>`
      : `<div></div>`;

    pager.innerHTML = prevHtml + nextHtml;

    $$("[data-pager-slug]", pager).forEach((link) => {
      link.addEventListener("click", (ev) => {
        ev.preventDefault();
        loadDoc(link.dataset.pagerSlug, { pushState: true });
      });
    });
  }

  async function loadDoc(slug, opts = {}) {
    const contentEl = $("#guide-content");
    if (!slug || !contentEl) return;

    try {
      const res = await fetch(`/api/guide/docs/${encodeURIComponent(slug)}`, {
        headers: { Accept: "application/json" },
      });
      if (!res.ok) throw new Error(`文档 ${slug} 加载失败 (${res.status})`);
      const doc = await res.json();

      state.currentSlug = doc.slug;
      document.title = `${doc.title} · 使用指南 · DataAgent-Ontology v2.0`;

      if (opts.pushState) {
        const nextUrl = `/guide?doc=${encodeURIComponent(doc.slug)}${opts.hash || ""}`;
        window.history.pushState({ slug: doc.slug }, "", nextUrl);
      }

      $("#doc-group-badge").textContent = doc.group;
      $("#doc-source-path").textContent = doc.source_path;
      $("#rail-action-summary").textContent = doc.summary || "打开对应工作台亲手操作一遍，理解更快。";
      const railBtn = $("#rail-action-btn");
      if (railBtn) {
        railBtn.textContent = `${doc.primary_action_label || "进入控制台"} →`;
        railBtn.href = doc.primary_action_href || "/?ws=warroom";
      }

      contentEl.innerHTML = renderMarkdown(doc.markdown);
      bindArticleInteractions();
      renderNavTree();
      renderToc(doc.toc);
      renderPager(doc.prev, doc.next);

      if (opts.hash) {
        const target = document.getElementById(opts.hash.replace(/^#/, ""));
        if (target) {
          target.scrollIntoView({ behavior: "smooth" });
          return;
        }
      }
      window.scrollTo({ top: 0, behavior: "instant" });
    } catch (err) {
      contentEl.innerHTML = `<div class="callout-card is-warn"><div class="callout-title">加载失败</div><div class="callout-body">${escapeHtml(err.message)}</div></div>`;
    }
  }

  /* ------------------------------------------------------------
   * Mobile Sidebar Drawer
   * ------------------------------------------------------------ */
  function openMobileSidebar() {
    $("#guide-sidebar")?.classList.add("open");
    const bd = $("#guide-backdrop");
    if (bd) bd.hidden = false;
    $("#btn-mobile-nav")?.setAttribute("aria-expanded", "true");
  }

  function closeMobileSidebar() {
    $("#guide-sidebar")?.classList.remove("open");
    const bd = $("#guide-backdrop");
    if (bd) bd.hidden = true;
    $("#btn-mobile-nav")?.setAttribute("aria-expanded", "false");
  }

  async function init() {
    $("#btn-mobile-nav")?.addEventListener("click", () => {
      if ($("#guide-sidebar")?.classList.contains("open")) closeMobileSidebar();
      else openMobileSidebar();
    });
    $("#guide-backdrop")?.addEventListener("click", closeMobileSidebar);

    window.addEventListener("popstate", () => {
      const params = new URLSearchParams(window.location.search);
      const slug = params.get("doc") || state.docs[0]?.slug;
      if (slug && slug !== state.currentSlug) {
        loadDoc(slug, { pushState: false, hash: window.location.hash });
      }
    });

    try {
      const res = await fetch("/api/guide/docs", { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(`目录加载失败 (${res.status})`);
      const data = await res.json();
      state.docs = data.docs || [];

      const params = new URLSearchParams(window.location.search);
      const requested = params.get("doc");
      const matched = state.docs.find((d) => d.slug === requested) || state.docs[0];
      if (matched) {
        await loadDoc(matched.slug, { pushState: false, hash: window.location.hash });
      } else {
        $("#guide-content").innerHTML = `<div class="loading-hint">未找到任何 docs/guide/*.md 文档。</div>`;
      }
    } catch (err) {
      $("#guide-nav-tree").innerHTML = `<div class="loading-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
