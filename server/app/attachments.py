"""Inert download-only objects. Only ingress can attest a successful scan."""
import base64
import io
import re
import struct
import unicodedata
import zipfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import current_user
from .core import fail, now, open_seal, seal, uid
from .db import get_db
from .models import Attachment, Delivery, Message, User

router = APIRouter(tags=["Вложения"])
FILE_LIMIT = 5 * 1024 * 1024
TOTAL_LIMIT = 7 * 1024 * 1024
COUNT_LIMIT = 8
OFFICE = "application/vnd.openxmlformats-officedocument."
KINDS = {
    "pdf": "application/pdf", "txt": "text/plain", "png": "image/png", "jpg": "image/jpeg",
    "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif",
    "docx": OFFICE + "wordprocessingml.document", "xlsx": OFFICE + "spreadsheetml.sheet",
}


def office_document(blob, ext):
    if not blob.startswith(b"PK\x03\x04"):
        return False
    try:
        # Limit the central directory before allocating ZipInfo objects.
        if blob.count(b"PK\x01\x02") > 256:
            return False
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            parts = archive.infolist()
            if len(parts) > 256 or sum(p.file_size for p in parts) > 20 * 1024**2:
                return False
            root = "word/document.xml" if ext == "docx" else "xl/workbook.xml"
            names = set(archive.namelist())
            if root not in names or "[Content_Types].xml" not in names or len(names) != len(parts):
                return False
            for part in parts:
                name = part.filename.lower()
                if (part.orig_filename != part.filename or len(name) > 240 or any(ord(c) < 32 for c in name)
                        or part.flag_bits & 1 or part.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or name.startswith("/") or ".." in name or "\\" in name or ":" in name
                        or not name.endswith((".xml", ".rels", ".png", ".jpg", ".jpeg", "/"))
                        or "vbaproject" in name or "/embeddings/" in name or "/activex/" in name):
                    return False
            return True
    except (ValueError, zipfile.BadZipFile, zipfile.LargeZipFile, OverflowError, struct.error, NotImplementedError):
        return False


def matches(ext, data):
    if ext == "pdf":
        return data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82")
    if ext in ("jpg", "jpeg"):
        return data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    if ext == "webp":
        return (data.startswith(b"RIFF") and int.from_bytes(data[4:8], "little") == len(data) - 8
                and data[8:12] == b"WEBP" and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X"))
    if ext == "gif":
        return data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";")
    if ext == "txt":
        try:
            return b"\x00" not in data and bool(data.decode("utf-8-sig"))
        except UnicodeError:
            return False
    return ext in ("docx", "xlsx") and office_document(data, ext)


def unpack(part):
    kind = part.get_content_type()
    name = part.get_filename()
    if not name and kind.startswith("image/") and kind in KINDS.values():
        name = "image." + next(k for k, v in KINDS.items() if v == kind)
    if not name or part.is_multipart() or len(name) > 150:
        return None
    name = unicodedata.normalize("NFC", name).strip()
    if len(name.encode("utf-8")) > 240:
        return None
    stem, _, ext = name.rpartition(".")
    ext = ext.lower()
    if (ext not in KINDS or kind not in {KINDS[ext], "application/octet-stream"}
            or not re.fullmatch(r"[\w() +,№\[\]\-–—.]{1,125}", stem, re.UNICODE)
            or re.search(r"(?<![0-9])\.|\.(?![0-9])", stem)
            or not stem.strip() or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem.strip())):
        return None
    blob = part.get_payload(decode=True) or b""
    if part.defects or not 1 <= len(blob) <= FILE_LIMIT or not matches(ext, blob):
        return None
    return f"{stem.strip()}.{ext}", KINDS[ext], blob


def persist(db, message, files):
    for filename, mime, body in files:
        key = uid()
        context = f"attachment:{message.id}:{key}"
        db.add(Attachment(id=key, message_id=message.id, mime=mime, size=len(body),
                          filename=seal(filename, context + ":filename"),
                          content=seal(base64.b64encode(body).decode(), context + ":content")))


def filename(row):
    return open_seal(row.filename, f"attachment:{row.message_id}:{row.id}:filename")


def with_files(db, messages):
    by_id = {m["id"]: m for m in messages if m["state"] == "inbox" and m["direction"] == "in"}
    if by_id:
        forwards = (select(Delivery.message_id, Delivery.state).join(Message, Message.id == Delivery.message_id)
                    .where(Delivery.kind == "forward", Delivery.user_id == Message.user_id,
                           Delivery.message_id.in_(by_id)).order_by(Delivery.created_at, Delivery.id))
        for ident, state in db.execute(forwards):
            by_id[ident]["forward_state"] = state
        for row in db.scalars(select(Attachment).where(Attachment.message_id.in_(by_id)).order_by(Attachment.id)):
            by_id[row.message_id].setdefault("attachments", []).append({
                "id": row.id, "name": filename(row), "size": row.size, "type": row.mime})
    return messages


@router.get("/messages/{ident}/files/{file_id}")
def download(ident: str, file_id: str, request: Request,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    if request.headers.get("sec-fetch-site", "same-origin") not in {"none", "same-origin"}:
        fail(403, "ORIGIN_DENIED", "Откройте вложение из письма")
    row = db.scalar(select(Attachment).join(Message).where(
        Attachment.id == file_id, Attachment.message_id == ident, Message.user_id == user.id,
        Message.expires_at > now(), Message.direction == "in", Message.state == "inbox"))
    if not row:
        fail(404, "NOT_FOUND", "Вложение недоступно")
    name = quote(filename(row), safe="")
    body = base64.b64decode(open_seal(row.content, f"attachment:{ident}:{file_id}:content"), validate=True)
    return Response(body, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + name,
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cross-Origin-Resource-Policy": "same-origin",
        "X-Download-Options": "noopen",
    })
