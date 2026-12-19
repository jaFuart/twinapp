"""Only plain text leaves the local message parser. No remote resources are fetched."""
import re
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

MAX_MIME = 10 * 1024 * 1024
MAX_TEXT = 512 * 1024
WIRE_REF = re.compile(r"<[^<>\s]{1,250}>")
LOCAL_PART = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~.-]{1,64}\Z")
DOMAIN = re.compile(r"(?=.{1,253}\Z)(?:[A-Za-z0-9](?:[-A-Za-z0-9]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[-A-Za-z0-9]{0,61}[A-Za-z0-9])?\Z")


def canonical_address(value):
    if not value or len(value) > 254 or value.count("@") != 1:
        return None
    local, domain = value.rsplit("@", 1)
    if not LOCAL_PART.fullmatch(local) or local.startswith(".") or local.endswith(".") or ".." in local:
        return None
    try:
        domain = domain.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not DOMAIN.fullmatch(domain):
        return None
    return f"{local}@{domain}"


class VisibleText(HTMLParser):
    hidden = {"script", "style", "iframe", "object", "head", "svg", "form", "template"}
    blocks = {"p", "div", "br", "li", "tr", "h1", "h2", "h3"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.depth += 1
        if not self.depth and tag in self.blocks:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if not self.depth:
            self.text.append(data)


@dataclass
class Parsed:
    sender: str = ""
    subject: str = ""
    body: str = ""
    reason: str = ""
    references: tuple = ()
    wire_id: str = ""
    can_reply: bool = False
    forward: bool = False
    files: list[tuple[str, str, bytes]] = field(default_factory=list)


def _single_address(message, header):
    fields = message.get_all(header, [])
    if len(fields) != 1 or fields[0].defects:
        return None
    addresses = fields[0].addresses
    if len(addresses) != 1:
        return None
    return canonical_address(addresses[0].addr_spec)


def parse_mime(raw):
    parsed = Parsed()
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        parsed.sender = _single_address(msg, "From") or ""
        if not parsed.sender:
            parsed.reason = "ambiguous_from"
        reply_to = _single_address(msg, "Reply-To") if "Reply-To" in msg else parsed.sender
        parsed.subject = " ".join(str(msg.get("Subject", "")).split())[:200]
        parsed.wire_id = str(msg.get("Message-ID", "")).strip()
        if not WIRE_REF.fullmatch(parsed.wire_id):
            parsed.wire_id = ""
        refs = " ".join(str(msg.get(k, "")) for k in ("References", "In-Reply-To"))
        parsed.references = tuple(WIRE_REF.findall(refs)[-24:])
        if msg.defects:
            parsed.reason = "malformed"
        stack = [(msg, 0)]
        plain, html = [], []
        total = count = 0
        while stack:
            part, depth = stack.pop()
            count += 1
            if count > 50 or depth > 10:
                parsed.reason = "mime_limits"
                break
            kind = part.get_content_type()
            if part.get_filename() or part.get_content_disposition() == "attachment" or kind.startswith("image/"):
                from .attachments import COUNT_LIMIT, TOTAL_LIMIT, unpack
                file = unpack(part)
                if (not file or len(parsed.files) >= COUNT_LIMIT
                        or sum(len(entry[2]) for entry in parsed.files) + len(file[2]) > TOTAL_LIMIT):
                    parsed.reason = "unsupported_attachment"
                    break
                parsed.files.append(file)
                continue
            if kind.startswith("multipart/") and part.is_multipart():
                stack.extend((child, depth + 1) for child in reversed(part.get_payload()))
                continue
            if kind not in {"text/plain", "text/html"}:
                parsed.reason = "unsupported_content"
                continue
            payload = part.get_payload(decode=True) or b""
            total += len(payload)
            if total > MAX_TEXT:
                parsed.reason = "mime_limits"
                break
            try:
                value = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            except LookupError:
                value = payload.decode("utf-8", errors="replace")
            if kind == "text/plain":
                plain.append(value)
            else:
                parser = VisibleText()
                parser.feed(value)
                parser.close()
                html.append("".join(parser.text))
        parsed.body = "\n".join(plain or html).replace("\x00", "").strip()
        automated = str(msg.get("Auto-Submitted", "no")).lower().strip() != "no"
        loop_marker = "X-Twin-Loop" in msg or "X-Ukrytie-Loop" in msg
        parsed.can_reply = bool(parsed.sender and reply_to == parsed.sender and not parsed.reason and not automated)
        parsed.forward = not parsed.reason and not automated and not loop_marker
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError, UnicodeError):
        return Parsed(reason="malformed")
    return parsed
