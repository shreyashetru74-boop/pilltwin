"""Shrink the Indian medicine CSV to the four columns the engine needs, as gzip JSON lines.

Usage:
  python scripts/build_db.py DATA/indian_medicine_data.csv src/medicines.jsonl.gz
  python scripts/build_db.py DATA/indian_medicine_data.csv tests/fixtures/sample_db.csv --sample 3000

Dataset: github.com/junioralive/Indian-Medicine-Dataset (MIT licence). Credit it in the README.
"""
import argparse
import csv
import gzip
import json
import random

KEEP = ["name", "short_composition1", "short_composition2", "Is_discontinued"]
DEMO_BRANDS = ("dolo 650", "calpol 650", "crocin", "combiflam", "sinarest new", "pan 40",
               "pantocid 40", "glycomet 500", "telma 40", "ecosprin 75", "augmentin 625",
               "azithral 500", "allegra 120", "saridon", "metadoc", "vitamin")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("--sample", type=int, default=0, help="write a small CSV fixture instead")
    a = p.parse_args()

    with open(a.src, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if a.sample:
        random.seed(7)
        demo = [r for r in rows if r["name"].lower().startswith(DEMO_BRANDS)]
        rest = random.sample(rows, a.sample)
        with open(a.dst, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=KEEP, extrasaction="ignore")
            w.writeheader()
            w.writerows(demo + rest)
        print(f"wrote {len(demo) + len(rest)} rows to {a.dst}")
        return

    with gzip.open(a.dst, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps([r["name"], r["short_composition1"], r["short_composition2"],
                                r["Is_discontinued"].strip().upper() == "TRUE"]) + "\n")
    print(f"wrote {len(rows)} rows to {a.dst}")


if __name__ == "__main__":
    main()
