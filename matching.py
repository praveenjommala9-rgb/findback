"""Bounded, explainable multimodal candidate ranking."""
import base64
import io
import re
from datetime import datetime
from PIL import Image, ImageOps

ALIASES = {"earbuds":"buds", "earbud":"buds", "earphones":"buds", "bud":"buds"}
STOP = set("a an the my is at in near on and of lost found black blue red white green small large".split())

def words(text):
    return {ALIASES.get(w,w) for w in re.findall(r"\w+",text.lower()) if w not in STOP}

def signature(photo):
    try:
        with Image.open(io.BytesIO(base64.b64decode(photo))) as im:
            if im.format != "JPEG" or im.width * im.height > 4000000:
                return None
            thumb = ImageOps.exif_transpose(im).convert("RGB").resize((8,8),Image.Resampling.BILINEAR)
            return thumb.tobytes()
    except (ValueError, OSError, Image.DecompressionBombError):
        return None

def evaluate(lost, found):
    shared = sorted(words(lost["description"]) & words(found["description"]))
    reasons = ["Shared item description: " + ", ".join(shared)] if shared else ["Descriptions use different words"]
    same_place = " ".join(lost["place"].lower().split()) == " ".join(found["place"].lower().split())
    if same_place:
        reasons.append("Same reported location")
    try:
        a = datetime.fromisoformat(lost["moment"])
        b = datetime.fromisoformat(found["moment"])
        delta = (b-a).total_seconds()/60
        close = 0 <= delta <= 1440
        if close:
            reasons.append(f"Found {int(delta)} minutes after loss")
    except (ValueError, TypeError):
        close = False
    first, second = lost["signature"],found["signature"]
    similar = False
    if first and second:
        diff = sum(abs(x-y) for x,y in zip(first,second))/len(first)
        similar = diff <= 28
        reasons.append("Similar photo colours and layout" if similar else "Photos differ in colour or layout")
    else:
        reasons.append("Photo comparison unavailable")
    if not ((shared and (similar or (same_place and close))) or (similar and same_place and close)):
        return None
    return {"lost":lost["id"],"found":found["id"],"item":lost["description"],
            "found_item":found["description"],"reasons":reasons,
            "rank":2*int(similar)+int(same_place)+int(close)+int(bool(shared))}
