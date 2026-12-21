"use strict";
/* Model page: metrics, confusion matrix, feature importance, training history, retraining (admin). */
(function () {
  const body = $("#model-body");

  async function load() {
    try { render(await api("/api/model")); } catch (e) { body.innerHTML = ""; reportError(e); }
  }

  function matrixHtml(cm, classes) {
    const max = Math.max(...cm.flat(), 1);
    let h = '<div class="matrix"><div></div>' + classes.map((c) => `<div class="hdr">Pred. ${c}</div>`).join("");
    cm.forEach((row, i) => {
      h += `<div class="hdr rowhdr">Actual ${classes[i]}</div>`;
      row.forEach((v, j) => {
        const a = (v / max), diag = i === j;
        const bg = diag ? `rgba(37,99,235,${0.15 + 0.75 * a})` : `rgba(208,58,58,${0.05 + 0.6 * a})`;
        h += `<div class="cell" style="background:${bg};color:${a > .55 ? "#fff" : "#0f1e36"}">${v}</div>`;
      });
    });
    return h + "</div>";
  }

  function render(d) {
    const m = d.metrics;
    body.innerHTML = `
      <div class="grid cols-4">
        ${kpi("Accuracy", fmt(m.accuracy * 100), "%", "Hold-out test split")}
        ${kpi("Precision (macro)", fmt(m.precision_macro * 100), "%")}
        ${kpi("Recall (macro)", fmt(m.recall_macro * 100), "%")}
        ${kpi("F1-score (macro)", fmt(m.f1_macro * 100), "%", "5-fold CV accuracy " + fmt(m.cv_accuracy_mean * 100) + " ± " + fmt(m.cv_accuracy_std * 100) + "%")}
      </div>
      <div class="grid cols-2 mt">
        <div class="card"><div class="card-head"><div><h2>Confusion matrix</h2><p class="muted small">Rows are actual labels, columns are predictions (${fmt(m.n_test, 0)} test rows)</p></div></div>${matrixHtml(m.confusion_matrix, m.classes)}</div>
        <div class="card"><div class="card-head"><h2>Per-class results</h2></div>
          <div class="table-wrap"><table><thead><tr><th>Class</th><th class="num-col">Precision</th><th class="num-col">Recall</th><th class="num-col">F1-score</th><th class="num-col">Support</th></tr></thead><tbody>${m.classes.map((c) => { const p = m.per_class[c]; return `<tr><td>${riskBadge(c)}</td><td class="num-col">${fmt(p.precision * 100)}%</td><td class="num-col">${fmt(p.recall * 100)}%</td><td class="num-col">${fmt(p.f1 * 100)}%</td><td class="num-col">${p.support}</td></tr>`; }).join("")}</tbody></table></div>
          <p class="muted small mt">Trained ${esc(d.trained_at)} on ${fmt(d.n_samples, 0)} rows (${esc(d.training_source)}). Label counts: ${m.classes.map((c) => `${c} ${d.label_distribution[c]}`).join(", ")}. scikit-learn ${esc(d.sklearn_version)}.</p></div>
      </div>
      <div class="card mt"><div class="card-head"><div><h2>Feature importance</h2><p class="muted small">Impurity importance is computed while training. Permutation importance measures the accuracy lost on the test split when a feature is shuffled.</p></div></div>
        <div class="chart-box"><canvas id="imp-chart"></canvas></div></div>
      <div class="grid cols-2 mt">
        <div class="card"><div class="card-head"><h2>Training history</h2></div><div class="table-wrap">${d.runs.length ? `<table><thead><tr><th>#</th><th>Source</th><th class="num-col">Rows</th><th class="num-col">Accuracy</th><th class="num-col">F1</th><th>Date</th></tr></thead><tbody>${d.runs.map((r) => `<tr><td>${r.id}</td><td class="wrap">${esc(r.training_source)}</td><td class="num-col">${fmt(r.n_samples, 0)}</td><td class="num-col">${fmt(r.accuracy * 100)}%</td><td class="num-col">${fmt(r.f1_macro * 100)}%</td><td>${fmtDate(r.created_at)}</td></tr>`).join("")}</tbody></table>` : '<div class="empty"><p>No runs recorded.</p></div>'}</div></div>
        <div class="card" id="retrain-card"></div>
      </div>`;
    const imp = d.importances, order = Object.entries(imp.impurity).sort((a, b) => b[1] - a[1]).map(([f]) => f);
    makeChart("imp-chart", { type: "bar", data: { labels: order.map((f) => d.feature_labels[f]), datasets: [
      { label: "Impurity importance", data: order.map((f) => imp.impurity[f]), backgroundColor: COLORS.cobalt, borderRadius: 4 },
      { label: "Permutation importance", data: order.map((f) => imp.permutation[f]), backgroundColor: COLORS.sky, borderRadius: 4 },
    ] } });
    renderRetrain(d);
  }

  async function renderRetrain(d) {
    const card = $("#retrain-card");
    if (!d.can_retrain) {
      card.innerHTML = '<h2>Retrain model</h2><p class="muted mt">The model is shared by all accounts, so only the administrator (the first registered account) can retrain it.</p>';
      return;
    }
    let sets = [];
    try { sets = (await api("/api/datasets")).datasets.filter((x) => x.has_labels); } catch (e) { reportError(e); }
    card.innerHTML = `<h2>Retrain model</h2><p class="muted small">Retraining replaces the shared model for every account.</p>
      <form id="retrain-form" class="form mt" novalidate>
        <label>Training data<select name="source" id="train-source"><option value="default">Bundled simulated training set (6,000 rows)</option>${sets.length ? '<option value="dataset">One of my labelled datasets</option>' : ""}</select></label>
        <label id="train-ds-wrap" class="hidden">Dataset<select name="dataset_id">${sets.map((x) => `<option value="${x.id}">${esc(x.name)} (${fmt(x.row_count, 0)} rows)</option>`).join("")}</select></label>
        <button class="btn primary" type="submit" id="retrain-btn">Retrain model</button>
      </form>`;
    $("#train-source").addEventListener("change", (e) => $("#train-ds-wrap").classList.toggle("hidden", e.target.value !== "dataset"));
    $("#retrain-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = ev.currentTarget;
      if (!(await confirmDialog("Retrain the shared model now? Earlier analyses keep their stored results.", "Retrain"))) return;
      try {
        const r = await withBusy($("#retrain-btn"), () => api("/api/model/retrain", { method: "POST", json: { source: f.source.value, dataset_id: f.dataset_id ? f.dataset_id.value : undefined } }));
        toast(r.message, "success"); render(r);
      } catch (e) { reportError(e); }
    });
  }
  load();
})();
