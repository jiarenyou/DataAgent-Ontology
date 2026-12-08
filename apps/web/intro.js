/* DataAgent-Ontology v2.0 · Minimal Product Landing Script */

(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function setupShowcaseTabs() {
    const tabs = $$(".showcase-tab");
    const panels = $$(".showcase-panel");
    if (!tabs.length) return;

    function activate(tabKey) {
      tabs.forEach((btn) => {
        const isActive = btn.dataset.showcase === tabKey;
        btn.classList.toggle("active", isActive);
        btn.setAttribute("aria-selected", isActive ? "true" : "false");
      });
      panels.forEach((panel) => {
        const isActive = panel.dataset.panel === tabKey;
        panel.classList.toggle("active", isActive);
        panel.hidden = !isActive;
      });
    }

    tabs.forEach((btn, idx) => {
      btn.addEventListener("click", () => activate(btn.dataset.showcase));
      btn.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowRight") {
          ev.preventDefault();
          const next = tabs[(idx + 1) % tabs.length];
          next.focus();
          activate(next.dataset.showcase);
        } else if (ev.key === "ArrowLeft") {
          ev.preventDefault();
          const prev = tabs[(idx - 1 + tabs.length) % tabs.length];
          prev.focus();
          activate(prev.dataset.showcase);
        }
      });
    });

    activate(tabs[0].dataset.showcase);
  }

  function formatPct(v) {
    if (typeof v !== "number" || !Number.isFinite(v)) return null;
    const pct = v <= 1 ? v * 100 : v;
    return `${pct.toFixed(2)}%`;
  }

  async function hydrateLiveTelemetry() {
    const kpiOntology = $("#kpi-live-ontology");
    const kpiDq = $("#kpi-live-dq");
    const kpiFpy = $("#kpi-live-fpy");

    try {
      const [ovRes, dqRes] = await Promise.allSettled([
        fetch("/api/overview", { headers: { Accept: "application/json" } }),
        fetch("/api/dq/check", { headers: { Accept: "application/json" } }),
      ]);

      if (ovRes.status === "fulfilled" && ovRes.value.ok) {
        const ov = await ovRes.value.json();
        const c = ov.counts || {};
        const k = ov.kpis || {};
        if (kpiOntology) kpiOntology.textContent = `${c.objects ?? 12} / ${c.relations ?? 20}`;
        const fpyStr = formatPct(k.smt_fpy_governed);
        if (fpyStr && kpiFpy) kpiFpy.textContent = fpyStr;
      }

      if (dqRes.status === "fulfilled" && dqRes.value.ok) {
        const dq = await dqRes.value.json();
        const passed = dq.passed_checks ?? dq.passed_rules ?? dq.passed ?? 9;
        const total = dq.total_checks ?? dq.total_rules ?? dq.total ?? 9;
        const status = dq.overall_status || dq.status || (passed === total ? "PASS" : "WARN");
        if (kpiDq) kpiDq.textContent = `${passed}/${total} ${status}`;
      }
    } catch {
      // Keep graceful defaults when offline
    }
  }

  function setupScrollBehaviors() {
    const revealEls = $$(".reveal");
    if ("IntersectionObserver" in window && revealEls.length) {
      const obs = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              obs.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.08, rootMargin: "0px 0px -24px 0px" }
      );
      revealEls.forEach((el) => obs.observe(el));
    } else {
      revealEls.forEach((el) => el.classList.add("is-visible"));
    }

    const navLinks = $$(".nav-link[data-section]");
    const sections = navLinks
      .map((link) => document.getElementById(link.dataset.section))
      .filter(Boolean);

    if ("IntersectionObserver" in window && sections.length) {
      const spy = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              const id = entry.target.id;
              navLinks.forEach((l) => l.classList.toggle("active", l.dataset.section === id));
            }
          });
        },
        { rootMargin: "-35% 0px -55% 0px", threshold: 0 }
      );
      sections.forEach((sec) => spy.observe(sec));
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    setupShowcaseTabs();
    setupScrollBehaviors();
    hydrateLiveTelemetry();
  });
})();
