"""Text utilities: OCR clean-up, ingredient names, strengths, expiry dates.

Pure Python, no AWS imports, so every rule here is unit-testable.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

# ---------------------------------------------------------------------------
# Ingredient names
# ---------------------------------------------------------------------------

# Salt-form words that do not change which medicine it is.
# "Metformin Hydrochloride" and "Metformin" are the same active ingredient.
_SALT_FORM_WORDS = {
    "hydrochloride", "hcl", "hydrobromide", "sodium", "potassium", "calcium",
    "maleate", "besilate", "besylate", "succinate", "tartrate", "citrate",
    "sulphate", "sulfate", "phosphate", "acetate", "mesylate", "fumarate",
    "dihydrate", "trihydrate", "monohydrate", "anhydrous", "magnesium",
    "bitartrate", "bromide", "chloride", "nitrate", "propionate", "dipropionate",
}

# Simple mineral anions. When only these are left after removing the metal, the metal IS the
# medicine ('Calcium Carbonate' vs 'Magnesium Carbonate'), so the full name is kept.
_MINERAL_ANIONS = {
    "carbonate", "bicarbonate", "hydroxide", "oxide", "trisilicate", "chloride", "citrate",
    "sulphate", "sulfate", "phosphate", "gluconate", "lactate", "glycinate", "acetate",
}

# Pharmacopoeia marks printed on Indian strips: "Paracetamol IP 650 mg".
_PHARMACOPOEIA = {"ip", "bp", "usp", "ph", "eur", "phEur".lower()}

# Spelling variants seen on Indian labels and in the dataset.
_SYNONYMS = {
    "acetaminophen": "paracetamol",
    "amoxicillin": "amoxycillin",
    "clavulanate": "clavulanic acid",
    "clavulanic": "clavulanic acid",
    "acetylsalicylic acid": "aspirin",
    "salbutamol": "salbutamol",
    "albuterol": "salbutamol",
    "cholecalciferol": "vitamin d3",
    "pheniramine": "pheniramine",
}


def canonical_ingredient(name: str) -> str:
    """Map an ingredient as printed to one key, so different brands compare equal.

    'Paracetamol IP' -> 'paracetamol'
    'Metformin Hydrochloride' -> 'metformin'
    'Chlorpheniramine Maleate' -> 'chlorpheniramine'
    'Potassium Clavulanate' -> 'clavulanic acid'
    """
    s = name.lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    words = [w for w in s.split() if w not in _PHARMACOPOEIA]
    stripped = [w for w in words if w not in _SALT_FORM_WORDS]
    # Keep the full name when nothing drug-like is left: 'Sodium Chloride' (all salt words) or
    # 'Calcium Carbonate' (only a mineral anion left). Otherwise drop the salt form:
    # 'Diclofenac Sodium' -> 'diclofenac'.
    if stripped and not all(w in _MINERAL_ANIONS for w in stripped):
        words = stripped
    key = " ".join(words).strip()
    if key in _SYNONYMS:
        return _SYNONYMS[key]
    for variant, canon in _SYNONYMS.items():
        if key == variant or key.startswith(variant + " "):
            return canon
    return key


# ---------------------------------------------------------------------------
# Strengths
# ---------------------------------------------------------------------------

_UNIT_TO_MG = {"mg": 1.0, "g": 1000.0, "gm": 1000.0, "mcg": 0.001, "µg": 0.001, "ug": 0.001}


def strength_to_mg(value: float, unit: str) -> float | None:
    """Convert a solid-dose strength to mg. Returns None for units we do not compare (IU, %, ml)."""
    factor = _UNIT_TO_MG.get(unit.lower())
    return None if factor is None else round(value * factor, 4)


@dataclass(frozen=True)
class Ingredient:
    name: str            # as printed / as in the database
    key: str             # canonical_ingredient(name)
    strength: str        # e.g. "650mg", "30mg/5ml", "" if unknown
    strength_mg: float | None  # solid strength in mg when comparable


_DB_COMPONENT = re.compile(r"^\s*(?P<name>[^()]+?)\s*\((?P<strength>[^)]*)\)\s*$")
_STRENGTH = re.compile(r"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>mg|mcg|µg|ug|gm|g)\b", re.I)


def parse_db_component(text: str) -> Ingredient | None:
    """Parse one dataset cell like 'Paracetamol (650mg)'."""
    text = (text or "").strip()
    if not text:
        return None
    m = _DB_COMPONENT.match(text)
    name, strength = (m.group("name"), m.group("strength")) if m else (text, "")
    mg = None
    sm = _STRENGTH.match(strength.strip())
    if sm and "/" not in strength:
        mg = strength_to_mg(float(sm.group("val")), sm.group("unit"))
    return Ingredient(name=name.strip(), key=canonical_ingredient(name), strength=strength.strip(), strength_mg=mg)


# ---------------------------------------------------------------------------
# OCR clean-up
# ---------------------------------------------------------------------------

# Only the safest confusions. 'B'->'8' or 'S'->'5' would turn 'B12' into '812'.
_OCR_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})


_NUMERIC_TOKEN = re.compile(r"^(?P<num>[0-9OoIl.,/\-]*\d[0-9OoIl.,/\-]*)(?P<unit>mg|mcg|gm|g|ml)?$", re.I)


def fix_ocr_number(token: str) -> str:
    """Fix letter/digit confusions inside number tokens: '65O' -> '650', '65Omg' -> '650mg'.
    Words are left alone ('10ml' stays '10ml', 'Oil' stays 'Oil')."""
    m = _NUMERIC_TOKEN.match(token)
    if not m:
        return token
    return m.group("num").translate(_OCR_DIGIT_FIX) + (m.group("unit") or "")


def clean_ocr_line(line: str) -> str:
    line = line.replace("|", "I").replace("\u2013", "-").replace("\u2014", "-")
    tokens = re.split(r"(\s+)", line)
    return "".join(fix_ocr_number(t) if t.strip() else t for t in tokens).strip()


def normalise_brand(text: str) -> str:
    """Lowercase, drop punctuation and dosage-form words, so 'DOLO-650' == 'Dolo 650 Tablet'."""
    s = text.lower()
    s = re.sub(r"(\d)\s*(mg|mcg|gm|g)\b", r"\1", s)          # '650mg' -> '650'
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    drop = {"tablet", "tablets", "tab", "tabs", "capsule", "capsules", "cap", "caps",
            "strip", "of", "film", "coated", "ip", "syrup", "suspension"}
    return " ".join(w for w in s.split() if w not in drop)


# ---------------------------------------------------------------------------
# Printed composition: "Each film coated tablet contains: Paracetamol IP 650 mg"
# ---------------------------------------------------------------------------

_LABEL_COMPONENT = re.compile(
    r"(?P<name>[A-Za-z][A-Za-z\- ]{2,45}?)\s*"
    r"(?:\b(?:I\.?P|B\.?P|U\.?S\.?P|Ph\.?\s?Eur)\.?\b)?\s*[:\-=]?\s*"
    r"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>mg|mcg|µg|gm|g)\b",
    re.I,
)

_NOT_INGREDIENT = re.compile(
    r"\b(each|contains|tablet|tablets|capsule|uncoated|film|coated|equivalent|to|as|colour|color|"
    r"excipients|q\.?s|batch|mfg|exp|price|mrp|rs)\b",
    re.I,
)


def label_components(lines: list[str]) -> list[tuple[str, float, str]]:
    """Find (raw_name, value, unit) triples in the printed text. Names are NOT trusted yet:
    the caller validates each name against the known-ingredient vocabulary."""
    text = " ".join(clean_ocr_line(l) for l in lines)
    out = []
    for m in _LABEL_COMPONENT.finditer(text):
        raw = _NOT_INGREDIENT.sub(" ", m.group("name"))
        raw = re.sub(r"\s+", " ", raw).strip(" -:")
        if len(raw) >= 3:
            out.append((raw, float(m.group("val")), m.group("unit")))
    return out


# ---------------------------------------------------------------------------
# Expiry dates
# ---------------------------------------------------------------------------

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_name) if m})
_MONTHS["sept"] = 9

_EXP_MARKER = r"(?:exp(?:iry)?\.?\s*(?:date|dt)|exp(?:iry)?|use\s*before|best\s*before)\.?\s*[:\-]?\s*"
_EXP_NUMERIC = re.compile(_EXP_MARKER + r"(?P<m>\d{1,2})\s*[/\-.]\s*(?P<y>\d{2,4})\b", re.I)
_EXP_WORD = re.compile(_EXP_MARKER + r"(?P<mon>[A-Za-z]{3,9})\.?\s*[/\-.,]?\s*(?P<y>\d{2,4})\b", re.I)


@dataclass(frozen=True)
class Expiry:
    year: int
    month: int
    raw: str

    @property
    def last_valid_day(self) -> date:
        # Indian labels print month/year; the medicine is valid until the end of that month.
        return date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])

    def is_expired(self, today: date) -> bool:
        return today > self.last_valid_day

    def days_left(self, today: date) -> int:
        return (self.last_valid_day - today).days


def _year(y: str) -> int:
    v = int(y)
    return 2000 + v if v < 100 else v


def parse_expiry(lines: list[str]) -> Expiry | None:
    """Read the expiry date. Only text after an EXP / USE BEFORE marker counts,
    so the manufacturing date (MFG) is never mistaken for it."""
    text = " ".join(clean_ocr_line(l) for l in lines)
    for m in _EXP_NUMERIC.finditer(text):
        month, year = int(m.group("m")), _year(m.group("y"))
        if 1 <= month <= 12 and 2000 <= year <= 2100:
            return Expiry(year, month, m.group(0).strip())
    for m in _EXP_WORD.finditer(text):
        month = _MONTHS.get(m.group("mon").lower().rstrip("."))
        year = _year(m.group("y"))
        if month and 2000 <= year <= 2100:
            return Expiry(year, month, m.group(0).strip())
    return None
