"use strict";
/* Alert inbox with filters and bulk actions, plus alert rule management. */
(function () {
  const table = $("#alert-table"), ruleTable = $("#rule-table");
  let metrics = {};

  async function loadAlerts() {
    const q = new URLSearchParams();
    if ($("#filter-status").value) q.set("status", $("#filter-status").value);
    if ($("#filter-severity").value) q.set("severity", $("#filter-severity").value);
    try {
      const { alerts, counts } = await api("/api/alerts?" + q);
      setAlertBadge(counts.open);
      $("#alert-counts").innerHTML = kpi("Open", counts.open, "", counts.open ? "Needs attention" : "All clear", counts.open ? "accent" : "") + kpi("Acknowledged", counts.acknowledged) + kpi("Resolved", counts.resolved);
      if (!alerts.length) { table.innerHTML = '<div class="empty"><h3>No alerts here</h3><p>Alerts appear when a rule is triggered by an analysis or a High-risk prediction is made.</p></div>'; return; }
      table.innerHTML = `<table><thead><tr><th>Severity</th><th>Alert</th><th>Status</th><th>Created</th><th></th></tr></thead><tbody>${alerts.map((a) => `<tr>
        <td><span class="badge ${esc(a.severity)}">${esc(a.severity)}</span></td>
        <td class="wrap"><strong>${esc(a.title)}</strong><div class="muted small">${esc(a.message)}${a.source_type === "analysis" && a.source_id ? ` <a href="/analysis/${a.source_id}">View analysis</a>` : ""}</div></td>
        <td><span class="badge ${esc(a.status)}">${esc(a.status)}</span></td><td>${fmtDate(a.created_at)}</td>
        <td class="actions">${a.status === "open" ? `<button class="btn sm" data-act="acknowledged" data-id="${a.id}">Acknowledge</button>` : ""}${a.status !== "resolved" ? `<button class="btn sm" data-act="resolved" data-id="${a.id}">Resolve</button>` : `<button class="btn sm" data-act="open" data-id="${a.id}">Reopen</button>`}<button class="btn sm danger-outline" data-del="${a.id}">Delete</button></td></tr>`).join("")}</tbody></table>`;
      $$("[data-act]", table).forEach((b) => b.addEventListener("click", async () => {
        try { await api(`/api/alerts/${b.dataset.id}/status`, { method: "POST", json: { status: b.dataset.act } }); loadAlerts(); } catch (e) { reportError(e); }
      }));
      $$("[data-del]", table).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog("Delete this alert?", "Delete"))) return;
        try { await api(`/api/alerts/${b.dataset.del}`, { method: "DELETE" }); loadAlerts(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }

  async function bulk(action, text) {
    if (text && !(await confirmDialog(text, "Continue"))) return;
    try { await api("/api/alerts/bulk", { method: "POST", json: { action } }); toast("Alerts updated.", "success"); loadAlerts(); } catch (e) { reportError(e); }
  }
  $("#bulk-ack").addEventListener("click", () => bulk("acknowledge_open"));
  $("#bulk-resolve").addEventListener("click", () => bulk("resolve_all", "Mark every alert as resolved?"));
  $("#bulk-delete").addEventListener("click", () => bulk("delete_resolved", "Permanently delete all resolved alerts?"));
  $("#filter-status").addEventListener("change", loadAlerts);
  $("#filter-severity").addEventListener("change", loadAlerts);

  async function loadRules() {
    try {
      const data = await api("/api/alert-rules");
      metrics = data.metrics;
      $("#rule-metric").innerHTML = Object.entries(metrics).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
      ruleTable.innerHTML = data.rules.length
        ? `<table><thead><tr><th>Rule</th><th>Condition</th><th>Severity</th><th>On</th><th></th></tr></thead><tbody>${data.rules.map((r) => `<tr><td class="wrap">${esc(r.name)}</td><td class="wrap">${esc(metrics[r.metric] || r.metric)} ${esc(r.operator)} ${fmt(r.threshold, 1)}</td><td><span class="badge ${esc(r.severity)}">${esc(r.severity)}</span></td>
          <td><input type="checkbox" data-toggle="${r.id}" ${r.enabled ? "checked" : ""} aria-label="Enable rule ${esc(r.name)}"></td><td class="actions"><button class="btn sm danger-outline" data-rdel="${r.id}">Delete</button></td></tr>`).join("")}</tbody></table>`
        : '<div class="empty"><p>No rules. Add one to get alerts after analyses.</p></div>';
      $$("[data-toggle]", ruleTable).forEach((c) => c.addEventListener("change", async () => {
        try { await api(`/api/alert-rules/${c.dataset.toggle}/toggle`, { method: "POST", json: {} }); } catch (e) { reportError(e); loadRules(); }
      }));
      $$("[data-rdel]", ruleTable).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog("Delete this rule?", "Delete"))) return;
        try { await api(`/api/alert-rules/${b.dataset.rdel}`, { method: "DELETE" }); loadRules(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }

  $("#rule-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    const old = $(".field-error", f); if (old) old.remove();
    try {
      await withBusy($("button[type=submit]", f), () => api("/api/alert-rules", { method: "POST", json: { name: f.name.value, metric: f.metric.value, operator: f.operator.value, threshold: f.threshold.value, severity: f.severity.value } }));
      toast("Rule added.", "success"); f.name.value = ""; f.threshold.value = ""; loadRules();
    } catch (e) { reportError(e); }
  });

  loadAlerts(); loadRules();
})();
