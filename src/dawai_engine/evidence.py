"""Where on the photo each decision came from, so the page can draw boxes over it.

For each strip: the brand line, each ingredient line, and the expiry line, with Textract's
bounding box and whether it is part of a warning (red) or fine (green).
"""
from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from .engine import Finding, OcrLine, StripResult
from .text import canonical_ingredient, clean_ocr_line, normalise_brand, parse_expiry

_ALERT_INGREDIENT = {"duplicate", "hidden_duplicate", "possible_duplicate"}


@dataclass(frozen=True)
class Mark:
    kind: str                                  # brand | ingredient | expiry
    label: str                                 # short text drawn next to the box
    alert: bool                                # True = red (part of a warning), False = green
    box: tuple[float, float, float, float]     # left, top, width, height, as fractions of the photo


def marks_for_strip(strip: StripResult, lines: list[OcrLine], findings: list[Finding]) -> list[Mark]:
    boxed = [l for l in lines if l.box]
    if not boxed or strip.confidence == "unreadable":
        return []
    mine = [f for f in findings if strip.strip_id in f.strip_ids]
    clash_keys = {f.ingredient for f in mine if f.kind in _ALERT_INGREDIENT}
    expired = any(f.kind == "expired" for f in mine)
    expiring = any(f.kind == "expiring_soon" for f in mine)
    out: list[Mark] = []

    brand_line = _brand_line(strip, boxed)
    if brand_line:
        out.append(Mark("brand", strip.display_name, False, brand_line.box))

    used = {id(brand_line)} if brand_line else set()
    by_line: dict[int, Mark] = {}
    for ing in strip.ingredients:
        line = _ingredient_line(ing.key, ing.strength, boxed, used)
        if not line:
            continue
        label, alert = f"{ing.name} {ing.strength}".strip(), ing.key in clash_keys
        prev = by_line.get(id(line))
        if prev:   # combination printed on one line: one box, both names
            label, alert = f"{prev.label} + {label}", prev.alert or alert
        by_line[id(line)] = Mark("ingredient", label, alert, line.box)
    out.extend(by_line.values())

    if strip.expiry:
        line = next((l for l in boxed if parse_expiry([l.text])), None)
        if line:
            label = f"EXP {strip.expiry.month:02d}/{strip.expiry.year}"
            out.append(Mark("expiry", label, expired or expiring, line.box))
    return out


def _brand_line(strip: StripResult, lines: list[OcrLine]) -> OcrLine | None:
    if strip.brand_match:
        q = strip.brand_match.matched_text
        hit = next((l for l in lines if q in normalise_brand(clean_ocr_line(l.text))), None)
        if hit:
            return hit
    return max(lines, key=lambda l: l.height)          # no match: the printed name is the tallest text


def _ingredient_line(key: str, strength: str, lines: list[OcrLine], used: set[int]) -> OcrLine | None:
    """Prefer an unused line that names the ingredient and shows its strength."""
    digits = "".join(c for c in strength if c.isdigit() or c == ".").rstrip(".")
    best, best_score = None, 0.0
    for l in lines:
        if id(l) in used:
            continue
        canon = canonical_ingredient(clean_ocr_line(l.text))
        score = fuzz.partial_ratio(key, canon) if len(canon) >= len(key) else fuzz.ratio(key, canon)
        if score < 90:
            continue
        score += 5 if digits and digits in l.text.replace(" ", "") else 0
        if score > best_score:
            best, best_score = l, score
    return best
