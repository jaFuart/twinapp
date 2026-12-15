"""Use the Android system picker to fill a native app and local HTTPS form on a disposable emulator.

Install the debug builds of both fixture flavors and a supported browser. The browser
must trust the local form's certificate. Provide its HTTPS origin and a second HTTPS
origin for the same fixture without a saved login. Vault requests use pinned Wi-Fi.
"""
import argparse
import hashlib
from http.cookiejar import CookieJar
import json
import re
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

from local_mail import APP, ORIGIN, Phone, new_account, post_json, wifi_target

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web" / "tests"))
from vault_fixture import encrypt_box, new_vault


FIXTURE = "ru.ukrytie.training."
SERVICE = APP + "/.UkrytieAutofillService"
PICK = "Выбрать карточку Укрытия"


def start_vault(http, email, password):
    csrf = post_json(http, "auth/login", {"email": email, "password": password})["csrf_token"]
    post_json(http, "auth/step-up", {"password": password}, csrf)
    key, key_id = new_vault()
    post_json(http, "vault/key", {"key_id": key_id, "items": []}, csrf)
    return key, csrf


def enter_key(phone, key):
    phone.find(lambda n: n["text"] == "Ключ хранилища", "client-only vault key")
    phone.input_fields([key])
    if "mInputShown=true" in phone.run("shell", "dumpsys", "input_method"):
        phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
    click(phone, "Открыть хранилище")


def prepare(origin):
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    key, csrf = start_vault(http, email, password)
    tag = secrets.token_hex(4)
    items = []
    for i in range(2):
        label = "Autofill" + tag + str(i)
        login = "login" + tag + str(i) + "@example.test"
        secret = "Fixture" + secrets.token_hex(14)
        card = post_json(http, "identities", {"label": label, "site_host": urlsplit(origin).hostname}, csrf)
        packet = encrypt_box(key, card["id"], 1, secret)
        req = Request(ORIGIN + "/api/v1/identities/" + card["id"] + "/vault", method="PATCH",
                      data=json.dumps({"version": 0, "username": login, "box": packet}).encode(),
                      headers={"Origin": ORIGIN, "Content-Type": "application/json", "X-CSRF-Token": csrf})
        with http.open(req, timeout=7) as reply:
            assert json.load(reply)["password_count"] == 1
        signature = hashlib.sha256((login + "\n" + secret).encode()).hexdigest()
        items.append({"label": label, "login": login, "signature": signature})
    post_json(http, "auth/logout", {}, csrf)
    return email, password, items, key


def labeled(node, text):
    return any(s.casefold() == text.casefold() for s in (node["text"], node["content-desc"]))


def click(phone, text):
    phone.tap(phone.find(lambda n: n["enabled"] == "true" and labeled(n, text), text))


def picker(phone):
    action = phone.find(lambda n: labeled(n, PICK), "Android system autofill suggestion")
    # The system inflates the provider's RemoteViews, so its node package may be the provider.
    top = [line for line in phone.run("shell", "dumpsys", "activity", "activities").splitlines()
           if "topResumedActivity=" in line]
    assert top and all(APP not in line for line in top), "The picker should be offered over the receiving form"
    phone.tap(action)


def start_native(phone, variant, signature):
    pkg = FIXTURE + variant
    phone.run("shell", "am", "force-stop", pkg)
    phone.run("shell", "am", "start", "-W", "-n", pkg + "/ru.ukrytie.training.LoginActivity",
              "--es", "expected_sha256", signature)
    phone.tap(phone.find(lambda n: n["resource-id"] == pkg + ":id/username", "fixture username"))


def web_form(phone, browser, origin, signature):
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d",
              origin + "/login#" + signature, "-p", browser)
    phone.find(lambda n: n["text"] == "Local Autofill Shop", "trusted local HTTPS form")
    field = phone.find(lambda n: n["class"] == "android.widget.EditText" and
                                  n["resource-id"].split("/")[-1] == "username", "HTML login field")
    phone.tap(field)
    picker(phone)
    if any(n.get("text") == "Проверка сайта" for n in phone.nodes()):
        phone.input_fields([origin])
        click(phone, "Разрешить один раз")


def choose(phone, item):
    name = item["label"] + "\n" + item["login"]
    click(phone, name)
    click(phone, "Check form")
    for node in phone.nodes():
        if node.get("resource-id") == "org.mozilla.firefox:id/save_cancel":
            phone.tap(node.attrib)
            break
    phone.find(lambda n: n["text"] == "Login verified", "both form fields matched the selected credential")


def verify_biometrics(phone, item, email, password, key, finger):
    def system_prompt():
        phone.find(lambda n: n["package"] == "com.android.systemui" and labeled(n, "Отмена"),
                   "system BiometricPrompt for this operation")

    def touch():
        system_prompt()
        phone.run("emu", "finger", "touch", str(finger))
        time.sleep(0.5)
        phone.run("emu", "finger", "remove")

    def settings():
        phone.run("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")
        click(phone, "Хранилище паролей")

    def new_request():
        start_native(phone, "shop", item["signature"])
        picker(phone)
        phone.find(lambda n: n["text"] == "Ключ хранилища", "locked vault")

    def check_copy(present):
        raw = phone.run("shell", "run-as", APP, "cat", "shared_prefs/vault_biometric.xml")
        assert key not in raw and password not in raw
        assert ('name="wrapped"' in raw) == present
        assert ('name="nonce"' in raw) == present

    for cancel in (True, False):
        click(phone, "Включить биометрию")
        enter_key(phone, key)
        if cancel:
            system_prompt()
            phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
            phone.find(lambda n: n["text"] == "Включить биометрию" and n["checked"] == "false",
                       "cancelled setup returned to optional enrollment")
            check_copy(False)
            print("PASS cancelled enrollment kept the vault locked, no encrypted copy", flush=True)
        else:
            touch()
            choose(phone, item)
            check_copy(True)
            print("PASS enrolled test fingerprint, encrypted device copy, verified login", flush=True)

    phone.run("shell", "am", "force-stop", APP)
    phone.run("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")
    phone.find(lambda n: n["text"] == "Вход в Укрытие", "account login still required on restart")
    phone.input_fields([email, password])
    click(phone, "Войти")
    phone.find(lambda n: n["text"] == "Хранилище паролей", "signed in")
    new_request()
    click(phone, "Открыть по биометрии")
    system_prompt()
    phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
    click(phone, "Открыть по биометрии")
    check_copy(True)
    touch()
    choose(phone, item)
    print("PASS restart, account login, biometric cancellation, retry and verified login", flush=True)

    settings()
    click(phone, "Заблокировать")
    new_request()
    click(phone, "Открыть по биометрии")
    touch()
    choose(phone, item)
    print("PASS explicit lock requires a new biometric operation", flush=True)

    settings()
    click(phone, "Отключить биометрию")
    click(phone, "Отключить")
    check_copy(False)
    new_request()
    assert not any(labeled(n.attrib, "Открыть по биометрии") for n in phone.nodes())
    enter_key(phone, key)
    choose(phone, item)
    check_copy(False)
    print("PASS disabling biometrics removes the copy and manual recovery works", flush=True)


def run(adb, serial, wifi, origin, other, browser, target="both", finger=None):
    phone = Phone(adb, serial)
    assert not phone.run("reverse", "--list").strip(), "Remove all reverse tunnels before the Wi-Fi test"
    assert "wlan0" in phone.run("shell", "ip", "route", "get", urlsplit(wifi).hostname)
    email, password, cards, key = prepare(origin)
    previous = phone.run("shell", "settings", "get", "secure", "autofill_service").strip()
    try:
        phone.run("shell", "settings", "delete", "secure", "autofill_service")
        phone.run("shell", "am", "force-stop", APP)
        phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                  "-d", "ukrytie://connect?url=" + quote(wifi, safe=""), "-p", APP)
        click(phone, "Подключиться по Wi-Fi")
        phone.find(lambda n: n["text"] == "Вход в Укрытие", "paired owner login")
        phone.input_fields([email, password])
        click(phone, "Войти")
        click(phone, "Включить автозаполнение")
        provider = phone.find(lambda n: n["package"] == "com.android.settings" and labeled(n, "Укрытие"),
                              "Ukrytie in Android's autofill settings")
        phone.tap(provider)
        phone.tap(phone.find(lambda n: n["resource-id"] == "android:id/button1", "confirm autofill provider"))
        if any(n.get("package") == "com.android.settings" for n in phone.nodes()):
            phone.run("shell", "input", "keyevent", "KEYCODE_BACK")
        phone.find(lambda n: n["text"] == "Выключить автозаполнение", "enabled provider, returned to Cards")
        assert phone.run("shell", "settings", "get", "secure", "autofill_service").strip() in (
            SERVICE, APP + "/" + APP + ".UkrytieAutofillService")
        print("PASS enabled Ukrytie through the app and Android system settings", flush=True)
        phone.click(cards[0]["label"])
        click(phone, "Приложения для входа")
        if any(n.get("text") == "Разблокировать" for n in phone.nodes()):
            phone.input_fields([password])
            click(phone, "Разблокировать")
        click(phone, "Добавить приложение")
        click(phone, "Autofill Shop\n" + FIXTURE + "shop")
        click(phone, "Привязать")
        phone.find(lambda n: n["text"] == "Убрать привязку", "confirmed package and signer binding")

        start_native(phone, "shop", cards[0]["signature"])
        picker(phone)
        enter_key(phone, new_vault()[0])
        phone.find(lambda n: "Ключ не подходит" in n["text"], "incorrect vault key rejected")
        print("PASS incorrect vault key rejected before filling", flush=True)
        if finger is None:
            enter_key(phone, key)
            choose(phone, cards[0])
        else:
            verify_biometrics(phone, cards[0], email, password, key, finger)
        print("PASS native Android system suggestion, bound card, both credentials accepted", flush=True)

        start_native(phone, "unrelated", cards[0]["signature"])
        picker(phone)
        phone.find(lambda n: "Для этого приложения нет карточек" in n["text"], "unbound application rejected")
        assert not any(cards[0]["login"] in n.get("text", "") for n in phone.nodes())
        click(phone, "Закрыть")
        print("PASS unbound Android app cannot receive the bound card", flush=True)
        if target == "native":
            return

        web_form(phone, browser, origin, cards[1]["signature"])
        phone.find(lambda n: labeled(n, cards[0]["label"] + "\n" + cards[0]["login"]), "other matching account")
        choose(phone, cards[1])
        print("PASS real browser form, selected second saved account, both credentials accepted", flush=True)

        web_form(phone, browser, other, cards[1]["signature"])
        phone.find(lambda n: "нет активной карточки" in n["text"], "other HTTPS origin rejected")
        click(phone, "Закрыть")
        assert not phone.run("reverse", "--list").strip()
        print("PASS unrelated website has no suggested credentials; no ADB network tunnels", flush=True)
    finally:
        if previous in ("", "null"):
            phone.run("shell", "settings", "delete", "secure", "autofill_service")
        else:
            phone.run("shell", "settings", "put", "secure", "autofill_service", previous)


def https_origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.port not in (None, 443) or
            parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or
            not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname)):
        raise argparse.ArgumentTypeError("Supply the local test form's HTTPS origin on the standard port")
    return "https://" + parsed.hostname


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", required=True, type=wifi_target)
    cli.add_argument("--origin", required=True, type=https_origin)
    cli.add_argument("--other-origin", required=True, type=https_origin)
    cli.add_argument("--browser", choices=["org.mozilla.firefox", "com.android.chrome"], default="org.mozilla.firefox")
    cli.add_argument("--target", choices=("both", "native"), default="both")
    cli.add_argument("--fingerprint-id", type=int, help="Run biometric tests with a pre-enrolled emulator fingerprint")
    args = cli.parse_args()
    if args.origin == args.other_origin:
        cli.error("--other-origin must differ from --origin")
    run(args.adb, args.serial, args.wifi, args.origin, args.other_origin, args.browser, args.target, args.fingerprint_id)
