"""Exercise the actual Chromium printout, scanner and two separate local browser sessions."""
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pypdfium2
import zxingcpp
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from chromium_registration import CABINET, verified_account
from iris_ui import button
from loopback import local_only


def decode(bitmap):
    entry = zxingcpp.read_barcode(bitmap.convert("RGB"), formats=zxingcpp.BarcodeFormat.QRCode)
    assert entry, "QR was not readable"
    return entry.text


def print_check(page, email):
    page.evaluate("document.fonts.ready")
    page.evaluate("window.print = () => window.printRequested=true")
    button(page, "Распечатать карточку").click()
    assert page.evaluate("window.printRequested")
    data = page.pdf(format="A4", print_background=False)
    with pypdfium2.PdfDocument(data) as document:
        assert len(document) == 1
        sheet = document[0]
        artwork = (obj.get_bounds() for obj in sheet.get_objects() if obj.type == pypdfium2.raw.FPDF_PAGEOBJ_PATH)
        assert any(abs((r-l)*25.4/72 - 110) < .5 and abs((t-b)*25.4/72 - 60) < .5
                   for l,b,r,t in artwork), "Expected a 110 × 60 mm vector card"
        text = sheet.get_textpage().get_text_range()
        assert "водителем" in text and email not in text and "Настройки" not in text
        for magnification in (1.4, 3):
            photo = sheet.render(scale=magnification).to_pil()
            qr = decode(photo.convert("L"))
            assert qr.startswith(CABINET + "/park#") and len(urlsplit(qr).fragment) == 32
        if directory := os.getenv("TWIN_TEST_SHOTS"):
            Path(directory, "parking-test.pdf").write_bytes(data)
            photo.crop((0, 0, photo.width, int(photo.height * .36))).resize((860, 440)).save(
                Path(directory, "pass-printed.png"))
    sticker = page.locator(".park-ticket svg.park-pass").screenshot()
    assert decode(Image.open(io.BytesIO(sticker))) == qr
    return qr


def fits(page, width, name):
    page.set_viewport_size({"width":width, "height":820})
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.evaluate("""() => [...document.querySelectorAll('.park-dialog,.park-choices button,.park-owner,.park-ticket,.park-feed,.park-signal,.park-primary,.park-secondary')].every(e=>e.scrollWidth<=e.clientWidth+1)""")
    if directory := os.getenv("TWIN_TEST_SHOTS"):
        page.screenshot(path=str(Path(directory, name + ".png")))


def run():
    with sync_playwright() as pw, httpx.Client(timeout=12, trust_env=False) as client:
        email, password = verified_account(client)
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        owner, visitor = [browser.new_context(locale="ru-RU", reduced_motion="reduce", service_workers="block").new_page()
                          for _ in range(2)]
        errors, requests = [], []
        for page in [owner, visitor]:
            page.set_default_timeout(10000)
            local_only(page.context)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
        visitor.on("request", lambda r: requests.append(r.url))
        login = owner.context.request.post(CABINET + "/api/v1/auth/login", headers={"Origin": CABINET},
                                           data={"email":email, "password":password})
        assert login.ok
        owner.goto(CABINET + "/#app/cards")
        owner.get_by_role("link", name="Парковка", exact=True).click()
        expect(button(owner,"Создать QR-код")).to_be_visible()
        fits(owner, 1280, "parking-first")
        button(owner, "Создать QR-код").click()
        toggle = owner.get_by_role("switch", name="Принимать сигналы по QR-коду")
        expect(toggle).to_be_checked()
        fits(owner, 1280, "parking-owner")
        link = print_check(owner, email)
        owner.evaluate("""Object.defineProperty(navigator,'clipboard',{value:{
            writeText: async text => {window.copiedForTest=text;}
        }})""")
        button(owner, "Ссылка").click()
        expect(button(owner,"Скопировано")).to_be_visible()
        assert owner.evaluate("window.copiedForTest") == link
        fits(owner, 320, "parking-owner-phone")
        assert link == decode(Image.open(io.BytesIO(owner.locator(".park-ticket svg.park-pass").screenshot())))
        fits(owner, 1280, "parking-owner")
        print("PASS printable A4, QR decoded on screen and from monochrome PDF at two resolutions",flush=True)
        visitor.goto(link)
        expect(button(visitor, "Сообщить водителю")).to_be_visible()
        fits(visitor, 320, "parking-guest-320")
        fits(visitor, 1280, "parking-guest")
        visitor.emulate_media(color_scheme="dark")
        fits(visitor, 390, "parking-guest-dark")
        visitor.route("**/parking/guest/send", lambda route: route.fulfill(
            status=429, json={"error": {"message": "Слишком много сигналов. Попробуйте позже."}}), times=1)
        button(visitor, "Сообщить водителю").click()
        expect(visitor.get_by_role("alert")).to_have_text("Слишком много сигналов. Попробуйте позже.")
        assert visitor.evaluate("Object.keys(sessionStorage).every(k => !k.startsWith('twin.parking.'))")
        committed = []

        def drop_confirmation(route):
            # The server accepts the signal, but the sending tab never sees the response.
            response = route.fetch()
            committed.append(response.ok)
            route.abort("connectionreset")

        visitor.route("**/parking/guest/send", drop_confirmation, times=1)
        for reason,reply in [("Вы перекрыли выезд","Выйду через 3 минуты"),
                             ("У вас горят фары","Они погаснут сами"),
                             ("Открыто окно","Спасибо, проверю")]:
            button(visitor, reason).click()
            button(visitor, "Сообщить водителю").click()
            expect(visitor.locator("h1")).to_have_text("Сигнал отправлен")
            visitor.reload()
            expect(visitor.locator("h1")).to_have_text("Сигнал отправлен")
            expect(button(owner,reply)).to_be_visible(timeout=12000)
            expect(owner.locator(".park-signal")).to_have_count(1)
            fits(owner, 1280, "parking-incoming")
            button(owner, reply).click()
            expect(visitor.locator("h1")).to_have_text("Водитель ответил",timeout=10000)
            expect(visitor.get_by_text(reply, exact=False)).to_be_visible()
            if reason == "Вы перекрыли выезд":
                # The driver can scan their own QR on a phone already signed into Twin.
                # Even here the guest API cannot use their cookie or read a prior conversation.
                scan = owner.context.new_page()
                scan.add_init_script("""Object.defineProperty(window, 'sessionStorage', {
                    get() { throw new DOMException('Storage blocked','SecurityError') }
                })""")
                with scan.expect_request("**/parking/guest/check") as check:
                    scan.goto(link)
                expect(scan.locator("h1")).to_have_text("Что случилось?")
                assert "cookie" not in check.value.all_headers()
                expect(scan.get_by_text(reply, exact=False)).to_have_count(0)
                assert email not in scan.locator("body").inner_text()
                scan.close()
                print("PASS copied link, rate limit, storage disabled and signed-in guest isolation",flush=True)
            fits(visitor, 390, "parking-answered")
            button(visitor,"Спасибо, всё решено").click()
            expect(visitor.locator("h1")).to_have_text("Диалог завершён")
            expect(owner.get_by_text("Сигналов пока нет")).to_be_visible(timeout=12000)
            button(visitor,"Новый сигнал").click()
        assert committed == [True]
        print("PASS recovery from dropped confirmation, refresh, delivery, close and all reason presets",flush=True)
        toggle.click()
        expect(toggle).not_to_be_checked()
        button(visitor, "Сообщить водителю").click()
        expect(visitor.locator("h1")).to_have_text("Связь приостановлена")
        toggle.click()
        expect(toggle).to_be_checked()
        button(visitor,"Проверить ещё раз").click()
        expect(button(visitor, "Сообщить водителю")).to_be_visible()
        button(owner, "Заменить QR").click()
        button(owner, "Отмена").click()
        button(owner, "Заменить QR").click()
        with owner.expect_response("**/parking/card/rotate") as rotated:
            button(owner, "Заменить").click()
        assert rotated.value.ok
        visitor.reload()
        expect(visitor.locator("h1")).to_have_text("Связь приостановлена")
        assert all(urlsplit(url).path.startswith("/api/v1/parking/guest/") for url in requests if "/api/" in url)
        assert not visitor.context.cookies() and not errors, errors
        print("PASS pause, resume, confirmation, revocation and guest isolation",flush=True)
        browser.close()


if __name__ == "__main__":
    run()
