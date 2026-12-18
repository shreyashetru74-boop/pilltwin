"""Fixed Hindi and English sentences for each finding.

Every spoken sentence comes from a template here, so the app can only say what is
printed on the strip or what the checks found. It never advises a dose.
`assert_safe` is a second line of defence for any text that did not come from these
templates (for example, if a model is ever used to rephrase).
"""
from __future__ import annotations

import re

from .engine import Finding, StripResult

_HI_MONTHS = ["", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
              "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
_EN_MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December"]

_FORM_SUFFIX = re.compile(r"\s+(tablet|tablets|capsule|capsules|syrup|suspension|strip)\b.*$", re.I)


def spoken_name(s: StripResult) -> str:
    return _FORM_SUFFIX.sub("", s.display_name).strip()


def _join(items: list[str], word: str) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {word} " + items[-1]


def _month(detail: str, months: list[str]) -> str:
    mm, yyyy = detail.split("/")
    return f"{months[int(mm)]} {yyyy}"


def render(f: Finding, strips: dict[str, StripResult], ingredient_names: dict[str, str]) -> dict[str, str]:
    names = [spoken_name(strips[i]) for i in f.strip_ids]
    ing = ingredient_names.get(f.ingredient, f.ingredient.title())
    a = names[0] if names else ""
    both_en = _join(names, "and")
    both_hi = _join(names, "और")
    all_en = "both" if len(names) == 2 else "all"
    all_hi = {2: "दोनों", 3: "तीनों", 4: "चारों"}.get(len(names), "सभी")

    if f.kind == "hidden_duplicate":
        combo_ids = f.detail.split(",")
        combos = [spoken_name(strips[i]) for i in f.strip_ids if i in combo_ids]
        singles = [spoken_name(strips[i]) for i in f.strip_ids if i not in combo_ids]
        c_en, c_hi = _join(combos, "and"), _join(combos, "और")
        s_en, s_hi = _join(singles, "and"), _join(singles, "और")
        is_are, word = ("is", "a combination medicine") if len(combos) == 1 else ("are", "combination medicines")
        contains = "also contains" if len(combos) == 1 else "also contain"
        hi = (f"ध्यान दीजिए। {c_hi} कई दवाओं को मिलाकर बनी है, और इसमें भी {ing} है, "
              f"यानी वही दवा जो {s_hi} में है। इन्हें साथ लेने से पहले डॉक्टर या फार्मासिस्ट से पूछिए।")
        if len(combos) > 1:
            hi = (f"ध्यान दीजिए। {c_hi} कई दवाओं को मिलाकर बनी हैं, और इनमें भी {ing} है, "
                  f"यानी वही दवा जो {s_hi} में है। इन्हें साथ लेने से पहले डॉक्टर या फार्मासिस्ट से पूछिए।")
        en = (f"Careful. {c_en} {is_are} {word} that {contains} {ing}, the same medicine as {s_en}. "
              f"Ask your doctor or pharmacist before taking them together.")
    elif f.kind == "duplicate":
        hi = f"ध्यान दीजिए। {both_hi}, {all_hi} में {ing} है। इन्हें साथ लेने से पहले डॉक्टर या फार्मासिस्ट से पूछिए।"
        en = f"Careful. {both_en} {all_en} contain {ing}. Ask your doctor or pharmacist before taking them together."
    elif f.kind == "possible_duplicate":
        hi = f"{both_hi} में शायद एक ही दवा, {ing}, है, पर मैं साफ़ नहीं पढ़ पाई। फार्मासिस्ट से पक्का कर लीजिए।"
        en = f"{both_en} may contain the same medicine, {ing}, but I could not read clearly. Please confirm with a pharmacist."
    elif f.kind == "check_back":
        hi = (f"कृपया {a} की पट्टी पलटकर पीछे की फ़ोटो भी लीजिए, जहाँ दवा की पूरी जानकारी छपी होती है। "
              f"मेरे रिकॉर्ड में शायद इसकी सारी दवाइयाँ न हों।")
        en = (f"Please also photograph the back of {a}, where the full ingredients are printed. "
              f"My records may not list all of them.")
    elif f.kind == "expired":
        hi = f"{a} की एक्सपायरी {_month(f.detail, _HI_MONTHS)} थी। यह दवा एक्सपायर हो चुकी है।"
        en = f"{a} expired in {_month(f.detail, _EN_MONTHS)}. This medicine is past its expiry date."
    elif f.kind == "expiring_soon":
        hi = f"{a} {_month(f.detail, _HI_MONTHS)} में एक्सपायर हो जाएगी।"
        en = f"{a} expires in {_month(f.detail, _EN_MONTHS)}."
    elif f.kind == "same_medicine_twice":
        hi = f"{a} की {len(names)} पट्टियाँ हैं। यह एक ही दवा है।"
        en = f"You have {len(names)} strips of {a}. They are the same medicine."
    elif f.kind == "unreadable":
        hi = "एक पट्टी साफ़ नहीं पढ़ पाई। कृपया दोबारा फ़ोटो लीजिए या फार्मासिस्ट को दिखाइए।"
        en = "I could not read one strip clearly. Please take another photo or show it to a pharmacist."
    else:
        raise ValueError(f"unknown finding kind: {f.kind}")

    assert_safe(hi)
    assert_safe(en)
    return {"hi": hi, "en": en}


def all_clear(n: int) -> dict[str, str]:
    if n == 1:
        hi = "मैंने 1 दवा जाँची। यह एक्सपायर नहीं हुई है।"
        en = "I checked 1 medicine. It has not expired."
    else:
        hi = f"मैंने {n} दवाइयाँ जाँचीं। कोई दवा दो बार नहीं है और कोई एक्सपायर नहीं हुई।"
        en = f"I checked {n} medicines. None of them repeat, and none have expired."
    return {"hi": hi, "en": en}


# Phrases that would turn a label reader into dosing advice.
_UNSAFE = re.compile(
    r"(\bdose\b|\bdosage\b|\btake\s+\d|\b\d+\s*times\b|\bstop\s+taking\b|\bincrease\b|\bdecrease\b|"
    r"\bdouble\b|\bskip\b|खुराक|\d+\s*बार|दिन\s*में\s*\d|बंद\s*कर|कम\s*कर|ज़्यादा\s*ले)",
    re.I,
)


class UnsafeOutput(ValueError):
    pass


def assert_safe(text: str) -> str:
    if _UNSAFE.search(text):
        raise UnsafeOutput(f"refusing to speak dosing-style text: {text!r}")
    return text
