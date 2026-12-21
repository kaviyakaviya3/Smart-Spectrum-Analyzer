"""Generate the SIMULATED sample datasets shipped in /data.

Usage (from the project root):
    python scripts/generate_dataset.py                       # regenerate all shipped files
    python scripts/generate_dataset.py --scenario clean_5g --rows 500 --seed 5 --out data/my_set.csv
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spectrum.data_generator import SAMPLE_FILES, SCENARIOS, generate_dataset  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Generate SIMULATED wireless scan datasets.")
    ap.add_argument("--scenario", choices=list(SCENARIOS))
    ap.add_argument("--rows", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-labels", action="store_true", help="omit the interference_level column")
    ap.add_argument("--out", help="output CSV path (custom generation)")
    args = ap.parse_args()

    data_dir = ROOT / "data"
    data_dir.mkdir(exist_ok=True)

    if args.scenario:
        out = Path(args.out) if args.out else data_dir / f"custom_{args.scenario}.csv"
        generate_dataset(args.rows, args.scenario, args.seed, not args.no_labels).to_csv(out, index=False)
        print(f"Wrote {out} ({args.rows} simulated rows)")
        return

    # Default: rebuild every file shipped with the project.
    generate_dataset(6000, "mixed_interference", 42).to_csv(data_dir / "training_dataset_simulated.csv", index=False)
    print("Wrote data/training_dataset_simulated.csv (6000 rows, used for model training)")
    for _key, (fname, scenario, rows, seed, labels, _desc) in SAMPLE_FILES.items():
        generate_dataset(rows, scenario, seed, labels).to_csv(data_dir / fname, index=False)
        print(f"Wrote data/{fname} ({rows} rows)")
    # A deliberately broken file to demonstrate upload validation.
    (data_dir / "invalid_example.csv").write_text(
        "frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz,channel_utilization_pct\n"
        "2437,-55,-95,20,40\n"
        "abc,-60,-95,20,30\n"
        "2462,-300,-95,20,30\n"
        "5180,-48,-96,80,12\n"
        "2412,-70,-94,20,\n", encoding="utf-8")
    print("Wrote data/invalid_example.csv (contains invalid rows on purpose)")


if __name__ == "__main__":
    main()
