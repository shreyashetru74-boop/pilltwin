"""Decides what each strip is and what to warn about. Code decides; no model decides.

Sources of truth, in order:
  1. The composition printed on the strip ("Paracetamol IP 650 mg"), with every name
     validated against ingredients known to the dataset.
  2. The brand name, fuzzy-matched to the dataset.
The dataset is a fallback, not the authority: it lists at most two ingredients per
medicine and misses some brands (e.g. Crocin 650), so the printed label wins when present.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from itertools import count

from .medicine_db import BrandMatch, MedicineDB
from .text import Expiry, Ingredient, label_components, normalise_brand, parse_expiry, strength_to_mg

EXPIRING_SOON_DAYS = 30
HIGH_OCR_CONFIDENCE = 90.0


@dataclass(frozen=True)
class OcrLine:
    text: str
    height: float = 0.0       # relative text height from Textract; the brand is usually biggest
    confidence: float = 100.0
    box: tuple[float, float, float, float] | None = None  # Textract BoundingBox: left, top, width, height (0-1)


@dataclass
class StripResult:
    strip_id: str
    display_name: str
    ingredients: list[Ingredient]
    source: str               # "label+brand" | "label" | "brand" | "none"
    confidence: str           # "high" | "medium" | "low" | "unreadable"
    expiry: Expiry | None
    brand_match: BrandMatch | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def keys(self) -> set[str]:
        return {i.key for i in self.ingredients}


@dataclass(frozen=True)
class Finding:
    kind: str                 # expired | hidden_duplicate | duplicate | possible_duplicate |
                              # check_back | expiring_soon | same_medicine_twice | unreadable
    severity: int             # 0 = most urgent
    strip_ids: tuple[str, ...]
    ingredient: str = ""
    detail: str = ""


_SEVERITY = {"expired": 0, "hidden_duplicate": 1, "duplicate": 1, "possible_duplicate": 2,
             "check_back": 3, "expiring_soon": 4, "same_medicine_twice": 5, "unreadable": 6}

# The dataset has two composition columns, so a brand-only read can list at most two ingredients
# even when the medicine has more (cold-and-flu combinations often have three or four).
DATASET_MAX_INGREDIENTS = 2


# ----------------------------------------------------------------------------- one strip
def analyse_strip(strip_id: str, lines: list[OcrLine], db: MedicineDB) -> StripResult:
    texts = [l.text for l in lines]
    by_size = [l.text for l in sorted(lines, key=lambda l: -l.height)][:6]
    avg_conf = sum(l.confidence for l in lines) / len(lines) if lines else 0.0

    label_ings = _label_ingredients(texts, db)
    match = db.match_brand(by_size)
    expiry = parse_expiry(texts)
    notes: list[str] = []

    if label_ings:
        ingredients = label_ings
        confidence = "high" if avg_conf >= HIGH_OCR_CONFIDENCE else "medium"
        source = "label"
        if match:
            label_keys = {i.key for i in label_ings}
            db_keys = {i.key for i in match.medicine.ingredients}
            if label_keys == db_keys or (db_keys and db_keys <= label_keys):
                source = "label+brand"   # agree (dataset may list fewer ingredients)
            else:
                # The matched brand contradicts the printed composition, so the brand match
                # is probably wrong. Drop it, keep the label, and log why.
                notes.append(f"dropped brand match {match.medicine.name!r}: dataset says "
                             f"{sorted(db_keys)}, label says {sorted(label_keys)}")
                match = None
    elif match and match.medicine.ingredients:
        ingredients = list(match.medicine.ingredients)
        source = "brand"
        confidence = "medium" if match.score >= 95 else "low"
        if len(ingredients) >= DATASET_MAX_INGREDIENTS:
            notes.append("composition not visible and the dataset may list only some ingredients")
    else:
        ingredients, source, confidence = [], "none", "unreadable"

    display = match.medicine.name if match else (by_size[0] if by_size else "Unknown strip")
    if match and match.medicine.discontinued:
        notes.append("dataset marks this brand as discontinued")
    return StripResult(strip_id, display, ingredients, source, confidence, expiry, match, notes)


def _label_ingredients(texts: list[str], db: MedicineDB) -> list[Ingredient]:
    seen: dict[str, Ingredient] = {}
    for raw, val, unit in label_components(texts):
        key = db.known_ingredient(raw)
        if key and key not in seen:
            seen[key] = Ingredient(name=db.vocab[key], key=key, strength=f"{val:g}{unit.lower()}",
                                   strength_mg=strength_to_mg(val, unit))
    return list(seen.values())


# ----------------------------------------------------------------------------- the whole table
def check_cabinet(strips: list[StripResult], today: date) -> list[Finding]:
    findings: list[Finding] = []

    for s in strips:
        if s.confidence == "unreadable":
            findings.append(Finding("unreadable", _SEVERITY["unreadable"], (s.strip_id,)))
        if s.expiry:
            if s.expiry.is_expired(today):
                findings.append(Finding("expired", _SEVERITY["expired"], (s.strip_id,),
                                        detail=f"{s.expiry.month:02d}/{s.expiry.year}"))
            elif s.expiry.days_left(today) <= EXPIRING_SOON_DAYS:
                findings.append(Finding("expiring_soon", _SEVERITY["expiring_soon"], (s.strip_id,),
                                        detail=f"{s.expiry.month:02d}/{s.expiry.year}"))

        if s.source == "brand" and any(n.startswith("composition not visible") for n in s.notes):
            findings.append(Finding("check_back", _SEVERITY["check_back"], (s.strip_id,)))

    # Same active ingredient on more than one strip.
    by_key: dict[str, list[StripResult]] = {}
    for s in strips:
        for k in s.keys:
            by_key.setdefault(k, []).append(s)
    for key, group in sorted(by_key.items()):
        if len(group) < 2:
            continue
        names = {normalise_brand(s.display_name) for s in group}
        ids = tuple(s.strip_id for s in group)
        detail = ""
        if len(names) == 1:
            kind = "same_medicine_twice"          # two strips of the same brand: stock, not a clash
        elif any(s.confidence == "low" for s in group):
            kind = "possible_duplicate"           # never assert a clash on a weak read
        else:
            combos = [s.strip_id for s in group if len(s.keys) > 1]
            if combos and len(combos) < len(group):
                # A combination medicine carries an ingredient that a single-ingredient strip
                # also has: the easy-to-miss case (cold medicine + fever tablet = paracetamol twice).
                kind, detail = "hidden_duplicate", ",".join(combos)
            else:
                kind = "duplicate"
        findings.append(Finding(kind, _SEVERITY[kind], ids, ingredient=key, detail=detail))

    return sorted(findings, key=lambda f: (f.severity, f.strip_ids))


def analyse_cabinet(scans: list[list[OcrLine]], db: MedicineDB, today: date) -> tuple[list[StripResult], list[Finding]]:
    ids = (f"S{n}" for n in count(1))
    strips = [analyse_strip(next(ids), lines, db) for lines in scans]
    return strips, check_cabinet(strips, today)
