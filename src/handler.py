"""AWS Lambda entry points (API Gateway HTTP API, payload v2).

POST /upload-url  {"cabinet_id"}            -> presigned S3 PUT URL for one strip photo
POST /scan        {"cabinet_id", "s3_key"}  -> Textract the photo, re-check the whole cabinet,
                                               speak the result in Hindi with Polly
DELETE /cabinet/{id}                         -> forget a cabinet

Privacy: photos of medicines are health information. Photos expire from S3 after one day
(bucket lifecycle) and cabinet rows expire from DynamoDB after one day (TTL). Only OCR
lines are stored, never the photo itself in the database.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

from dawai_engine import MedicineDB, OcrLine, analyse_strip, check_cabinet
from dawai_engine.evidence import marks_for_strip
from dawai_engine.messages import all_clear, render
from dawai_engine.textract_adapter import lines_from_textract

BUCKET = os.environ["BUCKET"]
TABLE = os.environ["TABLE"]
VOICE = os.environ.get("POLLY_VOICE", "Kajal")
LEXICON = os.environ.get("POLLY_LEXICON", "")   # uploaded by scripts/put_lexicon.py; optional
TTL_SECONDS = 24 * 3600

s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
textract = boto3.client("textract")
polly = boto3.client("polly")
table = boto3.resource("dynamodb").Table(TABLE)

_DB: MedicineDB | None = None


def _db() -> MedicineDB:
    """Load the 254k-brand index once per Lambda container, only in the function that needs it."""
    global _DB
    if _DB is None:
        _DB = MedicineDB.from_compact(os.path.join(os.path.dirname(__file__), "medicines.jsonl.gz"))
    return _DB


def _resp(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


def warm(event, _ctx):
    """GET /warm (routed to the scan function): load the index before recording the demo, so the first scan is fast."""
    t = time.time()
    _db()
    return _resp(200, {"ready": True, "seconds": round(time.time() - t, 2)})


def upload_url(event, _ctx):
    body = json.loads(event.get("body") or "{}")
    cabinet_id = body.get("cabinet_id") or uuid.uuid4().hex[:12]
    key = f"uploads/{cabinet_id}/{uuid.uuid4().hex}.jpg"
    url = s3.generate_presigned_url("put_object", Params={"Bucket": BUCKET, "Key": key,
                                    "ContentType": "image/jpeg"}, ExpiresIn=300)
    return _resp(200, {"cabinet_id": cabinet_id, "s3_key": key, "upload_url": url})


def scan(event, _ctx):
    if event.get("routeKey", "").startswith("GET /warm"):
        return warm(event, _ctx)   # same function, so the same container gets warmed
    body = json.loads(event.get("body") or "{}")
    cabinet_id, key = body["cabinet_id"], body["s3_key"]
    if not key.startswith(f"uploads/{cabinet_id}/"):
        return _resp(400, {"error": "photo does not belong to this cabinet"})

    ocr = textract.detect_document_text(Document={"S3Object": {"Bucket": BUCKET, "Name": key}})
    lines = lines_from_textract(ocr)
    strip_no = int(time.time() * 1000)
    table.put_item(Item={
        "cabinet_id": cabinet_id, "strip_no": strip_no, "s3_key": key,
        "lines": [_line_item(l) for l in lines],
        "expires_at": int(time.time()) + TTL_SECONDS,
    })

    # Re-check the whole cabinet every time: a clash only exists across strips.
    items = table.query(KeyConditionExpression=Key("cabinet_id").eq(cabinet_id))["Items"]
    db = _db()
    strips, scans, photos = [], [], []
    for i, item in enumerate(sorted(items, key=lambda x: x["strip_no"]), start=1):
        ls = [_line_from_item(x) for x in item["lines"]]
        strips.append(analyse_strip(f"S{i}", ls, db))
        scans.append(ls)
        photos.append(item.get("s3_key"))

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()  # expiry is judged in Indian time
    findings = check_cabinet(strips, today)
    by_id = {s.strip_id: s for s in strips}
    messages = [render(f, by_id, db.vocab) for f in findings] or [all_clear(len(strips))]

    # Same findings, spoken in both languages by Kajal (bilingual Hindi / Indian English voice).
    audio_urls = {}
    for lang in ("hi", "en"):
        audio = _speak(" ".join(m[lang] for m in messages), lang)
        audio_key = f"audio/{cabinet_id}/{strip_no}-{lang}.mp3"
        s3.put_object(Bucket=BUCKET, Key=audio_key, Body=audio["AudioStream"].read(), ContentType="audio/mpeg")
        audio_urls[lang] = _signed_get(audio_key)

    return _resp(200, {
        "cabinet_id": cabinet_id,
        "strips": [{"id": s.strip_id, "name": s.display_name, "source": s.source,
                    "confidence": s.confidence,
                    "ingredients": [{"name": i.name, "strength": i.strength} for i in s.ingredients],
                    "expiry": f"{s.expiry.month:02d}/{s.expiry.year}" if s.expiry else None,
                    "image_url": _signed_get(photo) if photo else None,
                    "marks": [{"kind": m.kind, "label": m.label, "alert": m.alert, "box": m.box}
                              for m in marks_for_strip(s, ls, findings)],
                    "notes": s.notes} for s, ls, photo in zip(strips, scans, photos)],
        "findings": [{"kind": f.kind, "strips": f.strip_ids, "ingredient": f.ingredient,
                      "detail": f.detail} for f in findings],
        "messages": messages,
        "audio_urls": audio_urls,
        "audio_url": audio_urls["hi"],      # kept for older copies of the page
    })


def _line_item(l: OcrLine) -> dict:
    item = {"t": l.text, "h": Decimal(str(round(l.height, 4))), "c": Decimal(str(round(l.confidence, 1)))}
    if l.box:
        item["b"] = [Decimal(str(v)) for v in l.box]
    return item


def _line_from_item(x: dict) -> OcrLine:
    box = tuple(float(v) for v in x["b"]) if x.get("b") else None
    return OcrLine(x["t"], float(x["h"]), float(x["c"]), box)


def _signed_get(key: str) -> str:
    return s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=3600)


def _speak(text: str, lang: str = "hi") -> dict:
    """Speech with Kajal in Hindi ('hi') or Indian English ('en').
    The pronunciation lexicon is Hindi (hi-IN), so it is only used for Hindi. If it was never
    uploaded (or has not propagated yet), speak without it rather than fail the scan."""
    code = "hi-IN" if lang == "hi" else "en-IN"
    args = dict(Text=text, VoiceId=VOICE, Engine="neural", LanguageCode=code, OutputFormat="mp3")
    if LEXICON and lang == "hi":
        try:
            return polly.synthesize_speech(LexiconNames=[LEXICON], **args)
        except polly.exceptions.LexiconNotFoundException:
            print(f"lexicon {LEXICON} not found; speaking without it")
    return polly.synthesize_speech(**args)


def delete_cabinet(event, _ctx):
    cabinet_id = event["pathParameters"]["id"]
    items = table.query(KeyConditionExpression=Key("cabinet_id").eq(cabinet_id))["Items"]
    with table.batch_writer() as b:
        for it in items:
            b.delete_item(Key={"cabinet_id": cabinet_id, "strip_no": it["strip_no"]})
    return _resp(200, {"deleted": len(items)})
