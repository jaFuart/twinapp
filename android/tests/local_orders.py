"""Android 15 end-to-end checks for the local order feed.

Only for a disposable emulator with both order-fixture flavors and debug Twin.
Uses synthetic accounts, a local TLS gateway and local Mailpit. No real apps or phone.
"""
import argparse
import re
import time
from http.cookiejar import CookieJar
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_mail import APP, Phone, new_account, post_json, wifi_target
from local_notifications import send_mail

SHOP = "ru.ukrytie.ordersample"
OTHER = SHOP + ".other"
LISTENER = APP + "/" + APP + ".OrderListener"


class OrdersPhone(Phone):
    def locate(self, text, *, scroll=False, exact=False):
        """Use visible accessibility labels rather than screen positions."""
        def matches(n):
            return n["enabled"] == "true" and any(
                s.casefold() == text.casefold() or (not exact and s.casefold().startswith(text.casefold()))
                for s in (n["text"], n["content-desc"])
            )
        if not scroll:
            return self.find(matches, text)
        for _ in range(5):
            nodes = self.nodes()
            item = next((node.attrib for node in nodes if matches(node.attrib)), None)
            if item:
                return item
            views = [n for n in nodes if n.get("scrollable") == "true"]
            if not views:
                time.sleep(0.25)
                continue
            left, top, right, bottom = map(int, re.findall(r"\d+", views[-1].get("bounds")))
            x, dy = str((left + right) // 2), (bottom - top) // 5
            self.run("shell", "input", "swipe", x, str(bottom - dy), x, str(top + dy), "270")
        raise AssertionError("Missing control: " + text)

    def choose(self, text, **opts):
        self.tap(self.locate(text, **opts))

    def start(self, pkg=APP):
        target = pkg + "/" + (APP + ".MainActivity" if pkg == APP else SHOP + ".ShopActivity")
        self.run("shell", "am", "start", "-W", "-n", target)

    def post(self, *buttons, pkg=SHOP):
        self.start(pkg)
        for button in buttons:
            self.choose(button, exact=True)
        self.locate("Заказ № ")
        self.start()

    def authorize(self, enabled):
        # The Android test harness only operates on an emulator with a synthetic account.
        op = "allow_listener" if enabled else "disallow_listener"
        self.run("shell", "cmd", "notification", op, LISTENER)
        for _ in range(10):
            listeners = self.run("shell", "settings", "get", "secure", "enabled_notification_listeners")
            if ("OrderListener" in listeners) == enabled:
                return
            time.sleep(.2)
        raise AssertionError("Android did not apply notification listener access")

    def back(self):
        self.run("shell", "input", "keyevent", "KEYCODE_BACK")

    def capture(self):
        return [s for node in self.nodes() for s in (node.get("text"), node.get("content-desc")) if s]

    def count(self, total):
        self.locate("Найдено · " + str(total), exact=True)

    def login(self, email, password):
        self.locate("Вход в Твин")
        self.input_fields([email, password])
        if "mInputShown=true" in self.run("shell", "dumpsys", "input_method"):
            self.back()
        self.click("Войти")
        self.locate("Карточки", exact=True)


def fixtures():
    web = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(web)
    csrf = post_json(web, "auth/login", {"email": email, "password": password})["csrf_token"]

    def card(label):
        return post_json(web, "identities", {"label": label, "site_host": "orders.example.test"}, csrf)

    first = card("OrdersAlpha")
    second = card("OrdersBeta")
    return email, password, first, second


def configure(p, wifi):
    assert not p.run("reverse", "--list").strip()
    assert "wlan0" in p.run("shell", "ip", "route", "get", urlsplit(wifi).hostname)
    p.authorize(False)
    assert "Success" in p.run("shell", "pm", "clear", APP)
    for pkg in (SHOP, OTHER):
        assert "Success" in p.run("shell", "pm", "clear", pkg)
        p.run("shell", "pm", "grant", pkg, "android.permission.POST_NOTIFICATIONS")
    p.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
          "-d", "twinapp://connect?url=" + quote(wifi, safe=""), "-p", APP)
    p.click("Подключиться по Wi-Fi")


def enable(p):
    p.click("Лента")
    p.locate("Пока нет событий")
    p.click("Приложения")
    p.click("Добавить приложение")
    p.locate("Магазин или доставка")
    p.input_fields(["ordersample"])
    if "mInputShown=true" in p.run("shell", "dumpsys", "input_method"):
        p.back()
    p.choose("Тестовый магазин", scroll=True)
    p.choose("OrdersAlpha")
    p.choose("Далее")
    p.choose("Сохранить", exact=True)
    p.choose("Включить сбор")
    p.choose("Отмена")
    p.locate("Сбор выключен")
    p.choose("Включить сбор")
    p.choose("Открыть настройки")
    p.find(lambda n: n["package"] == "com.android.settings", "Android access settings")
    p.authorize(True)
    p.start()
    p.locate("Сбор включён")
    p.click("Назад")
    p.locate("Пока нет событий")
    print("PASS independent opt-in, cancellation, app picker, account and Android consent", flush=True)


def exercise(p, first):
    p.post("Заказ оформлен", pkg=OTHER)
    p.post("Пример с кодом", "Пример рекламы")
    p.locate("Пока нет событий")
    p.post("Заказ оформлен", "Заказ оформлен")
    p.count(1)
    p.locate("Заказ оформлен · № 421")
    p.locate("OrdersAlpha")
    p.post("Заказ в пути", "Электронный чек")
    p.count(3)
    p.locate("Электронный чек · № 421")
    assert any("2 490,50 ₽" in t for t in p.capture())
    print("PASS real notifications, source isolation, code and ad exclusion, receipt, duplicate and update",
          flush=True)
    p.choose("Фильтр · Все")
    p.choose("Доставки · 1")
    p.count(1)
    p.locate("Заказ в пути · № 421")
    p.click("Сбросить")
    p.input_fields(["421"])
    p.back()
    p.count(3)
    p.click("Сбросить")
    p.input_fields(["000123"])
    p.back()
    p.locate("Совпадений нет")
    p.click("Сбросить")
    p.count(3)
    p.choose("Электронный чек · № 421")
    p.choose("Закрыть")
    p.choose("Фильтр · Все")
    p.choose("Непрочитанные · 2")
    p.count(2)
    p.click("Сбросить")
    print("PASS combined search, status filter, empty state, resetting, local read marker", flush=True)
    send_mail(first["email_alias"]["address"], "Заказ № 421 в пути", "Delivery fixture email")
    for _ in range(4):
        p.click("Обновить")
        if any("+ письмо" in value for value in p.capture()):
            break
    p.count(3)
    p.choose("Фильтр · Все")
    p.choose("Письма · 1")
    p.count(1)
    p.choose("Заказ в пути · № 421")
    p.choose("Открыть письмо")
    p.locate("Delivery fixture email")
    p.click("Назад")
    p.locate("Фильтр · Письма")
    p.click("Сбросить")
    p.click("Назад")
    p.choose("OrdersAlpha", scroll=True)
    p.click("Лента карточки")
    p.count(3)
    p.click("Назад")
    p.click("Назад")
    p.choose("OrdersBeta", scroll=True)
    p.click("Лента карточки")
    p.locate("Пока нет событий")
    p.click("Назад")
    p.click("Назад")
    print("PASS merged mail + push, original message, card-local timeline, second account isolation", flush=True)


def verify_ambiguity(p):
    p.click("Лента")
    p.choose("Приложения · 1")
    p.choose("Изменить карточки", scroll=True)
    p.choose("OrdersBeta")
    p.choose("Далее")
    p.choose("Сохранить", exact=True)
    p.click("Назад")
    p.post("Сменить заказ", "Заказ оформлен")
    p.count(4)
    p.choose("Фильтр · Все")
    p.choose("Без карточки · 1")
    p.choose("Заказ оформлен · № 782")
    p.choose("Выбрать карточку")
    p.choose("OrdersBeta")
    p.locate("Совпадений нет")
    p.click("Сбросить")
    p.post("Заказ в пути")
    p.count(5)
    assert any("Заказ в пути · № 782. OrdersBeta" in t for t in p.capture())
    print("PASS ambiguous order is held for review, manual choice applies to subsequent stages", flush=True)


def controls(p, email, password):
    p.choose("Приложения · 1")
    p.choose("Приостановить сбор")
    p.locate("Сбор выключен")
    p.back()
    p.post("Можно забирать")
    p.count(5)
    p.choose("Приложения · 1")
    p.choose("Включить сбор")
    p.choose("Включить", exact=True)
    p.locate("Сбор включён")
    p.back()
    p.authorize(False)
    p.post("Можно забирать")
    p.count(5)
    p.locate("Все карточки · Сбор остановлен")
    p.authorize(True)
    p.run("shell", "am", "force-stop", APP)
    p.start()
    p.login(email, password)
    p.click("Лента")
    p.count(5)
    files = p.run("exec-out", "run-as", APP, "cat", "shared_prefs/local_orders.xml")
    for secret in (SHOP, "OrdersAlpha", "OrdersBeta", "Лесной", "Электронный чек", "2 490,50"):
        assert secret not in files
    print("PASS pause, system revocation, encrypted history and restart", flush=True)
    p.click("Назад")
    p.click("Выйти")
    p.locate("Вход в Твин")
    p.post("Можно забирать")
    other = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    other_email, other_password = new_account(other)
    p.login(other_email, other_password)
    p.click("Лента")
    p.locate("Пока нет событий")
    p.choose("Приложения", exact=True)
    p.locate("Добавьте магазин или доставку")
    p.click("Назад")
    p.click("Назад")
    p.click("Выйти")
    p.login(email, password)
    p.click("Лента")
    p.count(5)
    p.choose("Приложения · 1")
    p.choose("Очистить историю", scroll=True)
    p.choose("Очистить", exact=True)
    p.click("Назад")
    p.count(1)
    p.locate("Заказ № 421 в пути")
    p.choose("Приложения · 1")
    p.choose("Отключить приложение", scroll=True)
    p.choose("Отключить", exact=True)
    p.locate("Добавьте магазин или доставку")
    p.back()
    p.back()
    p.click("Выйти")
    print("PASS logout stops collection, other account starts empty, local clear retains mail, disconnect", flush=True)


def card_setup(p, wifi):
    """Test sign-in hints separately from general opt-in and verify offline posting."""
    from local_autofill import prepare
    email, password, cards, _ = prepare("https://orders.example.test")
    configure(p, wifi)
    p.login(email, password)
    p.choose(cards[0]["label"], scroll=True)
    p.choose("Приложения для входа")
    if "Разблокировать" in p.capture():
        p.input_fields([password])
        p.choose("Разблокировать")
    p.choose("Добавить приложение")
    p.choose("Тестовый магазин", scroll=True)
    p.choose("Привязать", exact=True)
    p.locate("Убрать привязку")
    p.click("Назад")
    p.choose("Лента карточки", scroll=True)
    p.locate("Пока нет событий")
    p.choose("Приложения")
    p.locate("Для входа в эту карточку")
    p.locate("Добавьте магазин или доставку")
    assert LISTENER not in p.run("shell", "settings", "get", "secure", "enabled_notification_listeners")
    p.choose("Выбрать для ленты")
    assert p.locate(cards[0]["label"])["checked"] == "true"
    assert p.locate(cards[1]["label"])["checked"] == "false"
    p.choose("Далее")
    p.choose("Сохранить", exact=True)
    p.locate("Сбор выключен")
    p.authorize(True)
    p.choose("Включить сбор")
    p.choose("Включить", exact=True)
    p.locate("Сбор включён")
    p.click("Назад")
    print("PASS matching sign-in app suggested without consent, only the opened card was preselected", flush=True)

    mobile = p.run("shell", "settings", "get", "global", "mobile_data").strip()
    assert mobile in ("0", "1")
    try:
        if mobile == "1":
            p.run("shell", "svc", "data", "disable")
        p.run("shell", "svc", "wifi", "disable")
        end = time.monotonic() + 20
        while "Active default network: none" not in p.run("shell", "dumpsys", "connectivity"):
            assert time.monotonic() < end, "Emulator still connected"
            time.sleep(.5)
        p.post("Можно забирать")
        p.count(1)
        p.choose("Можно забирать · № 421")
        p.choose("Открыть приложение")
        p.find(lambda n: n["package"] == SHOP, "original signed application")
        p.start()
        p.count(1)
        print("PASS offline delivery, source launch and return to scoped feed", flush=True)
    finally:
        try:
            p.run("shell", "svc", "wifi", "enable")
            end = time.monotonic() + 25
            while "Active default network: none" in p.run("shell", "dumpsys", "connectivity"):
                assert time.monotonic() < end, "Wi-Fi did not reconnect"
                time.sleep(.5)
        finally:
            if mobile == "1":
                p.run("shell", "svc", "data", "enable")
    p.choose("Приложения · 1")
    p.choose("Отключить приложение", scroll=True)
    p.choose("Отключить", exact=True)
    p.locate("Добавьте магазин или доставку")
    p.click("Назад")
    p.locate("Пока нет событий")
    p.click("Назад")
    p.choose("Приложения для входа")
    p.locate("Убрать привязку")
    p.click("Назад")
    p.click("Назад")
    p.click("Выйти")
    print("PASS app removal clears status history but keeps autofill binding", flush=True)


def upgrade(p, wifi, previous):
    """Reinstall the previous debug build on this disposable emulator and upgrade it in place."""
    from pathlib import Path
    current = Path(__file__).resolve().parents[1] / "app/build/outputs/apk/debug/app-debug.apk"
    assert current.is_file() and Path(previous).is_file()
    p.authorize(False)
    assert "Success" in p.run("shell", "pm", "clear", APP)
    assert "Success" in p.run("install", "-r", "-d", previous)
    previous_name = re.search(r"versionName=(\S+)", p.run("shell", "dumpsys", "package", APP))[1]
    assert previous_name in {"0.10.0", "0.11.0", "0.12.0"}
    email, password, first, _ = fixtures()
    configure(p, wifi)
    p.login(email, password)
    p.choose("OrdersAlpha", scroll=True)
    p.locate(first["email_alias"]["address"])
    p.run("shell", "am", "force-stop", APP)
    assert "Success" in p.run("install", "-r", str(current))
    assert "versionName=0.14.0" in p.run("shell", "dumpsys", "package", APP)
    p.start()
    p.login(email, password)
    p.choose("OrdersAlpha", scroll=True)
    p.locate(first["email_alias"]["address"])
    p.choose("Лента карточки", scroll=True)
    p.locate("Пока нет событий")
    p.choose("Приложения")
    p.locate("Добавьте магазин или доставку")
    assert LISTENER not in p.run("shell", "settings", "get", "secure", "enabled_notification_listeners")
    p.click("Назад")
    p.click("Назад")
    p.click("Назад")
    p.click("Выйти")
    print(f"PASS {previous_name} update kept pairing and alias, no new collection or permission by default", flush=True)


def run(adb, serial, wifi, scoped=False, upgrade_from=None):
    phone = OrdersPhone(adb, serial)
    try:
        if upgrade_from:
            return upgrade(phone, wifi, upgrade_from)
        if scoped:
            return card_setup(phone, wifi)
        email, password, first, _ = fixtures()
        configure(phone, wifi)
        phone.login(email, password)
        enable(phone)
        exercise(phone, first)
        verify_ambiguity(phone)
        controls(phone, email, password)
    finally:
        phone.authorize(False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", type=wifi_target, required=True)
    scenarios = cli.add_mutually_exclusive_group()
    scenarios.add_argument("--scoped", action="store_true", help="Sign-in suggestion and offline card setup")
    scenarios.add_argument("--upgrade-from", help="Path to a previously signed Twin 0.10.0, 0.11.0 or 0.12.0 debug APK")
    run(**vars(cli.parse_args()))
