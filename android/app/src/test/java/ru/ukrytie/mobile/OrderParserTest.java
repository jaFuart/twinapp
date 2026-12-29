package ru.ukrytie.mobile;

import org.junit.Test;

import static org.junit.Assert.*;
import static ru.ukrytie.mobile.OrderParser.Status.*;

public class OrderParserTest {
    private static void status(OrderParser.Status status, String... examples) {
        for (String text : examples) {
            OrderParser.Fact result = OrderParser.parse("", text);
            assertNotNull(text, result);
            assertEquals(text, status, result.status);
        }
    }

    private static void skip(String... examples) {
        for (String text : examples) assertNull(text, OrderParser.parse("", text));
    }

    @Test public void orders() {
        status(ACCEPTED, "Заказ № 421 принят", "Спасибо за заказ!", "Мы приняли ваш заказ",
                "Заказ оформлен", "Заказ #TV-444 подтверждён", "Order #123 confirmed");
        status(PAID, "Ваш заказ оплачен на 590 ₽", "Оплата прошла. Заказ №75");
        status(PACKING, "Собираем ваш заказ", "Заказ № 456 на сборке", "Ваш заказ собирается");
        status(PACKED, "Заказ № 100 собран", "Собрали ваш заказ");
        status(CANCELLED, "Заказ № 888 отменён", "Мы отменили заказ №990");
        status(RETURN, "Возврат по заказу №421 принят", "Возврат оформлен по заказу 23");
    }

    @Test public void deliveries() {
        status(SHIPPED, "Отправили ваш заказ", "Посылка отправлена", "Заказ передан в доставку");
        status(TRANSIT, "Ваш заказ уже в пути", "Посылка едет к вам", "Order #34 in transit");
        status(COURIER, "Курьер едет к вам", "Заказ у курьера", "Ваш заказ передали курьеру",
                "Курьер в пути", "Посылка передана курьеру", "Order #37 out for delivery");
        status(READY, "Заказ № 55 готов к выдаче", "Заказ 123456 ждёт вас в пункте выдачи",
                "Ваш заказ можно забрать", "Заказ доставлен в ПВЗ", "Посылка прибыла в пункт выдачи");
        status(ARRIVED, "Курьер приехал", "Курьер на месте");
        status(DELIVERED, "Заказ доставлен", "Заказ № 42 выдан", "Посылка вручена", "Package #55 delivered");
        status(DELAYED, "Доставка задерживается", "Доставку перенесли");
    }

    @Test public void limitedFieldsAndNumbers() {
        OrderParser.Fact item = OrderParser.parse("Заказ №\u00a0ab-00991-22", "готов к выдаче. ПВЗ на Лесной, 7");
        assertNotNull(item);
        assertEquals(READY, item.status);
        assertEquals("AB-00991-22", item.number);
        assertEquals("Можно забирать · № AB-00991-22", item.title());
        assertEquals("", item.amount);
        assertEquals("132", OrderParser.parse("Собираем", "заказ №132").number);
        assertEquals("00015", OrderParser.parse("Статус заказа", "Заказ номер 00015 принят").number);
        assertEquals("", OrderParser.parse("Заказ оформлен", "Доставим завтра в 17:00").number);
        assertEquals("", OrderParser.parse("Заказ оплачен", "Заказ на сумму 1500 руб.").number);
    }

    @Test public void receiptAndCurrency() {
        status(RECEIPT, "Вам пришёл электронный чек", "Кассовый чек", "Чек по заказу №123", "Чек готов", "Your receipt");
        OrderParser.Fact check = OrderParser.parse("Электронный чек", "Заказ № 410 на сумму 2\u202f490,50 ₽");
        assertEquals("410", check.number);
        assertEquals("2 490,50 ₽", check.amount);
        assertEquals("1200 ₸", OrderParser.parse("Электронный чек", "1200 тенге").amount);
        assertEquals("", OrderParser.parse("Чек № 456", "Сумма 200 ₽").number);
        assertEquals("", OrderParser.parse("Электронный чек", "20 ₽ и 50 ₽").amount);
        assertEquals("499,99 ₽", OrderParser.parse("Заказ оплачен", "На сумму 499.99 руб.").amount);
    }

    @Test public void neitherAdsNorFutures() {
        skip("Получите скидку на заказ", "Бесплатная доставка", "Ваш новый заказ", "Заказ доставим завтра",
                "Заказ ещё не готов к выдаче", "Заказ не доставлен", "Заказ будет доставлен завтра",
                "Курьер не приехал", "Отправление зарегистрировано", "Уведомление скрыто",
                "Заказ может быть отменён", "Заказ с подарком, скидка 20%", "Ваш заказ готов к отправке",
                "Срок заказа до пятницы", "Собран новый плейлист", "Ожидает оплаты · заказ", "Сегодня последняя распродажа",
                "Электронный чек не сформирован", "Счёт за заказ не оплачен", "Заказ доставлен? Оцените заказ");
    }

    @Test public void pickupDestinationAloneIsNotDelivery() {
        status(TRANSIT, "Заказ уже в пути в ПВЗ");
        status(SHIPPED, "Заказ отправлен в ПВЗ", "Заказ № 421 передан службе доставки");
        status(READY, "Товары готовы к выдаче", "Забирайте заказ", "Заказ № 712 ждёт в ПВЗ",
                "Ваш заказ доставлен в пункт выдачи", "Ваше отправление ожидает выдачи");
        status(DELIVERED, "Мы доставили ваш заказ", "Заказ выдан в пункте выдачи");
        skip("Отправление", "Заказ будет отменён", "Посылка будет доставлена в ПВЗ",
                "Заказ можно будет забрать в пункте выдачи завтра", "Ваш заказ не отменён", "На пути в ПВЗ");
    }

    @Test public void priceOrDateIsNotAnOrderNumber() {
        OrderParser.Fact price = OrderParser.parse("Заказ 2 490 ₽", "Оплата прошла");
        assertEquals("", price.number);
        assertEquals("2 490 ₽", price.amount);
        assertEquals("", OrderParser.parse("Заказ 12.06.2026", "принят").number);
        assertEquals("250 ₽", OrderParser.parse("Электронный чек · Заказ № 421", "250 ₽").amount);
        assertEquals("2 490 ₽", OrderParser.parse("Чек по заказу № 5 на 2 490 ₽", "Итого 2490.00 RUB").amount);
        assertTrue(OrderParser.samePrice("5,50 ₽", "5,5 ₽"));
        assertFalse(OrderParser.samePrice("25 ₸", "25 ₽"));
        assertFalse(OrderParser.samePrice("25 ₽", "250 ₽"));
    }

    @Test public void privatePickupInstructionsAreNotSaved() {
        skip("Заказ готов к выдаче. Назовите номер сотруднику", "Заказ получен. Покажите этот номер",
                "Заказ принят, штрихкод для выдачи", "Заказ готов, QR-код доступен", "Заказ в пути, секретное слово для доставки");
    }

    @Test public void sensitiveContentIsDiscarded() {
        skip("Заказ готов к выдаче. Код 492112", "Ко\u200bд выдачи 7612 · заказ готов к получению",
                "Заказ доставлен. Никому не сообщайте 9231", "Заказ принят · PIN: 1291", "Кассовый чек · CVV2 123",
                "Заказ подтверждён. Пароль для входа 456789", "Заказ оплачен по карте 9999",
                "Delivery ready for pickup, OTP 001122", "One-time code 234567. Order shipped",
                "Чек на 50 руб. Карта *8273", "Заказ оплачен. Баланс 6321 ₽",
                "Заказ отправлен. Подтвердите вход", "Чек на сумму 10 ₽ · 1234 5678 9012 3456",
                "Заказ 321 принят, заказ 322 отменён", "Заказ № 1234567890123456 отправлен",
                "Чек готов, код: 1123", "Заказ готов к выдаче, код из СМС");
        assertNull(OrderParser.parse(null, "заказ принят"));
        assertNull(OrderParser.parse("Заказ принят", new String(new char[4097])));
    }

    @Test public void disallowSensitiveApps() {
        for (String app : new String[]{"com.example.bank", "org.telegram.messenger", "com.google.android.apps.authenticator2",
                "com.bitwarden.mobile", "ru.sberbankmobile", "ru.vtb24.mobilebanking.android", "com.android.chrome",
                "org.mozilla.firefox", "com.whatsapp", "ru.gosuslugi", "com.tinkoff.mobile"}) {
            assertFalse(app, OrderParser.allowedSource(app, "Магазин"));
        }
        assertFalse(OrderParser.allowedSource("ru.some.app", "Менеджер паролей"));
        assertFalse(OrderParser.allowedSource("ru.unknown", "Мой банк"));
        assertTrue(OrderParser.allowedSource("ru.ozon.app.android", "Ozon"));
        assertTrue(OrderParser.allowedSource("ru.ukrytie.training.shop", "Autofill Shop"));
        assertTrue(OrderParser.allowedSource("com.wildberries.ru", "Wildberries"));
    }
}
