"""Exercise Chromium's actual toolbar popup with the browser DevTools Extensions domain."""
import json
import time
from contextlib import contextmanager

from playwright.sync_api import expect


EXTENSION_ID = "honjpchgkgnglpodnnkeibokcmeooiag"
POPUP_URL = f"chrome-extension://{EXTENSION_ID}/popup.html"


def load_extension(context, folder):
    browser = context.browser.new_browser_cdp_session()
    try:
        installed = browser.send("Extensions.getExtensions")["extensions"]
        if not any(item["id"] == EXTENSION_ID and item["enabled"] for item in installed):
            loaded = browser.send("Extensions.loadUnpacked", {"path": str(folder.resolve())})
            assert loaded["id"] == EXTENSION_ID
    finally:
        browser.detach()


def wait_for_value(page, poll, label):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        value = poll()
        if value is not None:
            return value
        page.wait_for_timeout(40)
    raise AssertionError("Chromium did not return " + label)


class ToolbarPopup:
    def __init__(self, browser, session, shop):
        self.browser = browser
        self.session = session
        self.shop = shop
        self.replies = {}
        self.serial = 0
        browser.on("Target.receivedMessageFromTarget", self._receive)

    def _receive(self, event):
        if event["sessionId"] == self.session:
            message = json.loads(event["message"])
            if "id" in message:
                self.replies[message["id"]] = message

    def command(self, method, params, wait=True):
        self.serial += 1
        request_id = self.serial
        request = {"id": request_id, "method": method, "params": params}
        self.browser.send("Target.sendMessageToTarget", {"sessionId": self.session, "message": json.dumps(request)})
        if wait:
            reply = wait_for_value(self.shop, lambda: self.replies.pop(request_id, None), method)
            assert "error" not in reply, reply.get("error")
            return reply["result"]

    def evaluate(self, expression):
        result = self.command("Runtime.evaluate", {"returnByValue": True, "expression": expression})
        assert "exceptionDetails" not in result, "The toolbar popup evaluation failed"
        return result["result"].get("value")

    def wait(self, expression, label):
        return wait_for_value(self.shop, lambda: self.evaluate(expression) or None, label)

    def click(self, selector, closes_popup=False):
        point = self.wait(f"""(() => {{
            const button = document.querySelector({json.dumps(selector)});
            if (!button || button.disabled || !button.getClientRects().length) return null;
            button.scrollIntoView({{block: "nearest"}});
            const rect = button.getBoundingClientRect();
            return {{x: rect.x + rect.width / 2, y: rect.y + rect.height / 2}};
        }})()""", selector)
        mouse = {**point, "button": "left", "clickCount": 1}
        self.command("Input.dispatchMouseEvent", {**mouse, "type": "mousePressed"})
        self.command("Input.dispatchMouseEvent", {**mouse, "type": "mouseReleased"}, wait=not closes_popup)

    def tab_ids(self):
        targets = self.browser.send("Target.getTargets", {"filter": [{"type": "tab"}]})["targetInfos"]
        return {row["targetId"] for row in targets}


@contextmanager
def toolbar_popup(context, shop):
    browser = context.browser.new_browser_cdp_session()
    target = None
    try:
        shop.bring_to_front()
        tabs = browser.send("Target.getTargets", {"filter": [{"type": "tab"}]})["targetInfos"]
        matching = [tab["targetId"] for tab in tabs if tab["url"] == shop.url]
        assert len(matching) == 1
        browser.send("Extensions.triggerAction", {"id": EXTENSION_ID, "targetId": matching[0]})

        def popup_target():
            targets = browser.send("Target.getTargets")["targetInfos"]
            return next((t["targetId"] for t in targets if t["type"] == "page" and t["url"] == POPUP_URL), None)

        target = wait_for_value(shop, popup_target, "the toolbar popup")
        session = browser.send("Target.attachToTarget", {"targetId": target, "flatten": False})["sessionId"]
        yield ToolbarPopup(browser, session, shop)
    finally:
        if target and target in {t["targetId"] for t in browser.send("Target.getTargets")["targetInfos"]}:
            browser.send("Target.closeTarget", {"targetId": target})
            wait_for_value(shop, lambda: target not in {
                t["targetId"] for t in browser.send("Target.getTargets")["targetInfos"]} or None,
                "closure of the previous toolbar popup")
        browser.detach()


def check_vault_action(context, shop, alias, cabinet, vault_key):
    with toolbar_popup(context, shop) as popup:
        popup.wait("document.querySelector('#vault')?.getClientRects().length", "cabinet shortcut")
        assert popup.evaluate("document.querySelector('#address').value") == alias
        assert popup.evaluate("document.querySelector('#site-title').textContent") == "shop.localhost:8091"
        with context.expect_page() as requested:
            popup.click("#vault", closes_popup=True)
        page = requested.value
    try:
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name="shop.localhost", exact=True)).to_be_visible()
        expect(dialog.get_by_role("button", name="Вход", exact=True)).to_have_attribute("aria-pressed", "true")
        dialog.get_by_label("Ключ хранилища", exact=True).fill(vault_key)
        dialog.get_by_role("button", name="Разблокировать", exact=True).click()
        expect(dialog.get_by_role("heading", name="Данные для входа")).to_be_visible()
        assert page.url.startswith(cabinet + "/")
        dialog.get_by_role("button", name="Почта", exact=True).click()
        expect(dialog.locator(".address-box code")).to_have_text(alias)
    finally:
        page.close()
        shop.bring_to_front()
    print("PASS real toolbar popup opened the current site's credentials tab in the signed-in cabinet", flush=True)


def check_login_fill_action(context, shop, account_password, expected_card_id, expected_login, expected_password, master):
    """All values belong to the temporary local account and the local form fixture."""
    initial_url = shop.url
    shop.evaluate("window.addEventListener('submit', () => document.body.dataset.submitted = 'yes', true)")
    with toolbar_popup(context, shop) as popup:
        tabs = popup.tab_ids()
        popup.click("#login-open")
        assert popup.evaluate("document.querySelector('#login-vault-mode').value") == "master"
        assert popup.evaluate("document.querySelector('#login-vault-key').disabled")
        for attempt in [master + "wrong", master]:
            popup.click("#login-password")
            popup.command("Input.insertText", {"text": account_password})
            popup.click("#login-master-password")
            popup.command("Input.insertText", {"text": attempt})
            popup.click("#login-unlock")
            if attempt != master:
                popup.wait("document.querySelector('#login-feedback').textContent.includes('не подошёл')",
                           "a rejected master password")
                assert not popup.evaluate("document.querySelector('#login-card').getClientRects().length")
        popup.wait("document.querySelector('#login-card')?.getClientRects().length", "unlocked card list")
        assert popup.evaluate("document.querySelector('#login-password').value === ''")
        assert popup.evaluate("document.querySelector('#login-vault-key').value === ''")
        assert popup.evaluate("document.querySelector('#login-master-password').value === ''")
        ids = popup.evaluate("[...document.querySelector('#login-card').options].map(option => option.value).filter(Boolean)")
        assert len(ids) == 2 and expected_card_id in ids
        assert popup.evaluate("document.querySelector('#login-fill').disabled")
        popup.evaluate(f"""(() => {{
            const select = document.querySelector('#login-card');
            select.value = {json.dumps(expected_card_id)};
            select.dispatchEvent(new Event('change', {{bubbles:true}}));
        }})()""")
        popup.click("#login-fill")
        popup.wait("document.querySelector('#login-feedback').textContent.includes('Форма заполнена')", "form confirmation")
        assert shop.locator("#login").input_value() == expected_login
        assert shop.locator("#site-password").input_value() == expected_password
        assert shop.url == initial_url and shop.locator("body").get_attribute("data-submitted") is None
        assert popup.tab_ids() == tabs
        rendered = popup.evaluate("""[document.body.textContent,
            ...[...document.querySelectorAll('input, select, option')].map(el => el.value)]""")
        assert all(expected_password not in value for value in rendered)
        popup.click("#login-lock")
        popup.wait("document.querySelector('#login-open')?.getClientRects().length", "locked card list")
        assert popup.evaluate("document.querySelector('#login-card').options.length === 0")
    print("PASS master password after restart, wrong password rejection, chosen card, autofill and lock", flush=True)

