"use strict";
(async function () {
  let data;
  try { data = await api("/api/dashboard"); } catch (e) { reportError(e); return; }
  const k = data.kpis;

  if (k.datasets === 0) {
    $("#dash-body").classList.add("hidden");
    $("#dash-empty").classList.remove("hidden");
    $("#dash-load-sample").addEventListener("click", async (ev) => {
      try {
        await withBusy(ev.currentTarget, () => api("/api/datasets/load-sample", { method: "POST", json: { sample: "balanced" } }));
        toast("Sample dataset loaded.", "success");
        window.location.href = "/analysis";
      } catch (e) { reportError(e); }
    });
    return;
  }

  $("#kpis").innerHTML = [
    kpi("Datasets", k.datasets),
    kpi("Analyses", k.analyses),
    kpi("Predictions", k.predictions),
    kpi("Open alerts", k.open_alerts, "", k.open_alerts ? "Needs attention" : "All clear"),
    kpi("Latest high-risk share", k.latest_high_risk_pct === null ? "–" : fmt(k.latest_high_risk_pct), k.latest_high_risk_pct === null ? "" : "%"),
    kpi("Model accuracy", fmt(k.model_accuracy * 100), "%", "Simulated hold-out", "accent"),
  ].join("");

  const recent = data.recent_analyses;
  if (recent.length) {
    makeChart("trend-chart", {
      type: "line",
      data: {
        labels: recent.map((r) => "#" + r.id),
        datasets: [
          { label: "High-risk share (%)", data: recent.map((r) => r.high_risk_pct), borderColor: COLORS.high, backgroundColor: COLORS.high, yAxisID: "y", tension: .25 },
          { label: "Average SNR (dB)", data: recent.map((r) => r.avg_snr_db), borderColor: COLORS.cobalt, backgroundColor: COLORS.cobalt, yAxisID: "y1", tension: .25 },
        ],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        scales: {
          y: { title: { display: true, text: "High-risk %" }, min: 0 },
          y1: { position: "right", title: { display: true, text: "SNR (dB)" }, grid: { drawOnChartArea: false } },
        },
      },
    });
  } else {
    $("#trend-chart").parentElement.innerHTML = '<div class="empty"><p>Run an analysis to see trends.</p></div>';
  }

  if (data.latest_risk_counts) {
    const c = data.latest_risk_counts;
    makeChart("risk-chart", {
      type: "doughnut",
      data: { labels: ["Low", "Medium", "High"], datasets: [{ data: [c.Low, c.Medium, c.High], backgroundColor: [COLORS.low, COLORS.med, COLORS.high], borderWidth: 2 }] },
      options: { cutout: "62%", plugins: { legend: { position: "bottom" } } },
    });
  } else {
    $("#risk-chart").parentElement.innerHTML = '<div class="empty"><p>No analysis yet.</p></div>';
  }

  const imp = Object.entries(data.global_importance).sort((a, b) => b[1] - a[1]);
  makeChart("imp-chart", {
    type: "bar",
    data: { labels: imp.map(([f]) => data.feature_labels[f]), datasets: [{ label: "Importance", data: imp.map(([, v]) => v), backgroundColor: COLORS.cobalt, borderRadius: 4 }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } } },
  });

  $("#dash-alerts").innerHTML = data.open_alerts.length
    ? data.open_alerts.map((a) => `<div class="row between" style="padding:8px 0;border-bottom:1px solid var(--line)"><div><span class="badge ${esc(a.severity)}">${esc(a.severity)}</span> <strong>${esc(a.title)}</strong><div class="muted small">${esc(a.message)}</div></div><span class="muted small">${fmtDate(a.created_at)}</span></div>`).join("")
    : '<div class="empty"><p>No open alerts.</p></div>';

  $("#dash-recent").innerHTML = recent.length
    ? `<table><thead><tr><th>Analysis</th><th>Data</th><th class="num-col">Records</th><th class="num-col">High risk</th><th class="num-col">Avg SNR</th><th>Date</th><th></th></tr></thead><tbody>${
      recent.slice().reverse().map((r) => `<tr><td>${esc(r.name)}</td><td>${simBadge(r.is_simulated)}</td><td class="num-col">${fmt(r.n_records, 0)}</td><td class="num-col">${fmt(r.high_risk_pct)}%</td><td class="num-col">${fmt(r.avg_snr_db)} dB</td><td>${fmtDate(r.created_at)}</td><td class="actions"><a class="btn sm" href="/analysis/${r.id}">Open</a></td></tr>`).join("")}</tbody></table>`
    : '<div class="empty"><p>No analyses yet. <a href="/analysis">Run your first analysis</a>.</p></div>';
})();
