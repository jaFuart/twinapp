"""Two sessions against a loopback test stack and a disposable Android emulator."""
import argparse
from http.cookiejar import CookieJar
import json
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from local_mail import APP, ORIGIN, Phone, new_account, post_json, wifi_target


def run(adb, serial, wifi):
    phone = Phone(adb, serial)
    assert not phone.run("reverse", "--list").strip()
    assert "wlan0" in phone.run("shell", "ip", "route", "get", urlsplit(wifi).hostname)
    web = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    email, password = new_account(web)
    csrf = post_json(web, "auth/login", {"email": email, "password": password})["csrf_token"]
    card = post_json(web, "identities", {"label": "SyncMock", "site_host": "sync.example.test"}, csrf)
    path = "identities/" + card["id"]

    def current():
        with web.open(ORIGIN + "/api/v1/" + path, timeout=8) as response:
            return json.load(response)

    phone.run("shell", "am", "force-stop", APP)
    phone.run("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
              "-d", "twinapp://connect?url=" + quote(wifi, safe=""), "-p", APP)
    phone.click("Подключиться по Wi-Fi")
    phone.find(lambda n: n["text"] == "Вход в Твин", "session login")
    phone.input_fields([email, password])
    phone.click("Войти")
    phone.click("SyncMock")
    phone.click("Категория и папка")
    phone.click("В избранное")
    phone.click("★ Категория и папка")
    phone.click("Изменить категорию")
    phone.click("Поездки")
    phone.find(lambda n: n["text"] == "★ Поездки", "new category")
    meta = current()["organizer"]
    assert meta == {"star": True, "category": "Поездки", "folder": "active", "version": 2}
    print("PASS Android to cabinet: category and favourite", flush=True)
    post_json(web, path + "/organizer", {"version": 2, "category": "Работа", "folder": "ignored"}, csrf)
    phone.click("Обновить письма")
    phone.click("★ Работа")
    phone.click("Вернуть из скрытых")
    phone.click("★ Работа")
    phone.click("В корзину")
    phone.tap(phone.find(lambda n: n["text"].casefold() == "в корзину" and n["resource-id"] == "android:id/button1", "Confirm trash"))
    phone.click("Восстановить из корзины")
    assert current()["email_alias"]["state"] == "disabled"
    phone.tap(phone.find(lambda n: n["text"].casefold() == "восстановить" and n["resource-id"] == "android:id/button1", "Confirm restore"))
    phone.find(lambda n: n["text"] == "★ Работа", "restored category")
    restored = current()
    assert restored["organizer"]["folder"] == "active" and restored["email_alias"]["state"] == "disabled"
    phone.click("Назад")
    phone.click("Папка · Карточки")
    phone.click("Избранное")
    phone.click("SyncMock")
    phone.click("Назад")
    phone.click("Выйти")
    print("PASS cabinet to Android: hidden folder, trash, restore without reactivation and filtered list")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb", default="adb")
    cli.add_argument("--serial", required=True)
    cli.add_argument("--wifi", type=wifi_target, required=True)
    run(**vars(cli.parse_args()))
