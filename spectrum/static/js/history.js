"use strict";
/* History: saved analyses (open, export, delete) and saved predictions. */
(function () {
  initTabs($("#history-tabs"));
  if (new URLSearchParams(location.search).get("tab") === "predictions") $('[data-tab="predictions"]').click();

  async function loadAnalyses() {
    const box = $("#analysis-table");
    try {
      const { analyses } = await api("/api/history");
      if (!analyses.length) { box.innerHTML = '<div class="empty"><h3>No analyses yet</h3><p>Run a spectrum analysis and it will be saved here.</p><a class="btn primary" href="/analysis">Run analysis</a></div>'; return; }
      box.innerHTML = `<table><thead><tr><th>Name</th><th>Dataset</th><th>Data</th><th class="num-col">Records</th><th class="num-col">High risk</th><th class="num-col">Avg SNR</th><th>Date</th><th></th></tr></thead><tbody>${analyses.map((a) => `<tr><td class="wrap">${esc(a.name)}</td><td class="wrap">${esc(a.dataset_name)}</td><td>${simBadge(a.is_simulated)}</td><td class="num-col">${fmt(a.n_records, 0)}</td><td class="num-col">${fmt(a.high_risk_pct)}%</td><td class="num-col">${fmt(a.avg_snr_db)} dB</td><td>${fmtDate(a.created_at)}</td>
        <td class="actions"><a class="btn sm primary" href="/analysis/${a.id}">Open</a><a class="btn sm" href="/api/analysis/${a.id}/export/summary.csv">Summary</a><a class="btn sm" href="/api/analysis/${a.id}/export/records.csv">Records</a><button class="btn sm danger-outline" data-del="${a.id}" data-name="${esc(a.name)}">Delete</button></td></tr>`).join("")}</tbody></table>`;
      $$("[data-del]", box).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog(`Delete analysis "${b.dataset.name}"?`, "Delete"))) return;
        try { await api(`/api/analysis/${b.dataset.del}`, { method: "DELETE" }); toast("Analysis deleted.", "success"); loadAnalyses(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }

  async function loadPredictions() {
    const box = $("#prediction-table");
    try {
      const { predictions } = await api("/api/predictions");
      if (!predictions.length) { box.innerHTML = '<div class="empty"><h3>No predictions yet</h3><a class="btn primary" href="/predict">Predict a risk</a></div>'; return; }
      box.innerHTML = `<table><thead><tr><th>When</th><th class="num-col">Freq (MHz)</th><th class="num-col">RSSI</th><th class="num-col">Noise</th><th class="num-col">BW</th><th class="num-col">Util</th><th>Risk</th><th class="num-col">Confidence</th><th></th></tr></thead><tbody>${predictions.map((p) => `<tr><td>${fmtDate(p.created_at)}</td><td class="num-col">${fmt(p.inputs.frequency_mhz, 0)}</td><td class="num-col">${fmt(p.inputs.rssi_dbm)}</td><td class="num-col">${fmt(p.inputs.noise_dbm)}</td><td class="num-col">${fmt(p.inputs.bandwidth_mhz, 0)}</td><td class="num-col">${p.inputs.channel_utilization_pct === null ? "–" : fmt(p.inputs.channel_utilization_pct)}</td><td>${riskBadge(p.predicted_risk)}</td><td class="num-col">${pct(p.confidence)}</td><td class="actions"><button class="btn sm danger-outline" data-pdel="${p.id}">Delete</button></td></tr>`).join("")}</tbody></table>`;
      $$("[data-pdel]", box).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog("Delete this prediction?", "Delete"))) return;
        try { await api(`/api/predictions/${b.dataset.pdel}`, { method: "DELETE" }); loadPredictions(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }
  loadAnalyses(); loadPredictions();
})();
