"""Train the Random Forest model on the SIMULATED training dataset and save it.

Usage (from the project root):
    python scripts/train_model.py
    python scripts/train_model.py --csv data/my_labelled_data.csv
Outputs: models/spectrum_rf.joblib and models/metrics.json
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spectrum.config import Config  # noqa: E402
from spectrum.data_generator import generate_dataset  # noqa: E402
from spectrum.ml import save_bundle, train_model  # noqa: E402
from spectrum.validation import parse_and_validate  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Train the interference risk model.")
    ap.add_argument("--csv", default=Config.TRAINING_DATA_PATH, help="labelled training CSV")
    ap.add_argument("--out", default=Config.MODEL_PATH, help="output .joblib path")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if csv_path.exists():
        df, report = parse_and_validate(csv_path.read_bytes())
        label = f"{csv_path.name} ({report['rows_valid']} rows)"
    else:
        df = generate_dataset(6000, "mixed_interference", 42)
        label = "Generated simulated dataset (6000 rows)"
    bundle = train_model(df, label)
    save_bundle(bundle, args.out)

    metrics = {"trained_at": bundle["trained_at"], "training_source": label,
               "sklearn_version": bundle["sklearn_version"], **bundle["metrics"],
               "importances": bundle["importances"]}
    metrics_path = Path(args.out).with_name("metrics.json")
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    m = bundle["metrics"]
    print(f"Model saved to {args.out}")
    print(f"accuracy={m['accuracy']:.3f} precision={m['precision_macro']:.3f} "
          f"recall={m['recall_macro']:.3f} f1={m['f1_macro']:.3f} (hold-out, simulated data)")
    print("confusion matrix (rows = actual, cols = predicted; Low/Medium/High):")
    for row in m["confusion_matrix"]:
        print("  ", row)


if __name__ == "__main__":
    main()
