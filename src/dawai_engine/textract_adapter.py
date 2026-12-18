"""Turn an Amazon Textract DetectDocumentText response into OcrLine objects.

Kept separate from the engine so the engine never imports boto3 and stays testable offline.
"""
from __future__ import annotations

from .engine import OcrLine


def lines_from_textract(response: dict) -> list[OcrLine]:
    out = []
    for block in response.get("Blocks", []):
        if block.get("BlockType") != "LINE":
            continue
        box = block.get("Geometry", {}).get("BoundingBox", {})
        rect = None
        if box:
            rect = tuple(round(float(box.get(k, 0.0)), 4) for k in ("Left", "Top", "Width", "Height"))
        out.append(OcrLine(text=block.get("Text", ""),
                           height=float(box.get("Height", 0.0)),
                           confidence=float(block.get("Confidence", 0.0)),
                           box=rect))
    return out
