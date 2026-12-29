"""Embed a production web build into one offline, synthetic-data-only demo file."""
import base64
import hashlib
import re
import sys
from pathlib import Path


def data_url(path, media_type):
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{media_type};base64,{data}"


def package(dist, destination):
    html = (dist / "index.html").read_text(encoding="utf-8")
    if len(re.findall(r'<script\b', html)) != 1 or html.count('rel="stylesheet"') != 1:
        raise ValueError("The offline build requires one script and one stylesheet")
    css_path = re.search(r'href="(/assets/[^"]+\.css)"', html)[1]
    js_path = re.search(r'src="(/assets/[^"]+\.js)"', html)[1]
    css = (dist / css_path.lstrip("/")).read_text(encoding="utf-8")
    # Inline only local design assets referenced by the compiled stylesheet.
    for asset in (dist / "iris").iterdir():
        mime = {".webp": "image/webp", ".woff2": "font/woff2"}.get(asset.suffix)
        if mime:
            css = css.replace("/iris/" + asset.name, data_url(asset, mime))
    js = (dist / js_path.lstrip("/")).read_text(encoding="utf-8").replace("</script", "<\\/script")
    js = js.replace('"/mark.svg"', '"' + data_url(dist / "mark.svg", "image/svg+xml") + '"')
    html = re.sub(r'<script type="module"[^>]+></script>', "", html)
    html = re.sub(r'<link rel="stylesheet"[^>]+>', lambda _: f"<style>{css}</style>", html)
    html = re.sub(r'<link rel="(?:manifest|apple-touch-icon)"[^>]+>', "", html)
    html = html.replace('href="/mark.svg"', 'href="' + data_url(dist / "mark.svg", "image/svg+xml") + '"')
    html = html.replace('<html lang="ru">', '<html lang="ru" data-preview="demo">')
    notices = [p.stem + "\n" + p.read_text(encoding="utf-8") for p in sorted((dist / "licenses").glob("*.txt"))]
    if notices:
        html = html.replace("</head>", "<!--\n" + "\n\n".join(notices).replace("--", "—") + "\n-->\n</head>")
    # The standalone demo has one inlined entry point and no network access.
    fingerprint = base64.b64encode(hashlib.sha384(js.encode("utf-8")).digest()).decode("ascii")
    offline = (f"default-src 'none'; connect-src 'none'; script-src 'sha384-{fingerprint}'; img-src data:; font-src data:; "
               "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
    html, policies = re.subn(r'<meta http-equiv="Content-Security-Policy"[^>]+>', lambda _:
                  f'<meta http-equiv="Content-Security-Policy" content="{offline}" />', html)
    html = html.replace("</body>", f'<script type="module">{js}</script></body>')
    if policies != 1 or 'data-preview="demo"' not in html or '<script type="module">' not in html:
        raise ValueError("Missing standalone demo marker or policy")
    if re.search(r'<(?:script|link)\b[^>]*\b(?:src|href)="(?!data:)', html, re.I):
        raise ValueError("The demo must not reference external scripts or styles")
    if re.search(r'url\(\s*["\']?(?:https?:|/|\.\.?/)', css):
        raise ValueError("The stylesheet still needs an external resource")
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(html, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    package(Path(sys.argv[1]), Path(sys.argv[2]))
