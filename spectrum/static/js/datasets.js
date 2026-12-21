"use strict";
(function () {
  const table = $("#dataset-table");

  async function loadMeta() {
    const meta = await api("/api/datasets/meta");
    const sel = $("#scenario-select");
    sel.innerHTML = meta.scenarios.map((s) => `<option value="${esc(s.key)}">${esc(s.label)}</option>`).join("");
    const desc = () => { $("#scenario-desc").textContent = (meta.scenarios.find((s) => s.key === sel.value) || {}).description || ""; };
    sel.addEventListener("change", desc); desc();
    $("#sample-list").innerHTML = meta.samples.map((s) => `
      <div class="row between"><div><strong class="small">${esc(s.filename)}</strong><div class="muted small">${esc(s.description)} ${fmt(s.rows, 0)} rows.</div></div>
      <button class="btn sm" data-sample="${esc(s.key)}">Load</button></div>`).join("");
    $$("[data-sample]").forEach((b) => b.addEventListener("click", async () => {
      try { const r = await withBusy(b, () => api("/api/datasets/load-sample", { method: "POST", json: { sample: b.dataset.sample } })); toast(r.message, "success"); load(); }
      catch (e) { reportError(e); }
    }));
  }

  async function load() {
    try {
      const { datasets } = await api("/api/datasets");
      if (!datasets.length) { table.innerHTML = '<div class="empty"><h3>No datasets yet</h3><p>Upload a CSV, generate simulated data or load a sample.</p></div>'; return; }
      table.innerHTML = `<table><thead><tr><th>Name</th><th>Origin</th><th class="num-col">Rows</th><th>Labels</th><th>Added</th><th></th></tr></thead><tbody>${
        datasets.map((d) => `<tr><td class="wrap"><a href="/datasets/${d.id}">${esc(d.name)}</a>${d.warnings.length ? ` <span class="badge warning" title="${esc(d.warnings.join(' '))}">notes</span>` : ""}</td>
          <td>${simBadge(d.is_simulated)}</td><td class="num-col">${fmt(d.row_count, 0)}</td><td>${d.has_labels ? "Yes" : "No"}</td><td>${fmtDate(d.created_at)}</td>
          <td class="actions"><a class="btn sm" href="/datasets/${d.id}">View</a><a class="btn sm primary" href="/analysis?dataset=${d.id}">Analyze</a><a class="btn sm" href="/datasets/${d.id}/download">Download</a><button class="btn sm danger-outline" data-del="${d.id}" data-name="${esc(d.name)}">Delete</button></td></tr>`).join("")}</tbody></table>`;
      $$("[data-del]", table).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog(`Delete dataset "${b.dataset.name}"? Saved analyses stay in History.`, "Delete"))) return;
        try { const r = await api(`/api/datasets/${b.dataset.del}`, { method: "DELETE" }); toast(r.message, "success"); load(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }

  $("#upload-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const form = ev.currentTarget, out = $("#upload-result");
    out.innerHTML = "";
    if (!form.file.files.length) { out.innerHTML = '<div class="callout bad">Choose a CSV file first.</div>'; return; }
    try {
      const r = await withBusy($("button[type=submit]", form), () => api("/api/datasets/upload", { method: "POST", form: new FormData(form) }));
      const rep = r.report, notes = rep.errors.concat(rep.warnings);
      out.innerHTML = `<div class="callout"><strong>${esc(r.message)}</strong> ${rep.rows_dropped ? `${rep.rows_dropped} invalid row(s) were skipped.` : "All rows passed validation."}${notes.length ? `<ul class="notice-list">${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>`;
      form.reset(); toast(r.message, "success"); load();
    } catch (e) {
      const details = (e.details || []).map((d) => `<li>${esc(d)}</li>`).join("");
      out.innerHTML = `<div class="callout bad"><strong>${esc(e.message)}</strong>${details ? `<ul class="notice-list">${details}</ul>` : ""}</div>`;
    }
  });

  $("#generate-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    const body = { scenario: f.scenario.value, rows: f.rows.value, seed: f.seed.value, with_labels: f.with_labels.checked, name: f.name.value };
    try { const r = await withBusy($("button[type=submit]", f), () => api("/api/datasets/generate", { method: "POST", json: body })); toast(r.message, "success"); load(); }
    catch (e) { reportError(e); }
  });

  loadMeta().catch(reportError);
  load();
})();
