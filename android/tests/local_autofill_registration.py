"""Verify Android registration, repeat registration and sign-in on an emulator over pinned Wi-Fi.

Install the debug shop fixture and Firefox, and trust the local fixture HTTPS certificate
in the browser before running. The fixture accepts registration only when the generated
address is valid and both password fields match. It retains a digest for later sign-in.
"""
import argparse
import json
import secrets
import time
from http.cookiejar import CookieJar
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_autofill import APP, FIXTURE, SERVICE, click, enter_key, https_origin, labeled, picker, start_vault
from local_mail import ORIGIN, Phone, new_account, wifi_target


def open_form(phone, web, registration, origin, attempt, native_variant, scenario=None, repeat=False):
    pkg = "org.mozilla.firefox" if web else FIXTURE + native_variant
    phone.run("shell", "am", "force-stop", pkg)
    if web:
        page = "/register" if registration else "/login"
        query = ("?repeat=" if repeat else "?registration=") + attempt
        if scenario:
            query = "?scenario=" + scenario
        phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", origin + page + query, "-p", pkg)
        title = "Local signup" if registration else "Local Autofill Shop"
        phone.find(lambda n: n["text"] == title, "trusted local form")
        phone.find(lambda n: n["resource-id"] == "browser.toolbar.site.info.secure", "secure Firefox origin")
    else:
        activity = "RegistrationActivity" if registration else "LoginActivity"
        phone.run("shell", "am", "start", "-W", "-n", pkg + "/ru.ukrytie.training." + activity,
                  "--es", "registration", attempt)
    email = phone.find(lambda n: n["class"] == "android.widget.EditText" and
                       n["resource-id"].split("/")[-1] == "username", "fixture email field")
    phone.tap(email)
    if registration:
        suggestion = phone.find(lambda n: labeled(n, "Создать адрес и пароль"), "system registration suggestion")
        top = [line for line in phone.run("shell", "dumpsys", "activity", "activities").splitlines()
               if "topResumedActivity=" in line]
        assert top and all(pkg in line for line in top), "Suggestion must appear over the receiving form"
        phone.tap(suggestion)
    else:
        picker(phone)
    if web:
        phone.find(lambda n: n["text"] == "Проверка сайта", "explicit browser-origin consent")
        phone.input_fields([origin])
        click(phone, "Разрешить один раз")


def check_registration(phone):
    click(phone, "Check registration")
    for _ in range(6):
        nodes = phone.nodes()
        if any(n.get("text") == "Registration verified" for n in nodes):
            return
        own_save = next((n for n in nodes if n.get("resource-id") == "org.mozilla.firefox:id/save_cancel"), None)
        if own_save is not None:
            phone.tap(own_save.attrib)
        time.sleep(0.25)
    raise AssertionError("Registration form did not accept the saved address and matching passwords")


def exercise(phone, http, origin, web, native_variant, key):
    attempt = secrets.token_hex(8)
    label = "Firefox" if web else "native app"
    def cards():
        with http.open(ORIGIN + "/api/v1/identities?limit=30", timeout=10) as response:
            return {item["id"]: item for item in json.load(response)["items"]}

    before = set(cards())
    open_form(phone, web, True, origin, attempt, native_variant)
    if key is not None:
        enter_key(phone, key)
    phone.find(lambda n: labeled(n, "Сохранить и заполнить"), "new registration preview")
    click(phone, "Другой вариант")
    click(phone, "Отмена")
    assert set(cards()) == before, "Canceling the generator created a card"
    print("PASS", label, "canceling registration left the cabinet unchanged", flush=True)

    open_form(phone, web, True, origin, attempt, native_variant)
    click(phone, "Сохранить и заполнить")
    check_registration(phone)
    after = cards()
    created = set(after) - before
    assert len(created) == 1 and set(after) == before | created, "Expected exactly one new card"
    record = after[created.pop()]
    print("PASS", label, "registered with an address and matching passwords in a single card", flush=True)

    open_form(phone, web, True, origin, attempt, native_variant, repeat=True)
    click(phone, "Заполнить из карточки")
    check_registration(phone)
    assert set(cards()) == set(after), "Repeating registration created a duplicate card"
    print("PASS", label, "repeated registration reused the saved pair and the same card", flush=True)

    open_form(phone, web, False, origin, attempt, native_variant)
    address = record["email_alias"]["address"]
    row = phone.find(lambda n: labeled(n, record["label"] + "\n" + address), "new card in Android login picker")
    phone.tap(row)
    click(phone, "Check form")
    for node in phone.nodes():
        if node.get("resource-id") == "org.mozilla.firefox:id/save_cancel":
            phone.tap(node.attrib)
            break
    phone.find(lambda n: n["text"] == "Login verified", "real login form accepted the registered pair")
    print("PASS", label, "subsequent login accepted both saved fields", flush=True)
    if web:
        open_form(phone, True, True, origin, attempt, native_variant, scenario="short")
        phone.find(lambda n: "не подходит по длине" in n["text"], "existing address exceeds the allowed field length")
        click(phone, "Отмена")
        assert set(cards()) == set(after)
        print("PASS Firefox refused to fill an address longer than the email field", flush=True)


def verify_form_excluded(phone, origin, path):
    browser = "org.mozilla.firefox"
    phone.run("shell", "am", "force-stop", browser)
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
              "-d", origin + path, "-p", browser)
    phone.find(lambda n: n["text"] == "Local signup", "unsupported HTTPS registration fixture")
    for field in ("username", "password"):
        phone.tap(phone.find(lambda n: n["class"] == "android.widget.EditText" and
                             n["resource-id"].split("/")[-1] == field, "reset form field"))
        for _ in range(3):
            time.sleep(0.35)
            assert not any(labeled(n.attrib, "Создать адрес и пароль") for n in phone.nodes()), (
                "Registration must not be offered on this form")
    print("PASS Firefox excluded", path, flush=True)


def run(adb, serial, wifi, origin, target, owner=None, native_variant="shop"):
    phone = Phone(adb, serial)
    assert not phone.run("reverse", "--list").strip(), "A reverse tunnel is active"
    assert "wlan0" in phone.run("shell", "ip", "route", "get", urlsplit(wifi).hostname)
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = owner or new_account(http)
    key, _ = start_vault(http, email, password)
    previous = phone.run("shell", "settings", "get", "secure", "autofill_service").strip()
    try:
        phone.run("shell", "settings", "put", "secure", "autofill_service", SERVICE)
        phone.run("shell", "am", "force-stop", APP)
        phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                  "-d", "ukrytie://connect?url=" + quote(wifi, safe=""), "-p", APP)
        click(phone, "Подключиться по Wi-Fi")
        phone.find(lambda n: n["text"] == "Вход в Укрытие", "paired owner login")
        phone.input_fields([email, password])
        click(phone, "Войти")
        phone.find(lambda n: n["text"] == "Выключить автозаполнение", "enabled system service")
        if target in ("native", "both"):
            exercise(phone, http, origin, False, native_variant, key)
            key = None
        if target in ("firefox", "both"):
            exercise(phone, http, origin, True, native_variant, key)
            verify_form_excluded(phone, origin, "/reset-password")
            verify_form_excluded(phone, origin, "/register?scenario=readonly")
    finally:
        if previous in ("", "null"):
            phone.run("shell", "settings", "delete", "secure", "autofill_service")
        else:
            phone.run("shell", "settings", "put", "secure", "autofill_service", previous)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", required=True, type=wifi_target)
    cli.add_argument("--origin", required=True, type=https_origin)
    cli.add_argument("--target", choices=("both", "native", "firefox"), default="both")
    cli.add_argument("--native-variant", choices=("shop", "unrelated"), default="shop")
    args = cli.parse_args()
    run(args.adb, args.serial, args.wifi, args.origin, args.target, native_variant=args.native_variant)
