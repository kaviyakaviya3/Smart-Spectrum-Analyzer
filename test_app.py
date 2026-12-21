"""Integration tests: auth, CSRF, datasets, analysis, prediction, alerts, history, exports, isolation."""
import io


# ---------------------------------------------------------------- auth

def test_pages_redirect_when_logged_out(anon):
    for path in ["/dashboard", "/datasets", "/analysis", "/predict", "/model", "/alerts", "/history", "/signal-lab", "/profile"]:
        r = anon.get(path)
        assert r.status_code == 302 and "/login" in r.headers["Location"], path
    assert anon.get("/api/datasets").status_code == 401


def test_login_pages_render(anon):
    assert anon.get("/login").status_code == 200
    assert anon.get("/register").status_code == 200


def test_register_validation(anon):
    r = anon.register("ab")  # too short
    assert r.status_code == 400
    assert anon.register("bob", password="short").status_code == 400
    assert anon.register("bob", password="onlyletters").status_code == 400
    assert anon.register("bob").status_code == 302
    anon.c.post("/logout", data={"csrf_token": anon.token})
    assert anon.register("bob").status_code == 400  # duplicate


def test_login_logout_flow(app):
    a = __import__("conftest").Client(app.test_client())
    a.register("carol")
    a.c.post("/logout", data={"csrf_token": a.token})
    assert a.get("/dashboard").status_code == 302
    assert a.login("carol", "wrong-pass1").status_code == 401
    r = a.login("carol")
    assert r.status_code == 302
    assert a.get("/dashboard").status_code == 200
    assert a.login("carol").status_code == 302  # already logged in redirects


def test_open_redirect_blocked(app):
    a = __import__("conftest").Client(app.test_client())
    a.register("dave")
    a.c.post("/logout", data={"csrf_token": a.token})
    a.c.get("/login")
    r = a.c.post("/login?next=https://evil.example", data=dict(csrf_token=a.token, identifier="dave", password="Passw0rd1"))
    assert r.status_code == 302 and "evil.example" not in r.headers["Location"]


def test_csrf_required(client):
    r = client.c.post("/api/datasets/load-sample", json={"sample": "balanced"})
    assert r.status_code == 400
    r = client.c.post("/api/datasets/load-sample", json={"sample": "balanced"}, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 400


def test_security_headers(client):
    r = client.get("/dashboard")
    assert r.headers["X-Frame-Options"] == "DENY" and "Content-Security-Policy" in r.headers


def test_all_pages_render_when_logged_in(client, sample_dataset):
    for path in ["/", "/dashboard", "/datasets", f"/datasets/{sample_dataset}", "/analysis", "/predict",
                 "/model", "/alerts", "/history", "/signal-lab", "/profile"]:
        r = client.get(path, follow_redirects=True)
        assert r.status_code == 200, path


def test_404_pages(client):
    assert client.get("/nope").status_code == 404
    assert client.get("/datasets/999").status_code == 404
    assert client.get("/analysis/999").status_code == 404
    r = client.get("/api/analysis/999")
    assert r.status_code == 404 and "error" in r.json


# ---------------------------------------------------------------- datasets

def test_upload_valid_and_invalid(client):
    good = b"frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz\n2437,-55,-95,20\n5180,-48,-96,80\n2412,-70,-94,20\n"
    r = client.post("/api/datasets/upload", data={"file": (io.BytesIO(good), "mine.csv"), "name": "Mine"},
                    content_type="multipart/form-data")
    assert r.status_code == 201 and r.json["report"]["rows_valid"] == 3
    bad = client.post("/api/datasets/upload", data={"file": (io.BytesIO(b"a,b\n1,2\n"), "x.csv")},
                      content_type="multipart/form-data")
    assert bad.status_code == 400 and bad.json["details"]
    wrong_ext = client.post("/api/datasets/upload", data={"file": (io.BytesIO(good), "x.txt")},
                            content_type="multipart/form-data")
    assert wrong_ext.status_code == 400
    assert client.post("/api/datasets/upload", data={}, content_type="multipart/form-data").status_code == 400
    ds = client.get("/api/datasets").json["datasets"]
    assert len(ds) == 1 and ds[0]["is_simulated"] is False  # uploads are never auto-labelled simulated


def test_shipped_invalid_example_is_partially_rejected(client):
    from pathlib import Path
    raw = (Path(__file__).resolve().parent.parent / "data" / "invalid_example.csv").read_bytes()
    r = client.post("/api/datasets/upload", data={"file": (io.BytesIO(raw), "invalid_example.csv")},
                    content_type="multipart/form-data")
    assert r.status_code == 201 and r.json["report"]["rows_dropped"] == 2


def test_generate_marks_simulated_and_validates(client):
    r = client.post("/api/datasets/generate", json={"scenario": "clean_5g", "rows": 200, "seed": 1})
    assert r.status_code == 201
    assert client.get("/api/datasets").json["datasets"][0]["is_simulated"] is True
    assert client.post("/api/datasets/generate", json={"scenario": "bogus", "rows": 200}).status_code == 400
    assert client.post("/api/datasets/generate", json={"scenario": "balanced", "rows": 5}).status_code == 400
    assert client.post("/api/datasets/generate", json={"scenario": "balanced", "rows": "abc"}).status_code == 400


def test_dataset_download_and_delete(client, sample_dataset):
    r = client.get(f"/datasets/{sample_dataset}/download")
    assert r.status_code == 200 and b"data_source" in r.data and b"simulated" in r.data
    assert client.delete(f"/api/datasets/{sample_dataset}").status_code == 200
    assert client.delete(f"/api/datasets/{sample_dataset}").status_code == 404


# ---------------------------------------------------------------- analysis, history, exports

def test_analysis_history_and_exports(client, sample_dataset):
    r = client.post("/api/analysis/run", json={"dataset_id": sample_dataset, "name": "Run one"})
    assert r.status_code == 201
    aid = r.json["analysis_id"]
    assert r.json["meta"]["is_simulated"] is True and set(r.json["bands"]) == {"2.4 GHz", "5 GHz"}
    assert client.get(f"/analysis/{aid}").status_code == 200
    assert client.get(f"/api/analysis/{aid}").json["meta"]["name"] == "Run one"
    hist = client.get("/api/history").json["analyses"]
    assert len(hist) == 1 and hist[0]["name"] == "Run one"
    rec = client.get(f"/api/analysis/{aid}/export/records.csv")
    assert rec.status_code == 200 and rec.mimetype == "text/csv" and rec.data.count(b"\n") == 1501
    assert b"predicted_risk" in rec.data
    summ = client.get(f"/api/analysis/{aid}/export/summary.csv")
    assert b"SIMULATED" in summ.data
    assert b"analysis_id" in client.get("/api/history/export.csv").data
    # Deleting the dataset keeps the analysis; deleting the analysis removes it.
    client.delete(f"/api/datasets/{sample_dataset}")
    assert client.get(f"/api/analysis/{aid}").status_code == 200
    assert client.delete(f"/api/analysis/{aid}").status_code == 200
    assert client.get(f"/api/analysis/{aid}").status_code == 404


def test_analysis_errors(client):
    assert client.post("/api/analysis/run", json={"dataset_id": 12345}).status_code == 404
    assert client.post("/api/analysis/run", json={}).status_code == 400
    assert client.post("/api/analysis/run", data="not json").status_code in (400, 415)


def test_unlabelled_dataset_gets_predictions(client):
    r = client.post("/api/datasets/load-sample", json={"sample": "unlabeled"})
    res = client.post("/api/analysis/run", json={"dataset_id": r.json["id"]})
    assert res.status_code == 201 and "label_agreement" not in res.json


# ---------------------------------------------------------------- prediction

SEVERE = dict(frequency_mhz=2412, rssi_dbm=-80, noise_dbm=-82, bandwidth_mhz=40,
              channel_utilization_pct=88, overlapping_signals=11, retry_rate_pct=38)


def test_predict_creates_alert_for_high_risk(client):
    r = client.post("/api/predict", json=SEVERE)
    assert r.status_code == 201 and r.json["predicted_risk"] == "High" and r.json["alert_id"]
    alerts = client.get("/api/alerts").json
    assert alerts["counts"]["open"] == 1 and alerts["alerts"][0]["category"] == "prediction"
    r2 = client.post("/api/predict", json=dict(SEVERE, create_alert=False))
    assert "alert_id" not in r2.json
    assert len(client.get("/api/predictions").json["predictions"]) == 2
    assert b"predicted_risk" in client.get("/api/predictions/export.csv").data


def test_predict_validation(client):
    assert client.post("/api/predict", json=dict(SEVERE, rssi_dbm=50)).status_code == 400
    assert client.post("/api/predict", json=dict(SEVERE, noise_dbm="abc")).json["field"] == "noise_dbm"
    bad = dict(SEVERE)
    del bad["frequency_mhz"]
    assert client.post("/api/predict", json=bad).status_code == 400
    assert client.post("/api/predict", json=dict(SEVERE, rssi_dbm=float("nan"))).status_code == 400


def test_prediction_delete(client):
    pid = client.post("/api/predict", json=SEVERE).json["prediction_id"]
    assert client.delete(f"/api/predictions/{pid}").status_code == 200
    assert client.delete(f"/api/predictions/{pid}").status_code == 404


# ---------------------------------------------------------------- alerts and rules

def test_rules_trigger_alerts_after_analysis(client):
    ds = client.post("/api/datasets/load-sample", json={"sample": "congested_2g"}).json["id"]
    res = client.post("/api/analysis/run", json={"dataset_id": ds}).json
    assert res["alerts_triggered"], "default rules should fire on a congested dataset"
    counts = client.get("/api/alerts").json["counts"]
    assert counts["open"] == len(res["alerts_triggered"])


def test_alert_lifecycle_and_bulk_actions(client):
    client.post("/api/predict", json=SEVERE)
    aid = client.get("/api/alerts").json["alerts"][0]["id"]
    assert client.post(f"/api/alerts/{aid}/status", json={"status": "acknowledged"}).status_code == 200
    assert client.get("/api/alerts?status=acknowledged").json["alerts"][0]["id"] == aid
    assert client.post(f"/api/alerts/{aid}/status", json={"status": "bogus"}).status_code == 400
    assert client.post("/api/alerts/bulk", json={"action": "resolve_all"}).status_code == 200
    assert client.get("/api/alerts").json["counts"]["resolved"] == 1
    assert client.post("/api/alerts/bulk", json={"action": "delete_resolved"}).status_code == 200
    assert client.get("/api/alerts").json["alerts"] == []
    assert client.post("/api/alerts/bulk", json={"action": "nope"}).status_code == 400


def test_rule_crud(client):
    assert len(client.get("/api/alert-rules").json["rules"]) == 3  # defaults
    r = client.post("/api/alert-rules", json={"metric": "avg_rssi_dbm", "operator": "<", "threshold": -70, "severity": "info"})
    assert r.status_code == 201
    rid = r.json["id"]
    assert client.post(f"/api/alert-rules/{rid}/toggle", json={}).json["enabled"] is False
    assert client.delete(f"/api/alert-rules/{rid}").status_code == 200
    assert client.post("/api/alert-rules", json={"metric": "bad", "operator": "<", "threshold": 1, "severity": "info"}).status_code == 400
    assert client.post("/api/alert-rules", json={"metric": "avg_snr_db", "operator": "<", "threshold": "x", "severity": "info"}).status_code == 400


# ---------------------------------------------------------------- model, lab, dashboard, profile

def test_model_info_and_retrain(client, sample_dataset):
    info = client.get("/api/model").json
    assert info["can_retrain"] and len(info["metrics"]["confusion_matrix"]) == 3
    r = client.post("/api/model/retrain", json={"source": "dataset", "dataset_id": sample_dataset})
    assert r.status_code == 200 and len(r.json["runs"]) == 2
    assert client.post("/api/model/retrain", json={"source": "default"}).status_code == 200
    assert client.post("/api/model/retrain", json={"source": "dataset", "dataset_id": 999}).status_code == 404
    assert client.post("/api/model/retrain", json={"source": "x"}).status_code == 400


def test_retrain_rejects_unlabelled_dataset(client):
    ds = client.post("/api/datasets/load-sample", json={"sample": "unlabeled"}).json["id"]
    assert client.post("/api/model/retrain", json={"source": "dataset", "dataset_id": ds}).status_code == 422


def test_only_admin_can_retrain(app, client):
    other = __import__("conftest").Client(app.test_client())
    other.register("second")
    assert other.post("/api/model/retrain", json={"source": "default"}).status_code == 403
    assert other.get("/api/model").json["can_retrain"] is False


def test_signal_lab(client):
    body = {"sample_rate_mhz": 40, "duration_us": 400, "noise_power_dbm": -95, "seed": 1,
            "carriers": [{"offset_mhz": -8, "snr_db": 25}, {"offset_mhz": 3, "snr_db": 15}]}
    r = client.post("/api/signal-lab/run", json=body)
    assert r.status_code == 200 and len(r.json["peaks"]) == 2 and r.json["simulated"]
    assert client.post("/api/signal-lab/run", json=dict(body, carriers=[])).status_code == 400
    assert client.post("/api/signal-lab/run", json=dict(body, sample_rate_mhz=1000)).status_code == 400
    assert client.post("/api/signal-lab/run", json=dict(body, carriers=[{"offset_mhz": 99, "snr_db": 20}])).status_code == 400


def test_dashboard_data(client, sample_dataset):
    client.post("/api/analysis/run", json={"dataset_id": sample_dataset})
    d = client.get("/api/dashboard").json
    assert d["kpis"]["datasets"] == 1 and d["kpis"]["analyses"] == 1 and d["latest_risk_counts"]


def test_password_change_and_account_delete(app, client):
    assert client.post("/api/profile/password", json={"current_password": "bad", "new_password": "Newpass12", "confirm_password": "Newpass12"}).status_code == 400
    assert client.post("/api/profile/password", json={"current_password": "Passw0rd1", "new_password": "weak", "confirm_password": "weak"}).status_code == 400
    assert client.post("/api/profile/password", json={"current_password": "Passw0rd1", "new_password": "Newpass12", "confirm_password": "Newpass12"}).status_code == 200
    assert client.post("/api/profile/delete", json={"password": "wrong"}).status_code == 400
    assert client.post("/api/profile/delete", json={"password": "Newpass12"}).status_code == 200
    assert client.get("/api/datasets").status_code == 401


def test_users_cannot_see_each_others_data(app, client, sample_dataset):
    aid = client.post("/api/analysis/run", json={"dataset_id": sample_dataset}).json["analysis_id"]
    other = __import__("conftest").Client(app.test_client())
    other.register("mallory")
    assert other.get("/api/datasets").json["datasets"] == []
    assert other.get(f"/datasets/{sample_dataset}").status_code == 404
    assert other.get(f"/datasets/{sample_dataset}/download").status_code == 404
    assert other.delete(f"/api/datasets/{sample_dataset}").status_code == 404
    assert other.post("/api/analysis/run", json={"dataset_id": sample_dataset}).status_code == 404
    assert other.get(f"/api/analysis/{aid}").status_code == 404
    assert other.get(f"/analysis/{aid}").status_code == 404
    assert other.get(f"/api/analysis/{aid}/export/records.csv").status_code == 404
    assert other.delete(f"/api/analysis/{aid}").status_code == 404


def test_model_autorebuilds_if_file_corrupt(tmp_path):
    from spectrum import create_app, ml
    bad = tmp_path / "bad.joblib"
    bad.write_bytes(b"not a model")
    ml._cache.update(path=None, bundle=None)
    app = create_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "x.db"), "MODEL_PATH": str(bad)})
    with app.app_context():
        assert ml.load_bundle(str(bad))["metrics"]["accuracy"] > 0.7
