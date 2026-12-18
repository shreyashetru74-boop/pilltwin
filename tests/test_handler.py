"""Runs the Lambda handler end to end with fake AWS clients (no account needed)."""
import io
import json
import sys
from types import SimpleNamespace

import boto3
import pytest


class FakeTable:
    def __init__(self):
        self.items = []

    def put_item(self, Item):
        self.items.append(Item)

    def query(self, KeyConditionExpression):
        return {"Items": list(self.items)}


def textract_lines(*lines):
    return {"Blocks": [{"BlockType": "LINE", "Text": t, "Confidence": 99.0,
                        "Geometry": {"BoundingBox": {"Left": 0.1, "Top": 0.1 * i, "Width": 0.8, "Height": h}}}
                       for i, (t, h) in enumerate(lines)]}


class LexiconNotFound(Exception):
    pass


@pytest.fixture(params=["lexicon-present", "lexicon-missing"])
def handler(monkeypatch, request):
    responses = []
    spoken = []
    calls = []
    lexicon_missing = request.param == "lexicon-missing"

    def synthesize(**k):
        calls.append(k)
        if k.get("LexiconNames") and lexicon_missing:
            raise LexiconNotFound()
        spoken.append(k["Text"])
        return {"AudioStream": io.BytesIO(b"mp3")}

    fakes = {
        "s3": SimpleNamespace(generate_presigned_url=lambda *a, **k: "https://example.test/signed",
                              put_object=lambda **k: None),
        "textract": SimpleNamespace(detect_document_text=lambda **k: responses.pop(0)),
        "polly": SimpleNamespace(synthesize_speech=synthesize,
                                 exceptions=SimpleNamespace(LexiconNotFoundException=LexiconNotFound)),
    }
    table = FakeTable()
    monkeypatch.setenv("BUCKET", "b")
    monkeypatch.setenv("TABLE", "t")
    monkeypatch.setenv("POLLY_LEXICON", "MedNamesHi")
    monkeypatch.setattr(boto3, "client", lambda name, **k: fakes[name])
    monkeypatch.setattr(boto3, "resource", lambda name, **k: SimpleNamespace(Table=lambda n: table))
    sys.modules.pop("handler", None)
    import handler as h
    h._test_calls = calls
    return h, responses, spoken


def call(h, cabinet, key):
    out = h.scan({"body": json.dumps({"cabinet_id": cabinet, "s3_key": key})}, None)
    return json.loads(out["body"])


def test_second_strip_triggers_hidden_duplicate_warning_in_hindi(handler):
    h, responses, spoken = handler
    responses.append(textract_lines(("DOLO-650", 0.12), ("Paracetamol IP 650 mg", 0.03), ("EXP. 12/2027", 0.02)))
    responses.append(textract_lines(("COMBIFLAM", 0.12), ("Ibuprofen IP 400 mg Paracetamol IP 325 mg", 0.03),
                                    ("EXP. 03/2028", 0.02)))
    first = call(h, "c1", "uploads/c1/a.jpg")
    assert first["findings"] == []
    assert any("जाँची" in t for t in spoken[-2:]) and "I checked 1 medicine." in spoken[-1]

    second = call(h, "c1", "uploads/c1/b.jpg")
    assert second["findings"][0]["kind"] == "hidden_duplicate"
    hindi = spoken[-2]
    assert "Paracetamol" in hindi and "में भी" in hindi

    # The page gets the photo and red boxes over the clashing ingredient on both strips.
    for strip in second["strips"]:
        assert strip["image_url"]
        red = [m for m in strip["marks"] if m["alert"]]
        assert red and all("Paracetamol" in m["label"] for m in red)


def test_rejects_photo_from_another_cabinet(handler):
    h, _, _ = handler
    out = h.scan({"body": json.dumps({"cabinet_id": "c1", "s3_key": "uploads/c2/x.jpg"})}, None)
    assert out["statusCode"] == 400


def test_warm_route_loads_index(handler):
    h, _, _ = handler
    out = h.scan({"routeKey": "GET /warm"}, None)
    assert json.loads(out["body"])["ready"] is True


def test_scan_returns_hindi_and_english_audio(handler):
    h, responses, spoken = handler
    responses.append(textract_lines(("DOLO-650", 0.12), ("Paracetamol IP 650 mg", 0.03)))
    responses.append(textract_lines(("COMBIFLAM", 0.12), ("Ibuprofen IP 400 mg Paracetamol IP 325 mg", 0.03)))
    call(h, "c1", "uploads/c1/a.jpg")
    h._test_calls.clear()
    out = call(h, "c1", "uploads/c1/b.jpg")

    assert set(out["audio_urls"]) == {"hi", "en"} and out["audio_url"] == out["audio_urls"]["hi"]
    by_lang = {c["LanguageCode"]: c for c in h._test_calls}
    assert set(by_lang) == {"hi-IN", "en-IN"}
    assert all(c["VoiceId"] == "Kajal" and c["Engine"] == "neural" for c in h._test_calls)
    assert "Careful. Combiflam" in by_lang["en-IN"]["Text"]
    assert "में भी" in by_lang["hi-IN"]["Text"]
    # The lexicon is Hindi (hi-IN), so it is never sent with English speech.
    assert not any(c.get("LexiconNames") for c in h._test_calls if c["LanguageCode"] == "en-IN")
