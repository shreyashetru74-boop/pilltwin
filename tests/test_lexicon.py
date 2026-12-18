"""The Polly lexicon must be valid PLS, or put_lexicon fails at deploy time."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

PLS = Path(__file__).resolve().parent.parent / "lexicon" / "medicine_names_hi.pls"
NS = {"p": "http://www.w3.org/2005/01/pronunciation-lexicon"}


def test_lexicon_is_valid_and_matches_voice_language():
    root = ET.parse(PLS).getroot()
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "hi-IN"   # same as LanguageCode in handler
    lexemes = root.findall("p:lexeme", NS)
    assert lexemes
    for lx in lexemes:
        assert lx.findall("p:grapheme", NS) and lx.find("p:alias", NS).text.strip()


def test_lexicon_name_matches_template_and_polly_rules():
    root = Path(__file__).resolve().parent.parent
    name = re.search(r'NAME = "(\w+)"', (root / "scripts" / "put_lexicon.py").read_text(encoding="utf-8")).group(1)
    assert re.fullmatch(r"[0-9A-Za-z]{1,20}", name)
    assert f"POLLY_LEXICON: {name}" in (root / "template.yaml").read_text(encoding="utf-8")
