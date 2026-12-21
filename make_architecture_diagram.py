"""Draw docs/architecture.png with matplotlib (run from the project root)."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent.parent / "docs" / "architecture.png"
NAVY, COBALT, SKY, PAPER, INK = "#0b1d3a", "#2563eb", "#38bdf8", "#f3f6fb", "#0f1e36"

fig, ax = plt.subplots(figsize=(14, 8.2))
ax.set_xlim(0, 14); ax.set_ylim(0, 8.2); ax.axis("off")
fig.patch.set_facecolor("white")


def box(x, y, w, h, title, lines, fill=PAPER, edge=COBALT, title_color=NAVY):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", fc=fill, ec=edge, lw=1.6))
    ax.text(x + w / 2, y + h - 0.28, title, ha="center", va="center", fontsize=11, fontweight="bold", color=title_color)
    for i, line in enumerate(lines):
        ax.text(x + 0.18, y + h - 0.66 - i * 0.3, line, ha="left", va="center", fontsize=8.6,
                color="white" if fill == NAVY else INK)


def arrow(x1, y1, x2, y2, label=None, both=False):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="<|-|>" if both else "-|>", mutation_scale=14, lw=1.6, color=NAVY))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.16, label, ha="center", fontsize=8, color=NAVY)


ax.text(7, 7.85, "Smart Spectrum Analyzer - architecture", ha="center", fontsize=15, fontweight="bold", color=NAVY)

box(0.3, 4.3, 3.4, 3.0, "Browser (frontend)", [
    "Jinja2 templates + CSS (dark blue/white)", "common.js: fetch + CSRF, toasts", "Page scripts per screen",
    "Chart.js: spectrum, channels, risk,", "  distributions, importance, trend", "Sidebar nav, responsive layout"], fill=NAVY, edge=NAVY, title_color="white")
box(4.5, 4.3, 5.0, 3.0, "Flask application (spectrum/)", [
    "auth.py       register, login, throttle, sessions", "pages.py      HTML routes (login required)",
    "api.py        JSON API, validation, exports", "services.py   datasets, analysis run, alert rules",
    "validation.py CSV checks and cleaning", "CSRF token, security headers, error handlers"])
box(10.3, 4.3, 3.4, 3.0, "Analytics layer", [
    "signal_processing.py  (NumPy, SciPy)", " spectrum, Savitzky-Golay, find_peaks,", " Welch PSD, occupancy, SNR stats",
    "ml.py  (scikit-learn)", " Random Forest, metrics, importance,", " per-prediction explanation"])
box(4.5, 0.4, 5.0, 2.8, "SQLite database", [
    "users, datasets, signal_records", "analyses, analysis_results", "predictions, alert_rules, alerts",
    "model_runs", "Path: DATABASE_PATH (instance/spectrum.db)"], fill="white")
box(10.3, 0.4, 3.4, 2.8, "Files on disk", [
    "models/spectrum_rf.joblib", "models/metrics.json", "data/*.csv  (SIMULATED samples)",
    "scripts/: generate, train, screenshots"], fill="white")
box(0.3, 0.4, 3.4, 2.8, "Data sources", [
    "CSV upload (validated)", "Built-in simulator", " data_generator.py", "Sample files in /data",
    "All generated data is labelled", "simulated"], fill="white", edge=SKY)

arrow(3.7, 5.8, 4.5, 5.8, "HTTP", both=True)
arrow(9.5, 5.8, 10.3, 5.8, "calls", both=True)
arrow(7.0, 4.3, 7.0, 3.2, "SQL", both=True)
arrow(12.0, 4.3, 12.0, 3.2, "load / save model")
arrow(3.7, 1.8, 4.5, 1.8, "records")
arrow(2.0, 3.2, 2.0, 4.3, "uploads")
plt.savefig(OUT, dpi=160, bbox_inches="tight", facecolor="white")
print("wrote", OUT)
