"use strict";
/* Interference risk prediction form, result card, explanation charts and recent predictions. */
(function () {
  const form = $("#predict-form");
  const EXAMPLES = {
    clean: { frequency_mhz: 5180, rssi_dbm: -48, noise_dbm: -96, bandwidth_mhz: 40, channel_utilization_pct: 12, overlapping_signals: 1, retry_rate_pct: 3 },
    busy: { frequency_mhz: 2437, rssi_dbm: -66, noise_dbm: -90, bandwidth_mhz: 20, channel_utilization_pct: 58, overlapping_signals: 6, retry_rate_pct: 16 },
    severe: { frequency_mhz: 2412, rssi_dbm: -80, noise_dbm: -82, bandwidth_mhz: 40, channel_utilization_pct: 88, overlapping_signals: 11, retry_rate_pct: 38 },
  };
  const FEATURE_LABELS = { frequency_mhz: "Frequency", rssi_dbm: "RSSI", noise_dbm: "Noise floor", snr_db: "SNR", bandwidth_mhz: "Bandwidth", channel_utilization_pct: "Utilization", overlapping_signals: "Overlapping signals", retry_rate_pct: "Retry rate" };

  $$("[data-example]").forEach((b) => b.addEventListener("click", () => {
    const ex = EXAMPLES[b.dataset.example];
    Object.entries(ex).forEach(([k, v]) => { form[k].value = v; form[k].classList.remove("invalid"); });
  }));
  $("#reset-btn").addEventListener("click", () => { form.reset(); $$(".field-error", form).forEach((e) => e.remove()); $$(".invalid", form).forEach((e) => e.classList.remove("invalid")); });

  function clearErrors() { $$(".field-error", form).forEach((e) => e.remove()); $$(".invalid", form).forEach((e) => e.classList.remove("invalid")); }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    clearErrors();
    const body = { create_alert: form.create_alert.checked };
    ["frequency_mhz", "rssi_dbm", "noise_dbm", "bandwidth_mhz", "channel_utilization_pct", "overlapping_signals", "retry_rate_pct"].forEach((k) => { body[k] = form[k].value; });
    try {
      const r = await withBusy($("#predict-btn"), () => api("/api/predict", { method: "POST", json: body }));
      showResult(r); loadRecent();
      if (r.alert_id) { toast("High risk predicted: alert created.", "error"); setAlertBadge((parseInt(($("#nav-alert-badge") || {}).textContent) || 0) + 1); }
    } catch (e) {
      if (e.field && form[e.field]) {
        form[e.field].classList.add("invalid");
        form[e.field].insertAdjacentHTML("afterend", `<span class="field-error">${esc(e.message)}</span>`);
        form[e.field].focus();
      } else reportError(e);
    }
  });

  function showResult(r) {
    const cls = r.predicted_risk.toLowerCase(), p = r.probabilities;
    const imputed = r.contributions.filter((c) => c.imputed).map((c) => c.label);
    $("#result-card").innerHTML = `
      <div class="risk-hero"><span class="risk-pill ${cls}">${esc(r.predicted_risk)} risk</span>
        <div><div class="muted small">Confidence</div><div style="font-size:1.4rem;font-weight:650">${pct(r.confidence)}</div></div>
        <div><div class="muted small">Risk index (0-100)</div><div style="font-size:1.4rem;font-weight:650">${fmt(r.risk_index)}</div></div>
        <div><div class="muted small">SNR</div><div style="font-size:1.4rem;font-weight:650">${fmt(r.snr_db)} dB</div></div></div>
      <div class="mt">${["Low", "Medium", "High"].map((k) => `<div class="prob-row"><span>${k}</span><div class="meter ${k.toLowerCase()}"><span style="width:${(p[k] * 100).toFixed(1)}%"></span></div><span class="num">${pct(p[k], 1)}</span></div>`).join("")}</div>
      <p class="muted small mt">Band: ${esc(r.band)}. The risk index weights Medium at half and High in full.</p>
      ${imputed.length ? `<div class="callout warn small">Training medians were used for: ${esc(imputed.join(", "))}.</div>` : ""}
      ${r.alert_id ? `<div class="callout bad small mt">An alert was created. <a href="/alerts">Open alerts</a></div>` : ""}`;
    $("#explain-grid").classList.remove("hidden");
    const c = r.contributions;
    makeChart("contrib-chart", {
      type: "bar",
      data: { labels: c.map((x) => `${x.label}: ${fmt(x.value, 1)}`), datasets: [{ label: "Effect on predicted-class probability", data: c.map((x) => x.contribution), backgroundColor: c.map((x) => x.contribution >= 0 ? COLORS.cobalt : COLORS.slate), borderRadius: 4 }] },
      options: { indexAxis: "y", plugins: { legend: { display: false }, tooltip: { callbacks: { label: (i) => `${i.raw >= 0 ? "Raises" : "Lowers"} ${r.predicted_risk} probability by ${fmt(Math.abs(i.raw) * 100, 1)} points` } } }, scales: { x: { title: { display: true, text: "Probability change (blue supports the prediction)" } } } },
    });
    const g = Object.entries(r.global_importance).sort((a, b) => b[1] - a[1]);
    makeChart("global-chart", { type: "bar", data: { labels: g.map(([f]) => FEATURE_LABELS[f]), datasets: [{ label: "Importance", data: g.map(([, v]) => v), backgroundColor: COLORS.navy, borderRadius: 4 }] }, options: { indexAxis: "y", plugins: { legend: { display: false } } } });
  }

  async function loadRecent() {
    try {
      const { predictions } = await api("/api/predictions");
      $("#recent-predictions").innerHTML = predictions.length
        ? `<table><thead><tr><th>When</th><th class="num-col">Freq (MHz)</th><th class="num-col">RSSI</th><th class="num-col">Noise</th><th class="num-col">BW</th><th>Risk</th><th class="num-col">Confidence</th><th></th></tr></thead><tbody>${predictions.slice(0, 8).map((p) => `<tr><td>${fmtDate(p.created_at)}</td><td class="num-col">${fmt(p.inputs.frequency_mhz, 0)}</td><td class="num-col">${fmt(p.inputs.rssi_dbm)}</td><td class="num-col">${fmt(p.inputs.noise_dbm)}</td><td class="num-col">${fmt(p.inputs.bandwidth_mhz, 0)}</td><td>${riskBadge(p.predicted_risk)}</td><td class="num-col">${pct(p.confidence)}</td><td class="actions"><button class="btn sm danger-outline" data-del="${p.id}">Delete</button></td></tr>`).join("")}</tbody></table>`
        : '<div class="empty"><p>Predictions you make are saved here.</p></div>';
      $$("[data-del]", $("#recent-predictions")).forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog("Delete this saved prediction?", "Delete"))) return;
        try { await api(`/api/predictions/${b.dataset.del}`, { method: "DELETE" }); loadRecent(); } catch (e) { reportError(e); }
      }));
    } catch (e) { reportError(e); }
  }
  loadRecent();
})();
