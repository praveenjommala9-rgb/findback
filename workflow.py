"""Pure validation and recovery state transitions."""
import base64
import hashlib
import io
import re
import secrets
from datetime import datetime
from PIL import Image, ImageOps
from matching import signature

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{16}", value):
        raise ValueError("Invalid report or claim number.")
    return value

def clean_text(value, maximum, minimum=1):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValueError(f"Enter {minimum}–{maximum} characters.")
    return value.strip()

def report_data(data):
    if data.get("kind") not in ("Lost", "Found"):
        raise ValueError("Choose Lost or Found.")
    when = clean_text(data.get("when"), 30)
    try:
        dt = datetime.fromisoformat(when)
        if dt.tzinfo is not None or "T" not in when:
            raise ValueError
        when = dt.isoformat(timespec="minutes")
    except ValueError:
        raise ValueError("Choose the date and time (campus local time).") from None
    photo = data.get("photo")
    try:
        if not isinstance(photo, str) or len(photo)>470000:
            raise ValueError
        raw = base64.b64decode(photo, validate=True)
        if len(raw)>350000:
            raise ValueError
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != "JPEG" or image.width*image.height>4000000:
                raise ValueError
            # Decode, re-encode and remove all metadata before cloud storage.
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((700,700))
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=75)
            raw=out.getvalue()
        if len(raw)>350000:
            raise ValueError
        feature=signature(base64.b64encode(raw).decode())
        if not feature:
            raise ValueError
    except (ValueError, OSError, Image.DecompressionBombError, TypeError):
        raise ValueError("Attach a valid JPEG item photo under 350 KB after compression.") from None
    return {"kind":data["kind"],"description":clean_text(data.get("description"),300),
            "place":clean_text(data.get("place"),100),"moment":when,
            "signature":feature,"consent":data.get("ai_consent") is True,"state":"Open"},raw

def decision(claim, lost, found, data):
    action = data.get("action")
    if claim["state"] == "Pending" and action == "Reject":
        return "Rejected"
    if claim["state"] == "Pending" and action == "Approve":
        if data.get("verified") is not True:
            raise ValueError("Confirm that the private detail was physically verified.")
        if lost["state"] != "Open" or found["state"] != "Open":
            raise ValueError("One item already belongs to another approved claim.")
        return "Approved"
    if claim["state"] == "Approved" and action == "Handover":
        code = data.get("code", "")
        if not isinstance(code,str) or not secrets.compare_digest(claim["receipt"],digest(code.strip())):
            raise ValueError("Pickup code does not match.")
        if data.get("verified") is not True:
            raise ValueError("Confirm physical handover.")
        if any(r["state"]!="Reserved" or r.get("reservation")!=claim["id"] for r in (lost,found)):
            raise ValueError("Reservation is no longer valid.")
        return "Recovered"
    raise ValueError("This action is unavailable.")
