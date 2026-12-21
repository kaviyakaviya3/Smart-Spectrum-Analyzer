"use strict";
/* Spectrum analysis page: run an analysis or open a saved one, then render every chart. */
(function () {
  const root = $("#analysis-page"), results = $("#results");
  const savedId = root.dataset.analysisId;
  let current = null, activeBand = null, distMetric = "rssi_dbm";

  async function init() {
    if (savedId) { await openAnalysis(savedId); return; }
    const sel = $("#dataset-select");
    try {
      const { datasets } = await api("/api/datasets");
      if (!datasets.length) {
        sel.innerHTML = '<option value="">No datasets</option>';
        $("#run-btn").disabled = true;
        results.innerHTML = '<div class="card"><div class="empty"><h3>No datasets yet</h3><p>Add a dataset first.</p><a class="btn primary" href="/datasets">Go to datasets</a></div></div>';
        return;
      }
      const want = new URLSearchParams(location.search).get("dataset");
      sel.innerHTML = datasets.map((d) => `<option value="${d.id}" ${String(d.id) === want ? "selected" : ""}>${esc(d.name)} (${fmt(d.row_count, 0)} rows${d.is_simulated ? ", simulated" : ""})</option>`).join("");
    } catch (e) { reportError(e); }
    $("#run-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = ev.currentTarget;
      results.innerHTML = '<div class="card"><div class="loading-block"><span class="spinner" style="border-color:#bcd2f7;border-top-color:#2563eb"></span> Analysing…</div></div>';
      try {
        const data = await withBusy($("#run-btn"), () => api("/api/analysis/run", { method: "POST", json: { dataset_id: f.dataset_id.value, name: f.name.value } }));
        current = data; render(data);
        history.replaceState(null, "", "/analysis");
        if (data.alerts_triggered && data.alerts_triggered.length) { toast(`${data.alerts_triggered.length} alert(s) raised by your rules.`, "error"); setAlertBadge((parseInt(($("#nav-alert-badge") || {}).textContent) || 0) + data.alerts_triggered.length); }
        else toast("Analysis saved to History.", "success");
      } catch (e) { results.innerHTML = ""; reportError(e); }
    });
  }

  async function openAnalysis(id) {
    results.innerHTML = '<div class="loading-block">Loading…</div>';
    try { current = await api(`/api/analysis/${id}`); render(current); } catch (e) { results.innerHTML = ""; reportError(e); }
  }

  function render(d) {
    const s = d.summary, m = d.meta, bandNames = Object.keys(d.bands);
    activeBand = bandNames[0];
    const id = d.analysis_id;
    results.innerHTML = `
      <div class="row between">
        <div class="row"><h2>${esc(m.name)}</h2>${simBadge(m.is_simulated)}<span class="muted small">Dataset: ${esc(m.dataset_name)} · Model trained ${esc(m.model_trained_at)}</span></div>
        <div class="row"><a class="btn sm" href="/api/analysis/${id}/export/summary.csv">Summary CSV</a><a class="btn sm" href="/api/analysis/${id}/export/records.csv">Records CSV</a><a class="btn sm" href="/history">History</a></div>
      </div>
      ${m.is_simulated ? '<div class="sim-banner mt">This analysis uses <strong>simulated</strong> data. Spectrum traces are computed from simulated scan records, not captured from a real receiver.</div>' : ""}
      ${d.alerts_triggered && d.alerts_triggered.length ? `<div class="callout bad mt"><strong>${d.alerts_triggered.length} alert(s) raised</strong><ul class="notice-list">${d.alerts_triggered.map((a) => `<li><span class="badge ${esc(a.severity)}">${esc(a.severity)}</span> ${esc(a.message)}</li>`).join("")}</ul><a href="/alerts">Open alert inbox</a></div>` : ""}
      <div class="grid cols-6 mt">
        ${kpi("Records", fmt(s.n_records, 0))}
        ${kpi("Average RSSI", fmt(s.avg_rssi_dbm), "dBm")}
        ${kpi("Average SNR", fmt(s.avg_snr_db), "dB", "Min " + fmt(s.min_snr_db) + " dB")}
        ${kpi("Average noise floor", fmt(s.avg_noise_dbm), "dBm")}
        ${kpi("Average bandwidth", fmt(s.avg_bandwidth_mhz, 0), "MHz")}
        ${kpi("High-risk share", fmt(s.high_risk_pct), "%", "Mean confidence " + fmt(s.avg_confidence_pct, 0) + "%", "accent")}
      </div>
      <div class="card mt">
        <div class="card-head"><div><h2>Frequency spectrum</h2><p class="muted small">Composite power across the band: average trace, max-hold trace, smoothed trace and detected peaks. Click legend items to toggle.</p></div>
          <div class="tabs" id="band-tabs" style="margin:0">${bandNames.map((b, i) => `<button class="tab ${i ? "" : "active"}" data-band="${esc(b)}">${esc(b)}</button>`).join("")}</div></div>
        <div class="chart-box tall"><canvas id="spectrum-chart"></canvas></div>
        <div id="band-info" class="legend-note"></div>
      </div>
      <div class="grid cols-2 mt">
        <div class="card"><div class="card-head"><div><h2>Channel occupancy and risk</h2><p class="muted small">Bars: average utilization. Line: share of High-risk records.</p></div></div>
          <div class="chart-box"><canvas id="channel-chart"></canvas></div></div>
        <div class="card"><div class="card-head"><div><h2>Detected peaks</h2><p class="muted small" id="peaks-sub"></p></div></div><div class="table-wrap" id="peaks-table"></div></div>
      </div>
      <div class="grid cols-3 mt">
        <div class="card"><h2>Predicted interference risk</h2><div class="chart-box short"><canvas id="risk-chart"></canvas></div>${d.label_agreement ? `<p class="legend-note">Model agrees with the dataset's own labels on ${fmt(d.label_agreement.agreement_pct)}% of ${fmt(d.label_agreement.labelled_rows, 0)} labelled rows.</p>` : ""}</div>
        <div class="card"><h2>SNR quality</h2><div class="chart-box short"><canvas id="snr-chart"></canvas></div></div>
        <div class="card"><h2>Bandwidth usage</h2><div class="chart-box short"><canvas id="bw-chart"></canvas></div></div>
      </div>
      <div class="grid cols-2 mt">
        <div class="card"><div class="card-head"><h2>Distributions</h2>
          <div class="tabs" id="dist-tabs" style="margin:0"><button class="tab active" data-dist="rssi_dbm">RSSI</button><button class="tab" data-dist="snr_db">SNR</button><button class="tab" data-dist="noise_dbm">Noise</button></div></div>
          <div class="chart-box"><canvas id="dist-chart"></canvas></div></div>
        <div class="card"><div class="card-head"><h2>Statistics</h2></div><div class="table-wrap" id="stats-table"></div></div>
      </div>
      ${d.trend ? `<div class="card mt"><div class="card-head"><div><h2>Trend over time</h2><p class="muted small">Based on the timestamps in the dataset</p></div></div><div class="chart-box"><canvas id="trend-chart"></canvas></div></div>` : ""}
      <div class="card mt"><div class="card-head"><div><h2>Feature importance used by the model</h2><p class="muted small">Global importance from the Random Forest that produced these predictions</p></div></div><div class="chart-box short"><canvas id="imp-chart"></canvas></div></div>`;

    $$("[data-band]").forEach((b) => b.addEventListener("click", () => { activeBand = b.dataset.band; $$("[data-band]").forEach((x) => x.classList.toggle("active", x === b)); drawBand(d); }));
    $$("[data-dist]").forEach((b) => b.addEventListener("click", () => { distMetric = b.dataset.dist; $$("[data-dist]").forEach((x) => x.classList.toggle("active", x === b)); drawDist(d); }));
    drawBand(d); drawStatic(d); drawDist(d);
  }

  function drawBand(d) {
    const b = d.bands[activeBand];
    const xy = (arr) => arr.map((y, i) => ({ x: b.freq[i], y }));
    makeChart("spectrum-chart", {
      type: "line",
      data: { datasets: [
        { label: "Average (dBm)", data: xy(b.avg_dbm), borderColor: COLORS.cobalt, backgroundColor: "rgba(37,99,235,.12)", fill: true, pointRadius: 0, borderWidth: 1.6 },
        { label: "Max hold (dBm)", data: xy(b.max_dbm), borderColor: COLORS.slate, borderDash: [5, 4], pointRadius: 0, borderWidth: 1.2 },
        { label: "Smoothed (Savitzky-Golay)", data: xy(b.smooth_dbm), borderColor: COLORS.navy, pointRadius: 0, borderWidth: 2 },
        { label: "Peaks", type: "scatter", data: b.peaks.map((p) => ({ x: p.frequency_mhz, y: p.level_dbm, peak: p })), backgroundColor: COLORS.high, pointStyle: "triangle", pointRadius: 6 },
        { label: "Estimated noise floor", data: [{ x: b.freq[0], y: b.estimated_noise_floor_dbm }, { x: b.freq[b.freq.length - 1], y: b.estimated_noise_floor_dbm }], borderColor: COLORS.low, borderDash: [2, 3], pointRadius: 0, borderWidth: 1.4 },
      ] },
      options: {
        parsing: false, animation: false, interaction: { mode: "nearest", axis: "x", intersect: false },
        scales: { x: { type: "linear", title: { display: true, text: "Frequency (MHz)" }, min: b.freq[0], max: b.freq[b.freq.length - 1] }, y: { title: { display: true, text: "Power (dBm)" } } },
        plugins: { tooltip: { callbacks: { label: (c) => c.raw.peak ? `Peak ${fmt(c.raw.x)} MHz: ${fmt(c.raw.y)} dBm, width ${fmt(c.raw.peak.width_mhz)} MHz` : `${c.dataset.label}: ${fmt(c.raw.y)}` , title: (items) => `${fmt(items[0].raw.x)} MHz` } } },
      },
    });
    const best = b.lowest_risk_channel;
    $("#band-info").innerHTML = `Estimated noise floor ${fmt(b.estimated_noise_floor_dbm)} dBm (spectrum) · measured mean noise ${fmt(b.measured_noise_floor_dbm)} dBm · ${fmt(b.records, 0)} records in this band.${best ? ` Lowest-risk channel in this data: <strong>channel ${best.channel}</strong> (${fmt(best.frequency_mhz, 0)} MHz, risk index ${fmt(best.risk_index)}).` : ""}`;
    $("#peaks-sub").textContent = `${activeBand}, from the smoothed spectrum`;
    $("#peaks-table").innerHTML = b.peaks.length
      ? `<table><thead><tr><th class="num-col">Frequency (MHz)</th><th class="num-col">Level (dBm)</th><th class="num-col">Prominence (dB)</th><th class="num-col">-3 dB width (MHz)</th></tr></thead><tbody>${b.peaks.slice(0, 12).map((p) => `<tr><td class="num-col">${fmt(p.frequency_mhz)}</td><td class="num-col">${fmt(p.level_dbm)}</td><td class="num-col">${fmt(p.prominence_db)}</td><td class="num-col">${fmt(p.width_mhz)}</td></tr>`).join("")}</tbody></table>`
      : '<div class="empty"><p>No distinct peaks found in this band.</p></div>';
    const ch = b.channels;
    makeChart("channel-chart", {
      data: { labels: ch.map((c) => "Ch " + c.channel), datasets: [
        { type: "bar", label: "Avg utilization (%)", data: ch.map((c) => c.avg_utilization_pct), backgroundColor: COLORS.cobalt, borderRadius: 3, yAxisID: "y" },
        { type: "line", label: "High-risk records (%)", data: ch.map((c) => c.high_risk_pct), borderColor: COLORS.high, backgroundColor: COLORS.high, yAxisID: "y1", tension: .2 },
      ] },
      options: { scales: { y: { min: 0, max: 100, title: { display: true, text: "Utilization %" } }, y1: { position: "right", min: 0, max: 100, grid: { drawOnChartArea: false }, title: { display: true, text: "High risk %" } } } },
    });
  }

  function drawStatic(d) {
    const c = d.risk_counts;
    makeChart("risk-chart", { type: "doughnut", data: { labels: ["Low", "Medium", "High"], datasets: [{ data: [c.Low, c.Medium, c.High], backgroundColor: [COLORS.low, COLORS.med, COLORS.high], borderWidth: 2 }] }, options: { cutout: "60%", plugins: { legend: { position: "bottom" } } } });
    const q = d.snr_quality;
    makeChart("snr-chart", { type: "bar", data: { labels: Object.keys(q).map((k) => k.split(" (")[0]), datasets: [{ label: "Records", data: Object.values(q), backgroundColor: [COLORS.low, COLORS.cobalt, COLORS.med, COLORS.high], borderRadius: 4 }] }, options: { plugins: { legend: { display: false }, tooltip: { callbacks: { title: (i) => Object.keys(q)[i[0].dataIndex] } } } } });
    makeChart("bw-chart", { type: "bar", data: { labels: d.bandwidth_usage.labels, datasets: [{ label: "Records", data: d.bandwidth_usage.counts, backgroundColor: COLORS.sky, borderRadius: 4 }] }, options: { plugins: { legend: { display: false } } } });
    const rows = [["RSSI", "rssi_dbm", "dBm"], ["SNR", "snr_db", "dB"], ["Noise floor", "noise_dbm", "dBm"], ["Bandwidth", "bandwidth_mhz", "MHz"], ["Utilization", "channel_utilization_pct", "%"], ["Retry rate", "retry_rate_pct", "%"], ["Overlapping signals", "overlapping_signals", ""]];
    $("#stats-table").innerHTML = `<table><thead><tr><th>Metric</th><th class="num-col">Mean</th><th class="num-col">Median</th><th class="num-col">Min</th><th class="num-col">Max</th><th class="num-col">Std dev</th></tr></thead><tbody>${rows.map(([l, k, u]) => { const s = d.stats[k]; return s ? `<tr><td>${l} ${u ? `<span class="muted small">(${u})</span>` : ""}</td><td class="num-col">${fmt(s.mean)}</td><td class="num-col">${fmt(s.median)}</td><td class="num-col">${fmt(s.min)}</td><td class="num-col">${fmt(s.max)}</td><td class="num-col">${fmt(s.std)}</td></tr>` : `<tr><td>${l}</td><td colspan="5" class="muted">Not in dataset</td></tr>`; }).join("")}</tbody></table>`;
    if (d.trend) {
      makeChart("trend-chart", { type: "line", data: { labels: d.trend.labels, datasets: [
        { label: "Average RSSI (dBm)", data: d.trend.avg_rssi, borderColor: COLORS.cobalt, yAxisID: "y", tension: .25, pointRadius: 2 },
        { label: "Average SNR (dB)", data: d.trend.avg_snr, borderColor: COLORS.low, yAxisID: "y", tension: .25, pointRadius: 2 },
        { label: "High-risk share (%)", data: d.trend.high_risk_pct, borderColor: COLORS.high, yAxisID: "y1", tension: .25, pointRadius: 2 },
      ] }, options: { interaction: { mode: "index", intersect: false }, scales: { y: { title: { display: true, text: "dBm / dB" } }, y1: { position: "right", min: 0, max: 100, grid: { drawOnChartArea: false }, title: { display: true, text: "High risk %" } } } } });
    }
    const imp = Object.entries(d.meta.global_importance).sort((a, b) => b[1] - a[1]);
    const labels = { frequency_mhz: "Frequency", rssi_dbm: "RSSI", noise_dbm: "Noise floor", snr_db: "SNR", bandwidth_mhz: "Bandwidth", channel_utilization_pct: "Utilization", overlapping_signals: "Overlapping signals", retry_rate_pct: "Retry rate" };
    makeChart("imp-chart", { type: "bar", data: { labels: imp.map(([f]) => labels[f] || f), datasets: [{ label: "Importance", data: imp.map(([, v]) => v), backgroundColor: COLORS.cobalt, borderRadius: 4 }] }, options: { plugins: { legend: { display: false } } } });
  }

  function drawDist(d) {
    const h = d.histograms[distMetric], unit = { rssi_dbm: "dBm", snr_db: "dB", noise_dbm: "dBm" }[distMetric];
    makeChart("dist-chart", { type: "bar", data: { labels: h.labels, datasets: [{ label: "Records", data: h.counts, backgroundColor: COLORS.cobalt, borderRadius: 3, barPercentage: 1, categoryPercentage: .92 }] },
      options: { plugins: { legend: { display: false } }, scales: { x: { title: { display: true, text: unit } }, y: { title: { display: true, text: "Records" } } } } });
  }

  init();
})();
