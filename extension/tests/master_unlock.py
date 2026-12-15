"""Check the actual toolbar in an isolated Chromium profile with a synthetic account and API."""
import base64
import hashlib
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

# Chromium rejects a manually loaded extension tree containing __pycache__.
sys.dont_write_bytecode = True
from credential_forms import FORM as LOGIN
from registration_forms import FORM as SIGNUP


EXTENSION = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXTENSION))
sys.path.insert(0, str(EXTENSION.parent / "web" / "tests"))
from build import DEV, files
from extension_action import load_extension, toolbar_popup


ORIGIN = "https://shop.example.test"
ACCOUNT = "fake-account-password"
MASTER = "  extension test phrase  "
NEXT = "another local passphrase"
SLOT = "wrappedVault:local-test"


def browser(pw, profile, folder, key, key_id):
    binary = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    ctx = pw.chromium.launch_persistent_context(
        str(profile), channel=None if binary else "chromium", executable_path=binary, headless=True,
        args=["--enable-unsafe-extension-debugging"], ignore_default_args=["--disable-extensions"],
    )
    load_extension(ctx, folder)
    ctx.route(ORIGIN + "/**", lambda route: route.fulfill(
        body=SIGNUP if route.request.url.endswith("/signup") else LOGIN, content_type="text/html; charset=utf-8"))
    worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    worker.evaluate("""async ({key_id, origin, account, blocked}) => {
      if (!(await chrome.storage.local.get('linkedAccount')).linkedAccount)
        await chrome.storage.local.set({linkedAccount:{id:'local-test',token:'synthetic-token'}});
      globalThis.proofs = 0;
      globalThis.fetch = async (url, init) => {
        const body = JSON.parse(init.body);
        if (blocked.some(value => init.body.includes(value))) throw Error('Secret in network payload');
        if (url.endsWith('/disconnect')) return Response.json({});
        if (body.origin !== origin) throw Error('Wrong origin');
        if (url.endsWith('/site/lookup')) return Response.json({state:'absent',site_host:new URL(origin).hostname});
        if (url.endsWith('/credentials/unlock')) {
          proofs++;
          if (Object.keys(body).sort().join() !== 'code,origin,password') throw Error('Unexpected payload');
          if (body.password !== account || body.code !== '123456')
            return Response.json({error:{code:'BAD_CREDENTIALS', message:'Проверьте пароль аккаунта'}}, {status:403});
          return Response.json({grant:'test-grant',expires_at:Math.floor(Date.now()/1000)+300,key_id});
        }
        if (body.grant !== 'test-grant') throw Error('No grant');
        if (url.endsWith('/credentials/registration-status')) return Response.json({state:'new',version:0,key_id});
        if (url.endsWith('/credentials/list')) return Response.json({items:[],key_id});
        throw Error('Unexpected API call');
      };
    }""", {"key_id": key_id, "origin": ORIGIN, "account": ACCOUNT, "blocked": [key, MASTER.strip(), NEXT]})
    return ctx, worker


def record(worker):
    return worker.evaluate("async name => (await chrome.storage.local.get(name))[name]", SLOT)


def enter(popup, prefix, mode, key=None, master=None, confirm=None, account=ACCOUNT):
    def fill(name, text):
        popup.click("#" + prefix + "-" + name)
        popup.command("Input.insertText", {"text": text})

    popup.evaluate(f"""(() => {{
      const select = document.getElementById('{prefix}-vault-mode');
      select.value = '{mode}';
      if (!select.value) throw Error('Missing unlock mode');
      select.dispatchEvent(new Event('change'));
    }})()""")
    proof = "" if prefix == "login" else "unlock-"
    fill(proof + "password", account)
    fill(proof + "code", "123456")
    if key is not None:
        fill("vault-key", key)
    if master is not None:
        fill("master-password", master)
    if mode == "set":
        fill("master-confirm", confirm if confirm is not None else master)
    popup.click("#" + prefix + "-unlock")


def run():
    raw = secrets.token_bytes(32)
    key = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    key_id = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        profile = Path(work) / "profile"
        folder = Path(work) / "extension"
        folder.mkdir()
        for name, data in files(DEV).items():
            (folder / name).write_bytes(data)
        ctx, worker = browser(pw, profile, folder, key, key_id)
        try:
            page = ctx.pages[0]
            page.goto(ORIGIN + "/signup")
            with toolbar_popup(ctx, page) as popup:
                popup.wait("document.querySelector('#registration-auth')?.getClientRects().length", "signup")
                enter(popup, "registration", "set", key, MASTER, "different")
                popup.wait("document.querySelector('#registration-feedback').textContent.includes('не совпадают')", "confirmation")
                assert worker.evaluate("proofs") == 0 and not record(worker)
                popup.evaluate("document.querySelector('#registration-auth').reset()")
                enter(popup, "registration", "set", key, ACCOUNT)
                popup.wait("document.querySelector('#registration-feedback').textContent.includes('отличаться')", "separation")
                assert worker.evaluate("proofs") == 0 and not record(worker)
                enter(popup, "registration", "set", key, MASTER)
                popup.wait("document.querySelector('#registration-apply')?.getClientRects().length", "signup unlocked")
                assert popup.evaluate("[...document.querySelectorAll('#registration-auth input')].every(i => !i.value)")
                saved = record(worker)
                assert sorted(saved) == ["ciphertext", "keyId", "nonce", "salt", "v"] and saved["keyId"] == key_id
                storage = worker.evaluate("async () => [await chrome.storage.local.get(null), await chrome.storage.session.get(null)]")
                assert all(value not in json.dumps(storage) for value in (key, ACCOUNT, MASTER.strip()))
        finally:
            ctx.close()

        # Real profile restart. Only the wrapped copy survives, never the API grant.
        ctx, worker = browser(pw, profile, folder, key, key_id)
        try:
            page = ctx.pages[0]
            page.goto(ORIGIN + "/login")
            with toolbar_popup(ctx, page) as popup:
                popup.click("#login-open")
                assert popup.evaluate("document.querySelector('#login-vault-mode').value === 'master'")
                enter(popup, "login", "master", master=MASTER.strip())
                popup.wait("document.querySelector('#login-feedback').textContent.includes('не подошёл')", "wrong passphrase")
                assert worker.evaluate("proofs") == 0 and record(worker) == saved
                enter(popup, "login", "master", master=MASTER, account="wrong account proof")
                popup.wait("document.querySelector('#login-feedback').textContent.includes('пароль аккаунта')", "wrong account")
                assert worker.evaluate("proofs") == 1 and record(worker) == saved
                assert popup.evaluate("[...document.querySelectorAll('#login-auth input')].every(i => !i.value)")
                enter(popup, "login", "master", master=MASTER)
                popup.click("#login-lock")
                popup.click("#login-open")
                enter(popup, "login", "forget", secrets.token_urlsafe(32))
                popup.wait("document.querySelector('#login-feedback').textContent.includes('не подходит')", "wrong key")
                assert record(worker) == saved
                enter(popup, "login", "key", key)
                popup.click("#login-lock")
                assert record(worker) == saved
                popup.click("#login-open")
                enter(popup, "login", "set", key, NEXT)
                popup.click("#login-lock")
                assert record(worker)["ciphertext"] != saved["ciphertext"]
                popup.click("#login-open")
                enter(popup, "login", "master", master=NEXT)
                popup.click("#login-lock")
                popup.click("#login-open")
                enter(popup, "login", "forget", key)
                popup.click("#login-lock")
                assert not record(worker)
                popup.click("#login-open")
                assert popup.evaluate("document.querySelector('#login-vault-mode').value === 'key'")
                enter(popup, "login", "set", key, MASTER)
                popup.click("#login-lock")
                assert record(worker)
                popup.click("#disconnect")
                popup.wait("document.querySelector('#connect')?.getClientRects().length", "disconnect")
                assert not record(worker)
        finally:
            ctx.close()
    print("PASS toolbar master setup, confirmation, isolated storage, restart, fallback, change, removal and disconnect")


if __name__ == "__main__":
    run()
