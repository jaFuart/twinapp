package ru.ukrytie.mobile;

import org.junit.Before;
import org.junit.Test;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.Assert.*;
import static ru.ukrytie.mobile.OrderFeed.Filter.*;
import static ru.ukrytie.mobile.OrderHistoryTest.*;

public class OrderFeedTest {
    private final OrderHistory history = new OrderHistory();
    private final List<OrderFeed.Letter> letters = new ArrayList<>();
    private final Map<String, String> labels = new HashMap<>();

    @Before public void init() {
        labels.put("one", "Книги");
        labels.put("two", "Для дома");
        history.link(source("one"));
        history.collect(true, NOW);
    }

    private void mail(String card, String subject, long when) {
        letters.add(new OrderFeed.Letter("m" + letters.size(), card, subject, "Тест <info@shop.example>", true, when));
    }

    private List<OrderFeed.Row> rows(String card) {
        return OrderFeed.build(history, letters, labels, Collections.singletonMap(SHOP, "Магазин"), card);
    }

    @Test public void ordersAndMailUseOneTimeline() {
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        history.add(SHOP, SIGNER, 1, OrderHistoryTest.DELIVERY, NOW + 100);
        mail("one", "Заказ № 421 в пути", NOW + 200);
        mail("one", "Электронный чек · Заказ №421 на 99 ₽", NOW + 400);
        mail("one", "Ваш счёт", NOW + 300);
        List<OrderFeed.Row> rows = rows("");
        assertEquals(4, rows.size());
        assertEquals("99 ₽", rows.get(0).amount());
        assertEquals("Ваш счёт", rows.get(1).title());
        assertNotNull(rows.get(2).mail);
        assertNotNull(rows.get(2).event);
        assertEquals(NOW + 200, rows.get(2).when);
        assertEquals(1, OrderFeed.filter(rows, ORDER, "").size());
        assertEquals(1, OrderFeed.filter(rows, OrderFeed.Filter.DELIVERY, "").size());
        assertEquals(1, OrderFeed.filter(rows, RECEIPT, "").size());
        assertEquals(2, OrderFeed.filter(rows, APP, "").size());
        assertEquals(3, OrderFeed.filter(rows, MAIL, "").size());
        assertEquals(2, OrderFeed.filter(rows, UNREAD, "").size());
        assertEquals(0, OrderFeed.filter(rows, UNASSIGNED, "").size());
        assertEquals(4, OrderFeed.filter(rows, ALL, "").size());
    }

    @Test public void searchNormalizesRussianAndCombinesWithFilters() {
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        mail("two", "Счёт на оплату", NOW + 100);
        List<OrderFeed.Row> rows = rows("");
        assertEquals(1, OrderFeed.filter(rows, ALL, "  счеТ  ДОМА ").size());
        assertEquals(1, OrderFeed.filter(rows, MAIL, "info@shop.example").size());
        assertEquals(1, OrderFeed.filter(rows, ORDER, "  421   магАЗИН").size());
        assertTrue(OrderFeed.filter(rows, APP, "счёт").isEmpty());
        assertTrue(OrderFeed.filter(rows, ALL, "421 другой").isEmpty());
    }

    @Test public void neverCollapseDifferentAccountsStagesOrUnnumberedMessages() {
        history.add(SHOP, SIGNER, 1, OrderHistoryTest.DELIVERY, NOW);
        mail("two", "Заказ № 421 в пути", NOW);
        mail("one", "Заказ № 421 принят", NOW);
        mail("one", "Заказ в пути", NOW);
        mail("one", "Заказ № 421 в пути", NOW - 3 * OrderHistory.DAY);
        assertEquals(5, rows("").size());
        assertEquals(4, rows("one").size());
        assertEquals(1, rows("two").size());
        labels.remove("one");
        assertEquals(1, rows("").size());
        assertTrue(rows("one").isEmpty());
    }

    @Test public void numberedReceiptsWithDifferentAmountsStayDistinct() {
        history.add(SHOP, SIGNER, 1, OrderParser.parse("Чек по заказу №421", "250 ₽"), NOW);
        mail("one", "Чек по заказу №421 на 300 ₽", NOW);
        assertEquals(2, rows("").size());
        mail("one", "Чек по заказу №421 на 250 ₽", NOW);
        assertEquals(2, rows("").size());
        assertEquals(2, OrderFeed.filter(rows("one"), MAIL, "").size());
    }

    @Test public void splitOrderPaymentsPairByAmountAndCurrency() {
        history.add(SHOP, SIGNER, 1, OrderParser.parse("Чек по заказу №421", "1 250,00 ₽"), NOW);
        history.add(SHOP, SIGNER, 2, OrderParser.parse("Чек по заказу №421", "250 ₽"), NOW + 100);
        assertFalse(history.add(SHOP, SIGNER, 3, OrderParser.parse("Чек по заказу №421", "1250 руб."), NOW + 400));
        mail("one", "Чек по заказу №421", NOW);
        assertEquals(3, rows("").size());
        mail("one", "Чек по заказу №421 на 1250 ₸", NOW + 500);
        mail("one", "Чек по заказу №421 на 1250 ₽", NOW + 1000);
        mail("one", "Чек по заказу №421 на 250.00 ₽", NOW + 2000);
        assertEquals(4, rows("").size());
        assertEquals("250 ₽", rows("").get(0).amount());
        assertEquals("1 250,00 ₽", rows("").get(1).amount());
        assertNull(rows("").get(2).event);
        assertNull(rows("").get(3).event);
    }

    @Test public void pendingOrdersNeverAppearInACardBeforeSelection() {
        history.link(source("one", "two"));
        history.add(SHOP, SIGNER, 1, READY, NOW);
        OrderHistory.Event event = history.events.get(0);
        assertEquals(1, OrderFeed.filter(rows(""), UNASSIGNED, "").size());
        assertTrue(rows("one").isEmpty());
        assertTrue(rows("two").isEmpty());
        mail("one", "Заказ №421 принят", NOW - 1500);
        assertEquals("one", history.suggestedCard(event, letters));
        assertEquals("", event.card);
        mail("two", "Заказ №421 отправлен", NOW + 1000);
        assertEquals("", history.suggestedCard(event, letters));
        labels.remove("two");
        assertTrue(OrderFeed.filter(rows(""), UNASSIGNED, "").isEmpty());
    }

    @Test public void mailAndDeviceReadStatesAreIndependent() {
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        letters.add(new OrderFeed.Letter("m", "one", "Заказ №421 принят", "sender", false, NOW));
        history.markRead(history.events.get(0).id);
        assertTrue(rows("").get(0).unread());
        history.events.clear();
        assertNotNull(rows("").get(0).mail);
        assertNull(rows("").get(0).event);
    }

    @Test public void twoCompetingNotificationsNeverCaptureOneEmailArbitrarily() {
        history.link(new OrderHistory.Source("another.shop", SIGNER, Collections.singletonList("one"), NOW));
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        history.add("another.shop", SIGNER, 2, ACCEPTED, NOW);
        mail("one", "Заказ № 421 принят", NOW + 1);
        assertEquals(3, rows("").size());
        assertNull(rows("").get(0).event);
        assertEquals(2, OrderFeed.filter(rows(""), APP, "421").size());
    }

    @Test public void mailWithoutRecognizedStatusStillOpensButIsNotAnOrder() {
        mail("one", "Магазин изменил часы работы", NOW);
        mail("one", "Код выдачи для заказа № 421 — 000000", NOW + 1);
        assertEquals(2, rows("one").size());
        assertEquals(2, OrderFeed.filter(rows("one"), MAIL, "").size());
        assertEquals(0, OrderFeed.filter(rows("one"), ORDER, "").size());
        assertEquals(0, history.events.size());
    }
}
