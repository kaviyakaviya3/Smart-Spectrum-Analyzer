"use strict";
/* Signal lab: simulated IQ capture -> Welch PSD, peaks and carrier SNR estimates. */
(function () {
  const carriers = $("#carriers");

  function addCarrier(offset = 0, snr = 20) {
    if ($$(".carrier-row", carriers).length >= 4) { toast("A capture can hold at most 4 carriers.", "error"); return; }
    const row = document.createElement("div");
    row.className = "carrier-row";
    row.innerHTML = `<label class="field">Offset (MHz)<input type="number" step="any" data-k="offset_mhz" value="${offset}"></label>
      <label class="field">SNR (dB)<input type="number" step="any" data-k="snr_db" value="${snr}"></label>
      <button type="button" class="btn sm danger-outline" aria-label="Remove carrier">Remove</button>`;
    $("button", row).addEventListener("click", () => { if ($$(".carrier-row", carriers).length > 1) row.remove(); else toast("Keep at least one carrier.", "error"); });
    carriers.appendChild(row);
  }
  addCarrier(-8, 25); addCarrier(3, 15);
  $("#add-carrier").addEventListener("click", () => addCarrier(0, 20));

  $("#lab-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    const body = {
      sample_rate_mhz: f.sample_rate_mhz.value, duration_us: f.duration_us.value, noise_power_dbm: f.noise_power_dbm.value, seed: f.seed.value,
      carriers: $$(".carrier-row", carriers).map((r) => ({ offset_mhz: $('[data-k="offset_mhz"]', r).value, snr_db: $('[data-k="snr_db"]', r).value })),
    };
    try {
      const r = await withBusy($("#lab-btn"), () => api("/api/signal-lab/run", { method: "POST", json: body }));
      show(r);
    } catch (e) { reportError(e); }
  });

  function show(r) {
    $("#lab-summary").innerHTML = `<div class="badge sim">Simulated</div><div class="grid cols-2 mt">
      ${kpi("Samples", fmt(r.n_samples, 0))}${kpi("Sample rate", fmt(r.sample_rate_mhz, 1), "MHz")}
      ${kpi("Total power", fmt(r.total_power_dbm), "dBm")}${kpi("Occupied bandwidth (99%)", fmt(r.occupied_bandwidth_mhz), "MHz")}</div>
      <p class="muted small mt">Per-bin noise floor ${fmt(r.noise_floor_dbm)} dBm. Carrier SNR is measured over the full ${fmt(r.sample_rate_mhz, 0)} MHz capture bandwidth.</p>`;
    $("#lab-chart-card").classList.remove("hidden");
    const xy = (arr) => arr.map((y, i) => ({ x: r.freq_mhz[i], y }));
    makeChart("lab-chart", { type: "line", data: { datasets: [
      { label: "Welch PSD (dBm per bin)", data: xy(r.psd_dbm), borderColor: COLORS.sky, borderWidth: 1.2, pointRadius: 0 },
      { label: "Smoothed", data: xy(r.smooth_dbm), borderColor: COLORS.navy, borderWidth: 2, pointRadius: 0 },
      { label: "Peaks", type: "scatter", data: r.peaks.map((p) => ({ x: p.frequency_mhz, y: p.level_dbm })), backgroundColor: COLORS.high, pointStyle: "triangle", pointRadius: 7 },
      { label: "Noise floor", data: [{ x: r.freq_mhz[0], y: r.noise_floor_dbm }, { x: r.freq_mhz[r.freq_mhz.length - 1], y: r.noise_floor_dbm }], borderColor: COLORS.low, borderDash: [3, 3], pointRadius: 0 },
    ] }, options: { parsing: false, animation: false, interaction: { mode: "nearest", axis: "x", intersect: false }, scales: { x: { type: "linear", title: { display: true, text: "Offset from centre (MHz)" } }, y: { title: { display: true, text: "Power (dBm)" } } } } });
    $("#lab-peaks").innerHTML = r.peaks.length
      ? `<table><thead><tr><th class="num-col">Offset (MHz)</th><th class="num-col">Peak level (dBm)</th><th class="num-col">Estimated carrier SNR (dB)</th><th class="num-col">Requested SNR (dB)</th></tr></thead><tbody>${r.peaks.map((p) => { const q = r.requested.reduce((best, c) => Math.abs(c.offset_mhz - p.frequency_mhz) < Math.abs(best.offset_mhz - p.frequency_mhz) ? c : best, r.requested[0]); return `<tr><td class="num-col">${fmt(p.frequency_mhz)}</td><td class="num-col">${fmt(p.level_dbm)}</td><td class="num-col">${fmt(p.snr_db)}</td><td class="num-col">${fmt(q.snr_db)}</td></tr>`; }).join("")}</tbody></table>`
      : '<div class="empty"><p>No carriers stood out from the noise. Raise a carrier SNR.</p></div>';
  }
})();
