import os
from datetime import date
from pathlib import Path

import pytest

from dawai_engine import MedicineDB, OcrLine, analyse_cabinet, analyse_strip
from dawai_engine.messages import UnsafeOutput, all_clear, assert_safe, render
from dawai_engine.text import canonical_ingredient, clean_ocr_line, parse_expiry
from dawai_engine.textract_adapter import lines_from_textract

HERE = Path(__file__).parent
TODAY = date(2026, 12, 17)


@pytest.fixture(scope="session")
def db():
    return MedicineDB.from_csv(str(HERE / "fixtures" / "sample_db.csv"))


def strip(brand, *body, exp=None, conf=98.0):
    """A strip as Textract would see it: brand line is the tallest text."""
    lines = [OcrLine(brand, height=0.12, confidence=conf)]
    lines += [OcrLine(t, height=0.03, confidence=conf) for t in body]
    if exp:
        lines.append(OcrLine(exp, height=0.02, confidence=conf))
    return lines


DOLO = strip("DOLO-650", "Paracetamol Tablets IP 650 mg", "Each uncoated tablet contains:",
             "Paracetamol IP 650 mg", "B.No. DOBS3975", "MFG. 01/2025", exp="EXP. 12/2027")
CALPOL_EXPIRED = strip("Calpol 650", "Paracetamol Tablets IP", "Each tablet contains: Paracetamol IP 650 mg",
                       "MFG. 04/2024", exp="EXP. 03/2026")
CROCIN_650 = strip("Crocin 650", "Paracetamol Tablets IP 650 mg", exp="EXP 08/27")  # not in the dataset
COMBIFLAM = strip("COMBIFLAM", "Ibuprofen and Paracetamol Tablets IP",
                  "Each film coated tablet contains: Ibuprofen IP 400 mg Paracetamol IP 325 mg",
                  exp="Exp.Dt.: MAR.2028")
PAN40_NOISY = strip("PAN 4O", "Gastro-resistant", exp="EXP. 05/2028")  # OCR read 0 as O
JUNK = strip("~~ ##", "illegible", conf=40.0)


# ----------------------------------------------------------------------------- text rules
def test_canonical_ingredient_collapses_salt_forms_and_spellings():
    assert canonical_ingredient("Paracetamol IP") == "paracetamol"
    assert canonical_ingredient("Metformin Hydrochloride") == "metformin"
    assert canonical_ingredient("Chlorpheniramine Maleate") == "chlorpheniramine"
    assert canonical_ingredient("Potassium Clavulanate") == "clavulanic acid"
    assert canonical_ingredient("Amoxicillin") == canonical_ingredient("Amoxycillin")
    assert canonical_ingredient("Sodium Chloride") == "sodium chloride"  # salt word is the ingredient


def test_ocr_number_fix_does_not_damage_words():
    assert clean_ocr_line("DOLO 65O") == "DOLO 650"
    assert clean_ocr_line("65Omg") == "650mg"
    assert clean_ocr_line("Vitamin B12 10ml Oil") == "Vitamin B12 10ml Oil"


@pytest.mark.parametrize("text,month,year", [
    ("EXP. 12/2027", 12, 2027),
    ("EXP 08/27", 8, 2027),
    ("Exp.Dt.: MAR.2028", 3, 2028),
    ("Use before 11-2027", 11, 2027),
    ("EXPIRY DATE: Sept 2026", 9, 2026),
])
def test_expiry_formats(text, month, year):
    e = parse_expiry(["MFG. 01/2020", text])
    assert (e.month, e.year) == (month, year)


def test_manufacturing_date_is_never_read_as_expiry():
    assert parse_expiry(["MFG. 01/2020", "B.No. X123"]) is None


def test_expiry_is_end_of_month():
    e = parse_expiry(["EXP 12/2026"])
    assert not e.is_expired(date(2026, 12, 31))
    assert e.is_expired(date(2027, 1, 1))


# ----------------------------------------------------------------------------- one strip
def test_label_composition_is_primary_and_agrees_with_brand(db):
    s = analyse_strip("S1", DOLO, db)
    assert s.keys == {"paracetamol"}
    assert s.source == "label+brand"
    assert s.confidence == "high"
    assert s.display_name == "Dolo 650 Tablet"


def test_brand_missing_from_dataset_still_identified_from_label(db):
    s = analyse_strip("S1", CROCIN_650, db)
    assert s.keys == {"paracetamol"}
    assert s.source == "label"


def test_combination_product_lists_every_printed_ingredient(db):
    s = analyse_strip("S1", COMBIFLAM, db)
    assert s.keys == {"ibuprofen", "paracetamol"}
    assert {i.strength for i in s.ingredients} == {"400mg", "325mg"}


def test_brand_only_match_with_ocr_noise(db):
    s = analyse_strip("S1", PAN40_NOISY, db)
    assert s.source == "brand"
    assert s.keys == {"pantoprazole"}
    assert s.confidence in {"medium", "low"}


def test_strength_number_must_agree(db):
    s = analyse_strip("S1", strip("Calpol 500"), db)
    assert s.brand_match is None or "650" not in s.brand_match.medicine.name


def test_ocr_junk_is_never_an_ingredient(db):
    s = analyse_strip("S1", strip("Batch Xq", "Excipients q.s. 20 mg", "Colour Sunset Yellow 2 mg"), db)
    assert s.keys == set()


def test_unreadable_strip(db):
    s = analyse_strip("S1", JUNK, db)
    assert s.confidence == "unreadable"


# ----------------------------------------------------------------------------- whole cabinet
def test_demo_cabinet(db):
    strips, findings = analyse_cabinet([DOLO, CALPOL_EXPIRED, COMBIFLAM, PAN40_NOISY], db, TODAY)
    kinds = [(f.kind, f.ingredient) for f in findings]
    # Most urgent first: the expired Calpol, then the paracetamol clash across three brands.
    assert kinds[0] == ("expired", "")
    assert ("hidden_duplicate", "paracetamol") in kinds        # Combiflam hides the paracetamol
    dup = next(f for f in findings if f.kind == "hidden_duplicate")
    assert set(dup.strip_ids) == {"S1", "S2", "S3"} and dup.detail == "S3"
    assert not any(f.ingredient == "pantoprazole" for f in findings)


def test_two_strips_of_same_brand_is_not_a_clash(db):
    _, findings = analyse_cabinet([DOLO, DOLO], db, TODAY)
    assert [f.kind for f in findings] == ["same_medicine_twice"]


def test_weak_read_only_gives_possible_duplicate(db):
    weak_pan = strip("PAN 4O")
    other = strip("Pantocid 40", "Pantoprazole Gastro-resistant Tablets IP", "Pantoprazole IP 40 mg")
    strips, findings = analyse_cabinet([weak_pan, other], db, TODAY)
    kinds = {f.kind for f in findings}
    assert ("duplicate" in kinds) != ("possible_duplicate" in kinds)
    if strips[0].confidence == "low":
        assert "possible_duplicate" in kinds


def test_clean_cabinet_has_no_findings(db):
    _, findings = analyse_cabinet([DOLO, PAN40_NOISY], db, TODAY)
    assert findings == []


# ----------------------------------------------------------------------------- what gets spoken
def test_every_message_is_safe_and_bilingual(db):
    strips, findings = analyse_cabinet([DOLO, CALPOL_EXPIRED, COMBIFLAM, JUNK], db, TODAY)
    by_id = {s.strip_id: s for s in strips}
    for f in findings:
        msg = render(f, by_id, db.vocab)
        assert msg["hi"] and msg["en"]
    dup = next(f for f in findings if f.kind == "hidden_duplicate")
    text = render(dup, by_id, db.vocab)
    assert "Combiflam" in text["en"] and "Dolo 650" in text["en"] and "Paracetamol" in text["en"]
    assert "में भी Paracetamol है" in text["hi"]
    assert all_clear(3)["hi"]


@pytest.mark.parametrize("bad", ["Take 2 tablets twice a day", "Stop taking Dolo",
                                 "दिन में 2 बार लीजिए", "खुराक बढ़ाइए", "Double the dose"])
def test_guard_blocks_dosing_advice(bad):
    with pytest.raises(UnsafeOutput):
        assert_safe(bad)


# ----------------------------------------------------------------------------- AWS adapter
def test_textract_lines():
    resp = {"Blocks": [
        {"BlockType": "PAGE"},
        {"BlockType": "LINE", "Text": "DOLO-650", "Confidence": 99.1,
         "Geometry": {"BoundingBox": {"Left": 0.1, "Top": 0.2, "Width": 0.5, "Height": 0.11}}},
        {"BlockType": "WORD", "Text": "DOLO-650"},
    ]}
    lines = lines_from_textract(resp)
    assert lines == [OcrLine("DOLO-650", 0.11, 99.1, box=(0.1, 0.2, 0.5, 0.11))]


# ----------------------------------------------------------------------------- full dataset (optional)
FULL = HERE.parent / "src" / "medicines.jsonl.gz"


@pytest.mark.skipif(not FULL.exists(), reason="run scripts/build_db.py first")
def test_full_dataset_demo():
    full = MedicineDB.from_compact(str(FULL))
    strips, findings = analyse_cabinet([DOLO, CALPOL_EXPIRED, COMBIFLAM, PAN40_NOISY], full, TODAY)
    assert strips[0].display_name.startswith("Dolo 650")
    assert strips[3].keys == {"pantoprazole"}
    assert {f.kind for f in findings} >= {"expired", "hidden_duplicate"}


def test_wrong_brand_match_is_dropped_when_label_disagrees(db):
    # A fuzzy match that contradicts the printed composition must not be shown.
    s = analyse_strip("S1", strip("Crocin 650", "Ibuprofen Tablets IP 400 mg"), db)
    assert s.keys == {"ibuprofen"}
    assert s.brand_match is None or {i.key for i in s.brand_match.medicine.ingredients} <= {"ibuprofen"}


@pytest.mark.skipif(not FULL.exists(), reason="run scripts/build_db.py first")
def test_full_dataset_brand_not_in_dataset_keeps_printed_name():
    full = MedicineDB.from_compact(str(FULL))
    s = analyse_strip("S1", CROCIN_650, full)
    assert s.display_name == "Crocin 650"
    assert s.keys == {"paracetamol"}


# ----------------------------------------------------------------------------- boxes for the page
def boxed(lines):
    """Give each line a fake Textract box, stacked top to bottom."""
    return [OcrLine(l.text, l.height, l.confidence, box=(0.1, 0.1 * i, 0.8, l.height))
            for i, l in enumerate(lines)]


def test_marks_point_at_brand_clashing_ingredient_and_expiry(db):
    from dawai_engine.evidence import marks_for_strip
    scans = [boxed(DOLO), boxed(CALPOL_EXPIRED), boxed(COMBIFLAM)]
    strips, findings = analyse_cabinet(scans, db, TODAY)

    calpol = marks_for_strip(strips[1], scans[1], findings)
    kinds = {m.kind: m for m in calpol}
    assert kinds["brand"].box == scans[1][0].box               # tallest line = brand
    assert kinds["ingredient"].alert and "Paracetamol" in kinds["ingredient"].label
    assert kinds["expiry"].alert and kinds["expiry"].label == "EXP 03/2026"

    combi = [m for m in marks_for_strip(strips[2], scans[2], findings) if m.kind == "ingredient"]
    assert any("Paracetamol" in m.label and m.alert for m in combi)


def test_no_marks_without_boxes_or_for_unreadable(db):
    from dawai_engine.evidence import marks_for_strip
    strips, findings = analyse_cabinet([DOLO, JUNK], db, TODAY)
    assert marks_for_strip(strips[0], DOLO, findings) == []     # lines had no boxes
    assert marks_for_strip(strips[1], boxed(JUNK), findings) == []


# ----------------------------------------------------------------------------- mineral salts
@pytest.mark.parametrize("a,b", [("Calcium Carbonate", "Magnesium Carbonate"),
                                 ("Magnesium Hydroxide", "Aluminium Hydroxide"),
                                 ("Sodium Bicarbonate", "Potassium Bicarbonate")])
def test_different_minerals_are_different_ingredients(a, b):
    assert canonical_ingredient(a) != canonical_ingredient(b)


def test_drug_salt_forms_still_collapse():
    assert canonical_ingredient("Diclofenac Sodium") == canonical_ingredient("Diclofenac Potassium") == "diclofenac"
    assert canonical_ingredient("Calcium Carbonate") == "calcium carbonate"


def test_two_different_antacids_are_not_a_duplicate(db):
    a = strip("Antacid A", "Each tablet contains: Calcium Carbonate IP 500 mg")
    b = strip("Antacid B", "Each tablet contains: Magnesium Hydroxide IP 250 mg")
    strips, findings = analyse_cabinet([a, b], db, TODAY)
    assert not any(f.kind in {"duplicate", "hidden_duplicate"} for f in findings)


# ----------------------------------------------------------------------------- hidden ingredient in combos
SINAREST = strip("SINAREST NEW", "Each uncoated tablet contains:",
                 "Paracetamol IP 500 mg Phenylephrine Hydrochloride IP 10 mg Chlorpheniramine Maleate IP 2 mg",
                 exp="EXP. 06/2028")


def test_combination_medicine_is_named_as_the_hidden_carrier(db):
    strips, findings = analyse_cabinet([DOLO, SINAREST], db, TODAY)
    f = next(f for f in findings if f.ingredient == "paracetamol")
    assert f.kind == "hidden_duplicate"
    assert f.detail == "S2"                                   # Sinarest is the combination
    by_id = {s.strip_id: s for s in strips}
    msg = render(f, by_id, db.vocab)
    assert msg["en"].startswith("Careful. Sinarest")
    assert "also contains Paracetamol, the same medicine as Dolo 650" in msg["en"]
    assert "में भी Paracetamol है" in msg["hi"]


def test_demo_set_names_combiflam_as_the_hidden_one(db):
    strips, findings = analyse_cabinet([DOLO, COMBIFLAM, CROCIN_650], db, TODAY)
    f = next(f for f in findings if f.ingredient == "paracetamol")
    assert f.kind == "hidden_duplicate" and f.detail == "S2"
    msg = render(f, {s.strip_id: s for s in strips}, db.vocab)
    assert "Dolo 650 and Crocin 650" in msg["en"]


def test_two_combinations_sharing_an_ingredient_is_a_plain_duplicate(db):
    _, findings = analyse_cabinet([COMBIFLAM, SINAREST], db, TODAY)
    assert [f.kind for f in findings if f.ingredient == "paracetamol"] == ["duplicate"]


# ----------------------------------------------------------------------------- turn the strip over
def test_brand_only_read_with_two_listed_ingredients_asks_for_the_back(db):
    front_only = strip("SINAREST NEW", "Tablets")          # no composition visible
    strips, findings = analyse_cabinet([front_only], db, TODAY)
    assert strips[0].source == "brand"
    assert [f.kind for f in findings] == ["check_back"]
    msg = render(findings[0], {s.strip_id: s for s in strips}, db.vocab)
    assert "back" in msg["en"] and "पलटकर" in msg["hi"]


def test_brand_only_single_ingredient_does_not_nag(db):
    _, findings = analyse_cabinet([PAN40_NOISY], db, TODAY)
    assert findings == []


def test_mineral_ingredient_read_even_when_brand_text_runs_into_it(db):
    # Textract lines are joined, so the brand can sit right before the ingredient name.
    s = analyse_strip("S1", strip("Antacid A", "Calcium Carbonate IP 500 mg"), db)
    assert s.source.startswith("label") and s.keys == {"calcium carbonate"}


def test_all_clear_grammar():
    assert all_clear(1)["en"] == "I checked 1 medicine. It has not expired."
    assert "1 दवा जाँची" in all_clear(1)["hi"]
    assert all_clear(3)["en"].startswith("I checked 3 medicines.")
