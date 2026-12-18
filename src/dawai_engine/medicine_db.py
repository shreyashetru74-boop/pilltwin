"""Brand -> active ingredient lookup over the Indian medicine dataset (~254k rows).

Why in memory and not DynamoDB: the lookup is fuzzy (OCR text is noisy), and fuzzy
matching needs to scan candidate names. ~254k short strings fit easily in Lambda memory,
and bucketing by first letter keeps each lookup to roughly 10k comparisons.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from .text import Ingredient, canonical_ingredient, clean_ocr_line, normalise_brand, parse_db_component


@dataclass(frozen=True)
class Medicine:
    name: str
    ingredients: tuple[Ingredient, ...]
    discontinued: bool


@dataclass(frozen=True)
class BrandMatch:
    medicine: Medicine
    score: float          # 0-100, fuzzy similarity of the OCR text to the brand name
    matched_text: str     # the OCR text that produced the match


@dataclass
class MedicineDB:
    by_key: dict[str, list[Medicine]] = field(default_factory=lambda: defaultdict(list))
    buckets: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    vocab: dict[str, str] = field(default_factory=dict)  # canonical key -> display name

    # ------------------------------------------------------------------ loading
    def add(self, name: str, comp1: str, comp2: str, discontinued: bool) -> None:
        ings = tuple(i for i in (parse_db_component(comp1), parse_db_component(comp2)) if i)
        med = Medicine(name=name.strip(), ingredients=ings, discontinued=discontinued)
        key = normalise_brand(name)
        if not key:
            return
        if key not in self.by_key:
            self.buckets[key[0]].append(key)
        self.by_key[key].append(med)
        for ing in ings:
            self.vocab.setdefault(ing.key, ing.name)

    @classmethod
    def from_csv(cls, path: str) -> "MedicineDB":
        db = cls()
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                db.add(r["name"], r["short_composition1"], r["short_composition2"],
                       r["Is_discontinued"].strip().upper() == "TRUE")
        return db

    @classmethod
    def from_compact(cls, path: str) -> "MedicineDB":
        """Load the gzip JSON-lines file made by scripts/build_db.py (what Lambda ships)."""
        db = cls()
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                name, c1, c2, disc = json.loads(line)
                db.add(name, c1, c2, bool(disc))
        return db

    # ------------------------------------------------------------------ brand lookup
    def match_brand(self, lines: list[str], min_score: float = 85.0) -> BrandMatch | None:
        """Best brand match for the OCR lines, given tallest first.

        The brand is the biggest text on a strip, so the two tallest lines are tried first.
        Smaller lines are only used when those fail, and need a stricter score.
        Windows of 1-3 words are tried because the brand often shares a line with other
        words ('DOLO-650 Paracetamol Tablets IP'). A number in the OCR text must agree with
        the number in the brand name, so 'Calpol 500' can never match 'Calpol 650'.
        """
        return (self._best(lines[:2], min_score)
                or self._best(lines[2:], max(min_score, 92.0)))

    def _best(self, lines: list[str], min_score: float) -> BrandMatch | None:
        best: BrandMatch | None = None
        for line in lines:
            words = normalise_brand(clean_ocr_line(line)).split()
            for size in (3, 2, 1):
                for i in range(0, max(len(words) - size + 1, 0)):
                    query = " ".join(words[i:i + size])
                    if len(query) < 3 or query[0] not in self.buckets or self._is_generic(query):
                        continue
                    # One short word is easy to confuse ('crocin' vs 'cyprocin'): demand more.
                    cutoff = max(min_score, 92.0) if size == 1 else min_score
                    for key, score, _ in process.extract(
                        query, self.buckets[query[0]], scorer=fuzz.ratio,
                        limit=5, score_cutoff=cutoff,
                    ):
                        if not _numbers_agree(query, key) or self._is_generic(key):
                            continue
                        meds = sorted(self.by_key[key], key=lambda m: m.discontinued)
                        if best is None or score > best.score:
                            best = BrandMatch(meds[0], score, query)
        return best

    def _is_generic(self, key: str) -> bool:
        """'Paracetamol Tablet' is a generic name, not a brand. Matching it would let the
        composition line ('Paracetamol Tablets IP 650 mg') pose as the brand."""
        base = _strip_numbers(key)
        first = base.split()[0] if base else ""
        return base in self.vocab or first in self.vocab

    # ------------------------------------------------------------------ ingredient vocabulary
    def known_ingredient(self, raw: str, min_score: float = 90.0) -> str | None:
        """Validate a name read from the label against ingredients that exist in the dataset.
        Returns the canonical key, or None. This is what stops OCR junk or a model's guess
        from ever becoming an 'ingredient'.

        The raw text can start with unrelated words ('Antacid A Calcium Carbonate'), so each
        trailing word group is canonicalised on its own ('calcium carbonate'), never the whole
        phrase, which would strip 'Calcium' and leave 'antacid a carbonate'."""
        words = re.sub(r"[^a-z0-9 ]+", " ", raw.lower()).split()
        best_key, best_score = None, 0.0
        for start in range(len(words)):
            cand = canonical_ingredient(" ".join(words[start:]))
            if not cand:
                continue
            if cand in self.vocab:
                return cand
            hit = process.extractOne(cand, self.vocab.keys(), scorer=fuzz.ratio, score_cutoff=min_score)
            if hit and hit[1] > best_score:
                best_key, best_score = hit[0], hit[1]
        return best_key


def _strip_numbers(key: str) -> str:
    return re.sub(r"\s*\d+(?:\.\d+)?\s*", " ", key).strip()


def _numbers_agree(query: str, key: str) -> bool:
    q, k = re.findall(r"\d+(?:\.\d+)?", query), re.findall(r"\d+(?:\.\d+)?", key)
    if q and k:
        return q == k
    return True
