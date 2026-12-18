"""Turn a real strip photo into a regression test case.

  python scripts/capture_case.py photos/dolo_glare.jpg

Runs Textract once on the photo and saves its lines to tests/cases/dolo_glare.json with an
"expect" block full of TODOs. Fill in what the strip really says. The test in
tests/test_real_cases.py fails until the engine reads it correctly, which is the point:
write the failing case first, then change the matching rules.
"""
import argparse
import json
import pathlib
import sys

import boto3

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from dawai_engine.textract_adapter import lines_from_textract  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("photo")
    p.add_argument("--name", help="case name (default: photo file name)")
    a = p.parse_args()
    photo = pathlib.Path(a.photo)
    name = a.name or photo.stem
    resp = boto3.client("textract").detect_document_text(Document={"Bytes": photo.read_bytes()})
    lines = lines_from_textract(resp)
    case = {
        "photo": photo.name,
        "lines": [{"text": l.text, "height": l.height, "confidence": l.confidence, "box": l.box} for l in lines],
        "expect": {
            "ingredients": ["TODO e.g. paracetamol"],
            "expiry": "TODO MM/YYYY, or null if no expiry is printed",
            "name_contains": "TODO e.g. Dolo 650",
        },
    }
    out = ROOT / "tests" / "cases" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(case, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out} with {len(lines)} lines. Fill in 'expect', then run pytest.")
    for l in lines:
        print(f"  {l.height:.3f}  {l.confidence:5.1f}  {l.text}")


if __name__ == "__main__":
    main()
