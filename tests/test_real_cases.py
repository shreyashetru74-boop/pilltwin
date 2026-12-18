"""Regression tests from real strip photos (made with scripts/capture_case.py).

Each tests/cases/*.json holds Textract's lines for one real photo and what the strip
really says. A case whose 'expect' still contains TODO fails on purpose.
"""
import json
from pathlib import Path

import pytest

from dawai_engine import MedicineDB, OcrLine, analyse_strip

HERE = Path(__file__).parent
CASES = sorted((HERE / "cases").glob("*.json"))
FULL = HERE.parent / "src" / "medicines.jsonl.gz"


@pytest.fixture(scope="module")
def full_db():
    return MedicineDB.from_compact(str(FULL))


@pytest.mark.skipif(not CASES, reason="no real-photo cases yet: run scripts/capture_case.py")
@pytest.mark.parametrize("path", CASES, ids=[p.stem for p in CASES])
def test_real_strip(path, full_db):
    case = json.loads(path.read_text(encoding="utf-8"))
    expect = case["expect"]
    if "TODO" in json.dumps(expect):
        pytest.fail(f"{path.name}: fill in 'expect' with what the strip really says")
    lines = [OcrLine(l["text"], l["height"], l["confidence"], tuple(l["box"]) if l.get("box") else None)
             for l in case["lines"]]
    s = analyse_strip("S1", lines, full_db)

    assert sorted(s.keys) == sorted(expect["ingredients"]), f"read {sorted(s.keys)}; lines: {[l.text for l in lines]}"
    got_exp = f"{s.expiry.month:02d}/{s.expiry.year}" if s.expiry else None
    assert got_exp == expect["expiry"]
    if expect.get("name_contains"):
        assert expect["name_contains"].lower() in s.display_name.lower()
