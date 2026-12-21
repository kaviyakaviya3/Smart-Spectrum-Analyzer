/* Shared helpers: API calls with CSRF, toasts, confirm dialog, formatting, Chart.js defaults. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const COLORS = {
  cobalt: "#2563eb", sky: "#38bdf8", navy: "#0b1d3a", low: "#0e9f6e", med: "#e0a100", high: "#d03a3a",
  grid: "#e3eaf4", text: "#3b4a63", slate: "#8aa0c2",
};
const RISK_COLOR = { Low: COLORS.low, Medium: COLORS.med, High: COLORS.high };

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmt(value, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "–";
  return Number(value).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function pct(value, digits = 0) { return value === null || value === undefined ? "–" : fmt(value * 100, digits) + "%"; }
function riskBadge(risk) { return `<span class="badge ${esc(String(risk).toLowerCase())}">${esc(risk)}</span>`; }
function simBadge(isSim) { return isSim ? '<span class="badge sim">Simulated</span>' : '<span class="badge user">User data</span>'; }
function fmtDate(s) { return s ? esc(String(s).replace("T", " ").slice(0, 16)) : "–"; }

class ApiError extends Error {
  constructor(message, status, details, field) { super(message); this.status = status; this.details = details || []; this.field = field; }
}

/** fetch wrapper: sends CSRF token, parses JSON, throws ApiError with a readable message. */
async function api(url, { method = "GET", json, form } = {}) {
  const headers = { "X-CSRF-Token": $('meta[name="csrf-token"]').content, Accept: "application/json" };
  const opts = { method, headers, credentials: "same-origin" };
  if (json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(json); }
  if (form) opts.body = form;
  let resp;
  try { resp = await fetch(url, opts); } catch (e) { throw new ApiError("Cannot reach the server. Check your connection.", 0); }
  if (resp.status === 401) { window.location.href = "/login"; throw new ApiError("Please sign in.", 401); }
  let data = null;
  try { data = await resp.json(); } catch (e) { /* non-JSON response */ }
  if (!resp.ok) throw new ApiError((data && data.error) || `Request failed (${resp.status}).`, resp.status, data && data.details, data && data.field);
  return data;
}

function toast(message, type = "info") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), type === "error" ? 7000 : 4000);
}

function confirmDialog(message, okText = "Confirm") {
  const dlg = $("#confirm-dialog");
  $("#confirm-text").textContent = message;
  $("#confirm-ok").textContent = okText;
  return new Promise((resolve) => {
    dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true });
    dlg.returnValue = "cancel";
    dlg.showModal();
  });
}

/** Disable a button and show a spinner while an async action runs. */
async function withBusy(button, fn) {
  const original = button.innerHTML;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Working…';
  try { return await fn(); } finally { button.disabled = false; button.innerHTML = original; }
}

function reportError(err) { toast(err.message || "Something went wrong.", "error"); }

/** Chart.js defaults to match the theme. */
if (window.Chart) {
  Chart.defaults.font.family = '"Segoe UI", system-ui, sans-serif';
  Chart.defaults.color = COLORS.text;
  Chart.defaults.borderColor = COLORS.grid;
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation.duration = 350;
}
const _charts = {};
/** Create (or replace) a chart on canvas `id`. */
function makeChart(id, config) {
  if (_charts[id]) _charts[id].destroy();
  const canvas = document.getElementById(id);
  if (!canvas) return null;
  _charts[id] = new Chart(canvas.getContext("2d"), config);
  return _charts[id];
}

/** Mobile navigation drawer. */
(function navDrawer() {
  const btn = $("#menu-btn"), scrim = $("#scrim");
  if (!btn) return;
  const set = (open) => { document.body.classList.toggle("nav-open", open); btn.setAttribute("aria-expanded", String(open)); };
  btn.addEventListener("click", () => set(!document.body.classList.contains("nav-open")));
  scrim.addEventListener("click", () => set(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
})();

/** Keep the sidebar alert badge in sync after alert changes. */
function setAlertBadge(count) {
  let badge = $("#nav-alert-badge");
  const link = $$(".nav-link").find((a) => a.getAttribute("href") === "/alerts");
  if (count > 0) {
    if (!badge && link) { badge = document.createElement("span"); badge.className = "nav-badge"; badge.id = "nav-alert-badge"; link.appendChild(badge); }
    if (badge) badge.textContent = count;
  } else if (badge) { badge.remove(); }
}

/** Simple tab switcher: buttons[data-tab] toggle panels[data-panel]. */
function initTabs(root, onChange) {
  const tabs = $$("[data-tab]", root), panels = $$("[data-panel]", root);
  tabs.forEach((t) => t.addEventListener("click", () => {
    tabs.forEach((x) => x.classList.toggle("active", x === t));
    panels.forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== t.dataset.tab));
    if (onChange) onChange(t.dataset.tab);
  }));
}

function kpi(label, value, unit = "", sub = "", cls = "") {
  return `<div class="card kpi ${cls}"><div class="label">${esc(label)}</div><div class="value">${value}<span class="unit">${esc(unit)}</span></div>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>`;
}
