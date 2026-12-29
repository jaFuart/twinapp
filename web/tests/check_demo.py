"""Verify the offline page without loading an account or running a browser."""

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
import sys


class Demo(HTMLParser):
    def __init__(self):
        super().__init__()
        self.policy = []
        self.mode = None
        self.external = []
        self.scripts = []
        self.styles = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "html":
            self.mode = values.get("data-preview")
        elif tag == "meta" and values.get("http-equiv") == "Content-Security-Policy":
            self.policy.append(values["content"])
        elif tag in ("script", "style"):
            self.current = self.scripts if tag == "script" else self.styles
            self.current.append("")
        for attribute in ("src", "href"):
            if attribute in values and not values[attribute].startswith("data:"):
                self.external.append(tag)

    def handle_data(self, data):
        if self.current is not None:
            self.current[-1] += data

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.current = None


def verify(page):
    doc = Demo()
    doc.feed(page.read_text(encoding="utf-8"))
    doc.close()
    assert doc.mode == "demo" and len(doc.policy) == 1
    assert len(doc.scripts) == len(doc.styles) == 1
    assert not doc.external, doc.external
    digest = hashlib.sha384(doc.scripts[0].encode("utf-8")).digest()
    fingerprint = base64.b64encode(digest).decode("ascii")
    rules = {rule.strip() for rule in doc.policy[0].split(";")}
    for name in ("default-src", "connect-src", "base-uri", "form-action"):
        assert f"{name} 'none'" in rules, name
    assert f"script-src 'sha384-{fingerprint}'" in rules
    # Quoted SVG data may itself contain a url() fragment in a filter.
    pattern = r'''url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"']+))\s*\)'''
    urls = [next(value for value in group if value) for group in re.findall(pattern, doc.styles[0])]
    assert urls and all(url.startswith(("data:", "#")) for url in urls)
    assert "twin.pult.skin" not in doc.scripts[0]
    assert ".pc-colors" not in doc.styles[0]
    assert "Интерактивный пульт Твина" in doc.scripts[0]
    assert {p.name for p in page.parent.iterdir()} == {page.name}, "Unexpected public file"
    print("Verified single-file demo", page.stat().st_size, "bytes")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
