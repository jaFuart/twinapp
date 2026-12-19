"""Verify Android's system Save dialog on a disposable emulator with synthetic credentials only.

Use the same installed fixtures, local HTTPS site and pinned Wi-Fi server as local_autofill.py.
The host application's submit action and navigation trigger Android's save lifecycle.
"""
import argparse
import hashlib
import json
import secrets
import time
from http.cookiejar import CookieJar
from urllib.parse import quote
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_autofill import (APP, FIXTURE, SERVICE, choose, click, enter_key, https_origin, picker,
                            start_native, start_vault, web_form)
from local_mail import ORIGIN, Phone, new_account, post_json, wifi_target
from vault_fixture import passwords, encode, decode


def fixture_digest(login, password):
    return hashlib.sha256((login + "\n" + password).encode()).hexdigest()


def enter_credentials(phone, login, password):
    def field(name):
        return phone.find(lambda n: n["class"] == "android.widget.EditText" and
                          n["resource-id"].split("/")[-1] == name, name + " field")
    phone.tap(field("username"))
    for name, value in (("username", login), ("password", password)):
        if name == "password":
            phone.run("shell", "input", "keyevent", "KEYCODE_TAB")
        # A newly displayed system suggestion can consume an emulated keyboard event.
        for attempt in range(4):
            time.sleep(0.8)
            if attempt:
                phone.run("shell", "input", "keycombination", "KEYCODE_CTRL_LEFT", "KEYCODE_A")
                phone.run("shell", "input", "keyevent", "KEYCODE_DEL")
            for char in value:
                phone.run("shell", "input", "text", char)
                time.sleep(0.12)
            if any(n.get("resource-id") == "android:id/autofill_dataset_picker" for n in phone.nodes()):
                phone.run("shell", "input", "keyevent", "KEYCODE_ESCAPE")
            content = field(name)["text"]
            if (content == value if name == "username" else len(content) == len(value)):
                break
        else:
            raise AssertionError("The Android keyboard did not enter the complete fixture " + name)
    click(phone, "Check form")


def save_dialog(phone, cancel=False):
    for _ in range(10):
        nodes = phone.nodes()
        for node in nodes:
            if node.get("resource-id") == "org.mozilla.firefox:id/save_cancel":
                phone.tap(node.attrib)
                break
        else:
            wanted = "autofill_save_no" if cancel else "autofill_save_yes"
            action = next((n for n in nodes if n.get("resource-id", "").endswith("/" + wanted)), None)
            if action is not None:
                phone.tap(action.attrib)
                return
        time.sleep(0.3)
    raise AssertionError("Android did not offer to save this submitted form")


def native_submit(phone, login, password):
    pkg = FIXTURE + "shop"
    phone.run("shell", "am", "force-stop", pkg)
    phone.run("shell", "am", "start", "-W", "-n", pkg + "/ru.ukrytie.training.LoginActivity",
              "--ez", "commit_login", "true", "--es", "expected_sha256", fixture_digest(login, password))
    enter_credentials(phone, login, password)


def web_submit(phone, origin, login, password):
    phone.run("shell", "am", "force-stop", "org.mozilla.firefox")
    url = origin + "/login?commit=1#" + fixture_digest(login, password)
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", url, "-p", "org.mozilla.firefox")
    phone.find(lambda n: n["text"] == "Local Autofill Shop", "trusted HTTPS form")
    enter_credentials(phone, login, password)


def exercise(phone, http, origin, target, key):
    tag = secrets.token_hex(3)
    login = "q" + tag
    locked = True
    def items():
        with http.open(ORIGIN + "/api/v1/identities?limit=30", timeout=10) as response:
            return json.load(response)["items"]

    for web in (False, True):
        if (target == "native" and web) or (target == "firefox" and not web):
            continue
        name = "Firefox" if web else "native app"
        def submit(password):
            if web: web_submit(phone, origin, login, password)
            else: native_submit(phone, login, password)
        def commit(action):
            nonlocal locked
            save_dialog(phone)
            if web:
                phone.find(lambda n: n["text"] == "Сохранение для сайта", "website origin confirmation")
                phone.input_fields([origin])
                click(phone, "Продолжить")
            if locked:
                enter_key(phone, key)
                locked = False
            click(phone, action)
            for _ in range(25):
                top = [line for line in phone.run("shell", "dumpsys", "activity", "activities").splitlines()
                       if "topResumedActivity=" in line]
                if top and all("SaveLoginActivity" not in line for line in top): break
                time.sleep(0.2)
            else: raise AssertionError("Save confirmation remained open")

        def verify_fill(password, card):
            signature = fixture_digest(login, password)
            if web:
                phone.run("shell", "am", "force-stop", "org.mozilla.firefox")
                web_form(phone, "org.mozilla.firefox", origin, signature)
            else:
                start_native(phone, "shop", signature)
                picker(phone)
            choose(phone, card)

        before = {item["id"] for item in items()}
        secret = "a" + secrets.token_hex(3)
        submit(secret)
        save_dialog(phone, cancel=True)
        print("PASS", name, "system save prompt after successful login", flush=True)
        assert {item["id"] for item in items()} == before, "Cancellation created a card"
        submit(secret)
        commit("Создать карточку")
        after = items()
        new_cards = [item for item in after if item["id"] not in before]
        assert len(new_cards) == 1, "Create must persist a single new card for this recipient"
        print("PASS", name, "confirmed creation visible in cabinet", flush=True)
        card = {"label": new_cards[0]["label"], "login": login}
        verify_fill(secret, card)
        print("PASS", name, "newly saved pair accepted on repeat login", flush=True)
        newer = "b" + secrets.token_hex(3)
        if not web:
            submit(newer)
            commit("Отмена")
            verify_fill(secret, card)
            print("PASS native app cancellation retained the password on repeat login", flush=True)
        submit(newer)
        commit("Обновить пароль")
        assert {item["id"] for item in items()} == before | {new_cards[0]["id"]}, "Update created a duplicate"
        ident = new_cards[0]["id"]
        with http.open(ORIGIN + "/api/v1/identities/" + ident + "/vault", timeout=10) as response:
            vault = json.load(response)
        assert "password" not in vault and "passwords" not in vault
        assert not vault["username"] and vault["login_box"]["id"] == ident and login not in json.dumps(vault)
        assert passwords(key, ident, vault) == [newer, secret], "Cabinet could not open both Android passwords"
        verify_fill(newer, card)
        print("PASS", name, "save cancellation, create, encrypted history, update and verified re-fill", flush=True)


def run(adb, serial, wifi, origin, target):
    from urllib.parse import urlsplit
    phone = Phone(adb, serial)
    assert not phone.run("reverse", "--list").strip()
    assert "wlan0" in phone.run("shell", "ip", "route", "get", urlsplit(wifi).hostname)
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(http)
    key, csrf = start_vault(http, email, password)
    key_id = encode(hashlib.sha256(decode(key)).digest())
    assert post_json(http, "vault/private/upgrade", {"key_id": key_id, "items": []}, csrf)["ready"]
    previous = phone.run("shell", "settings", "get", "secure", "autofill_service").strip()
    try:
        phone.run("shell", "settings", "put", "secure", "autofill_service", SERVICE)
        phone.run("shell", "am", "force-stop", APP)
        phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                  "-d", "ukrytie://connect?url=" + quote(wifi, safe=""), "-p", APP)
        click(phone, "Подключиться по Wi-Fi")
        phone.find(lambda n: n["text"] == "Вход в Твин", "paired owner login")
        phone.input_fields([email, password])
        click(phone, "Войти")
        phone.find(lambda n: n["text"] == "Выключить автозаполнение", "enabled system service")
        exercise(phone, http, origin, target, key)
    finally:
        if previous in ("", "null"):
            phone.run("shell", "settings", "delete", "secure", "autofill_service")
        else: phone.run("shell", "settings", "put", "secure", "autofill_service", previous)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", required=True, type=wifi_target)
    cli.add_argument("--origin", required=True, type=https_origin)
    cli.add_argument("--target", choices=("both", "native", "firefox"), default="both")
    args = cli.parse_args()
    run(args.adb, args.serial, args.wifi, args.origin, args.target)
