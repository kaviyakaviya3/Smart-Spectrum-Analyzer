"""Start the app on a temporary database, drive every page and button with a real browser
(Playwright + Chromium), report JavaScript errors, and save screenshots to docs/screenshots.

Setup (one time):   pip install playwright && python -m playwright install chromium
Run:                python scripts/capture_screenshots.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
PORT = 5055
BASE = f"http://127.0.0.1:{PORT}"
PASSWORD = "Passw0rd1"


def wait_for_server():
    for _ in range(60):
        try:
            urllib.request.urlopen(BASE + "/login", timeout=1)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("server did not start")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    shutil.copy(ROOT / "models" / "spectrum_rf.joblib", tmp / "model.joblib")
    env = dict(os.environ, DATABASE_PATH=str(tmp / "shots.db"), MODEL_PATH=str(tmp / "model.joblib"),
               PORT=str(PORT), SECRET_KEY="screenshot-run")
    server = subprocess.Popen([sys.executable, str(ROOT / "app.py")], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    problems = []
    try:
        wait_for_server()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.on("pageerror", lambda e: problems.append(f"pageerror {page.url}: {e}"))
            # HTTP 400 responses are expected: this script deliberately submits invalid input.
            page.on("console", lambda m: m.type == "error" and "status of 400" not in m.text
                    and problems.append(f"console {page.url}: {m.text}"))

            def shot(name, full=True):
                page.wait_for_timeout(500)
                page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
                print("saved", name)

            # --- auth pages
            page.goto(BASE + "/login"); shot("01_login", False)
            page.goto(BASE + "/register"); shot("02_register", False)
            page.fill("[name=username]", "demo"); page.fill("[name=email]", "demo@example.com")
            page.fill("[name=password]", PASSWORD); page.fill("[name=confirm_password]", PASSWORD)
            page.click("button[type=submit]"); page.wait_for_url("**/dashboard")
            page.wait_for_selector("#dash-empty:not(.hidden)"); shot("03_dashboard_empty", False)

            # --- datasets: sample, generate, upload valid and invalid files
            page.goto(BASE + "/datasets"); page.wait_for_selector("[data-sample]")
            page.click("[data-sample=balanced]"); page.wait_for_selector("#dataset-table table")
            page.click("[data-sample=congested_2g]"); page.wait_for_timeout(500)
            page.click("[data-sample=unlabeled]"); page.wait_for_timeout(500)
            page.select_option("#scenario-select", "clean_5g"); page.fill("[name=rows]", "500")
            page.click("#generate-form button[type=submit]"); page.wait_for_timeout(800)
            page.set_input_files("#upload-form [name=file]", str(ROOT / "data" / "invalid_example.csv"))
            page.click("#upload-form button[type=submit]"); page.wait_for_selector("#upload-result .callout")
            shot("04_datasets")
            page.set_input_files("#upload-form [name=file]", str(ROOT / "README.md")) if (ROOT / "README.md").exists() else None
            page.click("#upload-form button[type=submit]"); page.wait_for_timeout(600)
            page.goto(BASE + "/datasets"); page.wait_for_selector("#dataset-table table")
            page.click("#dataset-table a[href^='/datasets/']"); page.wait_for_selector(".kpi"); shot("05_dataset_detail")

            # --- analysis
            page.goto(BASE + "/analysis"); page.wait_for_selector("#dataset-select option", state="attached")
            page.select_option("#dataset-select", label=page.eval_on_selector_all(
                "#dataset-select option", "o => o.map(x=>x.textContent).find(t=>t.includes('congested'))"))
            page.fill("[name=name]", "Congested 2.4 GHz scan"); page.click("#run-btn")
            page.wait_for_selector("#spectrum-chart"); page.wait_for_timeout(900); shot("06_analysis_2g")
            page.click("[data-band='5 GHz']") if page.query_selector("[data-band='5 GHz']") else None
            page.click("[data-dist=snr_db]"); page.click("[data-dist=noise_dbm]")
            page.goto(BASE + "/analysis"); page.wait_for_selector("#dataset-select option", state="attached")
            page.select_option("#dataset-select", label=page.eval_on_selector_all(
                "#dataset-select option", "o => o.map(x=>x.textContent).find(t=>t.includes('balanced'))"))
            page.click("#run-btn"); page.wait_for_selector("#spectrum-chart"); page.wait_for_timeout(900)
            page.click("[data-band='5 GHz']"); page.wait_for_timeout(500); shot("07_analysis_5g")

            # --- prediction
            page.goto(BASE + "/predict")
            page.fill("[name=frequency_mhz]", "99999"); page.click("#predict-btn"); page.wait_for_selector(".field-error")
            page.click("[data-example=severe]"); page.click("#predict-btn"); page.wait_for_selector("#contrib-chart")
            page.click("[data-example=clean]"); page.click("#predict-btn"); page.wait_for_timeout(900)
            page.click("[data-example=severe]"); page.click("#predict-btn"); page.wait_for_timeout(2500); shot("08_prediction")

            # --- model and retraining
            page.goto(BASE + "/model"); page.wait_for_selector("#retrain-btn"); shot("09_model")
            page.click("#retrain-btn"); page.click("#confirm-ok"); page.wait_for_selector(".toast.success", timeout=60000)

            # --- alerts
            page.goto(BASE + "/alerts"); page.wait_for_selector("#alert-table table"); shot("10_alerts")
            page.click("[data-act=acknowledged]"); page.wait_for_timeout(500)
            page.click("[data-act=resolved]"); page.wait_for_timeout(500)
            page.fill("#rule-form [name=threshold]", "-60"); page.select_option("#rule-metric", "avg_rssi_dbm")
            page.select_option("#rule-form [name=operator]", "<"); page.click("#rule-form button[type=submit]")
            page.wait_for_timeout(600)
            page.click("[data-toggle]"); page.wait_for_timeout(300)
            page.select_option("#filter-status", "open"); page.wait_for_timeout(400); page.select_option("#filter-status", "")
            page.click("#bulk-ack"); page.wait_for_timeout(400)

            # --- history
            page.goto(BASE + "/history"); page.wait_for_selector("#analysis-table table"); shot("11_history")
            page.click("[data-tab=predictions]"); page.wait_for_selector("#prediction-table table"); shot("12_history_predictions")
            page.click("[data-tab=analyses]")
            with page.expect_download() as dl:
                page.click("a[href$='export/summary.csv']")
            assert dl.value.suggested_filename.endswith("summary.csv")
            page.click("#analysis-table a.btn.primary"); page.wait_for_selector("#spectrum-chart"); page.wait_for_timeout(800)

            # --- signal lab
            page.goto(BASE + "/signal-lab"); page.click("#add-carrier"); page.click("#lab-btn")
            page.wait_for_selector("#lab-peaks table"); page.wait_for_timeout(700); shot("13_signal_lab")

            # --- dashboard with data, profile
            page.goto(BASE + "/dashboard"); page.wait_for_selector("#kpis .kpi"); page.wait_for_timeout(1200); shot("14_dashboard")
            page.goto(BASE + "/profile"); shot("15_profile", False)

            # --- mobile
            m = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mp = m.new_page()
            mp.on("pageerror", lambda e: problems.append(f"mobile pageerror: {e}"))
            mp.goto(BASE + "/login"); mp.fill("[name=identifier]", "demo"); mp.fill("[name=password]", PASSWORD)
            mp.click("button[type=submit]"); mp.wait_for_url("**/dashboard"); mp.wait_for_selector("#kpis .kpi"); mp.wait_for_timeout(1200)
            mp.screenshot(path=str(OUT / "16_mobile_dashboard.png"), full_page=False)
            mp.click("#menu-btn"); mp.wait_for_timeout(400)
            mp.screenshot(path=str(OUT / "17_mobile_menu.png"), full_page=False)
            print("saved mobile shots")
            browser.close()
    finally:
        server.terminate()
        shutil.rmtree(tmp, ignore_errors=True)

    if problems:
        print("\nBROWSER PROBLEMS:")
        for line in problems:
            print(" -", line)
        sys.exit(1)
    print("\nNo browser errors.")


if __name__ == "__main__":
    main()
