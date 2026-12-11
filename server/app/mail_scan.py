"""Content verdicts obtained directly from the private mail scanners."""
import http.client
import json
import math
import socket
import struct


def clam_verdict(raw):
    with socket.create_connection(("clamav", 3310), timeout=8) as stream:
        stream.sendall(b"zINSTREAM\0")
        for offset in range(0, len(raw), 65536):
            part = raw[offset:offset + 65536]
            stream.sendall(struct.pack("!I", len(part)) + part)
        stream.sendall(b"\0\0\0\0")
        result = bytearray()
        while len(result) < 4096 and not result.endswith(b"\0"):
            chunk = stream.recv(512)
            if not chunk:
                break
            result.extend(chunk)
    if result == b"stream: OK\0":
        return ""
    if result.endswith(b" FOUND\0"):
        return "scanner_detected"
    return "scanner_unavailable"


def content_verdict(raw):
    # Postfix passes original client information to its milter. This second check is
    # content-only. Untrusted MIME headers never substitute for a scanner result.
    connection = http.client.HTTPConnection("rspamd", 11333, timeout=15)
    try:
        connection.request("POST", "/checkv2", raw, {"Content-Type": "message/rfc822", "Flags": "no_log,pass_all"})
        response = connection.getresponse()
        if response.status != 200:
            return "scanner_unavailable"
        result = json.loads(response.read(256 * 1024))
        value = result["score"]
        if (result.get("is_skipped", False) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not isinstance(result["symbols"], dict)):
            return "scanner_unavailable"
        symbols = result["symbols"]
        if "CLAM_VIRUS" in symbols:
            return "scanner_detected"
        if any(name.startswith("CLAM_VIRUS_") for name in symbols):
            return "scanner_uncertain"
        if value >= 6 or "DMARC_POLICY_REJECT" in symbols or result.get("action") in {"reject", "soft reject"}:
            return "content_risk"
        # A missing Rspamd AV symbol alone cannot prove that the configured engine ran.
        return clam_verdict(raw)
    except (OSError, http.client.HTTPException, KeyError, ValueError, TypeError):
        return "scanner_unavailable"
    finally:
        connection.close()
