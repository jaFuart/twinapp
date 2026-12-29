package ru.ukrytie.mobile;

import org.junit.Before;
import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

public class OrderHistoryTest {
    static final String SIGNER = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    static final String SHOP = "ru.test.shop";
    static final long NOW = 1750000000000L;
    static final OrderParser.Fact ACCEPTED = OrderParser.parse("Заказ № 421 оформлен", "");
    static final OrderParser.Fact DELIVERY = OrderParser.parse("Заказ № 421 в пути", "");
    static final OrderParser.Fact READY = OrderParser.parse("Заказ № 421 готов к выдаче", "");
    OrderHistory history;

    static OrderHistory.Source source(String... ids) {
        return new OrderHistory.Source(SHOP, SIGNER, Arrays.asList(ids), NOW);
    }

    @Before public void setup() {
        history = new OrderHistory();
        history.link(source("one"));
        history.collect(true, NOW);
    }

    @Test public void independentExplicitConsent() {
        OrderHistory blank = new OrderHistory();
        blank.collect(true, NOW);
        assertFalse(blank.enabled);
        blank.link(source("one"));
        assertFalse(blank.add(SHOP, SIGNER, 1, READY, NOW));
        blank.collect(true, NOW);
        assertFalse(blank.add("ru.test.unrelated", SIGNER, 1, READY, NOW));
        assertFalse(blank.add(SHOP, null, 1, READY, NOW));
        assertFalse(blank.add(SHOP, "wrong", 1, READY, NOW));
        assertFalse(blank.add(SHOP, SIGNER, 1, READY, NOW - 1));
        assertFalse(blank.add(SHOP, SIGNER, 1, null, NOW));
        assertTrue(blank.events.isEmpty());
        assertTrue(blank.add(SHOP, SIGNER, 1, READY, NOW));
        blank.collect(false, NOW + 100);
        assertFalse(blank.add(SHOP, SIGNER, 1, DELIVERY, NOW + 101));
        blank.collect(true, NOW + 200);
        assertFalse(blank.add(SHOP, SIGNER, 1, DELIVERY, NOW + 110));
        assertTrue(blank.add(SHOP, SIGNER, 1, DELIVERY, NOW + 210));
    }

    @Test public void duplicatesDoNotSwallowNewStages() {
        assertTrue(history.add(SHOP, SIGNER, 3, ACCEPTED, NOW));
        assertFalse(history.add(SHOP, SIGNER, 3, ACCEPTED, NOW + 1000));
        assertFalse(history.add(SHOP, SIGNER, 991, ACCEPTED, NOW + 2000));
        assertTrue(history.add(SHOP, SIGNER, 3, READY, NOW + 3000));
        assertTrue(history.add(SHOP, SIGNER, 3, OrderParser.parse("Заказ № 422 готов к выдаче", ""), NOW + 4000));
        assertEquals(3, history.events.size());
        for (OrderHistory.Event e : history.events) assertEquals("one", e.card);
        OrderParser.Fact unnumbered = OrderParser.parse("Заказ готов к выдаче", "");
        assertTrue(history.add(SHOP, SIGNER, 5, unnumbered, NOW));
        assertFalse(history.add(SHOP, SIGNER, 5, unnumbered, NOW + 200));
        assertTrue(history.add(SHOP, SIGNER, 6, unnumbered, NOW + 200));
        assertTrue(history.add(SHOP, SIGNER, 5, unnumbered, NOW + 601000));
    }

    @Test public void accountChoiceCarriesForwardOnlyForThatOrder() {
        history.link(source("one", "two"));
        history.add(SHOP, SIGNER, 3, ACCEPTED, NOW);
        history.add(SHOP, SIGNER, 3, DELIVERY, NOW + 1);
        assertEquals("", history.events.get(0).card);
        String id = history.events.get(1).id;
        assertFalse(history.assign(id, "unrelated"));
        assertTrue(history.assign(id, "two"));
        history.add(SHOP, SIGNER, 3, READY, NOW + 2);
        for (OrderHistory.Event e : history.events) assertEquals("two", e.card);
        assertTrue(history.assign(id, "one"));
        for (OrderHistory.Event e : history.events) assertEquals("one", e.card);
        history.add(SHOP, SIGNER, 3, OrderParser.parse("Заказ № 422 отправлен", ""), NOW + 3);
        assertEquals("", history.events.get(0).card);
        assertFalse(history.assign("other", "two"));
    }

    @Test public void unnumberedEventsMustBeAssignedIndividually() {
        history.link(source("one", "two"));
        history.add(SHOP, SIGNER, 1, OrderParser.parse("Заказ в пути", ""), NOW);
        history.add(SHOP, SIGNER, 2, OrderParser.parse("Заказ в пути", ""), NOW + 1);
        assertTrue(history.assign(history.events.get(0).id, "one"));
        assertEquals("", history.events.get(1).card);
    }

    @Test public void changesCannotMoveOldOrdersToAnotherCard() {
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        history.link(source("two"));
        assertTrue(history.events.isEmpty());
        history.add(SHOP, SIGNER, 1, DELIVERY, NOW);
        history.link(new OrderHistory.Source(SHOP, SIGNER.toUpperCase(java.util.Locale.ROOT), Collections.singletonList("two"), NOW));
        assertTrue(history.events.isEmpty());
        assertFalse(history.add(SHOP, SIGNER, 5, READY, NOW + 3));
        history.unlink(SHOP);
        assertFalse(history.enabled);
        assertTrue(history.sources.isEmpty());
    }

    @Test public void independentSnapshotsAndReadStatus() {
        history.add(SHOP, SIGNER, 1, ACCEPTED, NOW);
        OrderHistory copy = new OrderHistory(history);
        String id = history.events.get(0).id;
        assertFalse(history.markRead("unknown"));
        assertTrue(history.markRead(id));
        assertFalse(history.markRead(id));
        assertFalse(copy.events.get(0).read);
        history.unlink(SHOP);
        assertEquals(1, copy.events.size());
        assertEquals(1, copy.sources.size());
        assertTrue(history.events.isEmpty());
    }

    @Test public void expiresAndEnforcesCapacity() {
        for (int i = 0; i < OrderHistory.CAPACITY + 4; i++) {
            assertTrue(history.add(SHOP, SIGNER, 1, OrderParser.parse("Заказ №" + i + " в пути", ""), NOW + i));
        }
        assertEquals(OrderHistory.CAPACITY, history.events.size());
        assertEquals("4", history.events.get(OrderHistory.CAPACITY - 1).fact.number);
        assertTrue(history.trim(NOW + OrderHistory.LIFETIME + 305));
        assertTrue(history.events.isEmpty());
    }

    @Test public void oneShopCannotAffectAnotherShopsOrderWithTheSameNumber() {
        String second = "ru.test.delivery";
        history.link(source("one", "two"));
        history.link(new OrderHistory.Source(second, SIGNER, Arrays.asList("one", "two"), NOW));
        history.add(SHOP, SIGNER, 17, DELIVERY, NOW + 100);
        history.add(second, SIGNER, 17, DELIVERY, NOW + 200);
        assertEquals(2, history.events.size());
        assertTrue(history.assign(history.events.get(0).id, "two"));
        assertEquals("", history.events.get(1).card);
        history.unlink(SHOP);
        assertTrue(history.enabled);
        assertEquals(1, history.events.size());
        assertEquals("two", history.events.get(0).card);
        assertFalse(history.add(SHOP, SIGNER, 18, READY, NOW + 300));
        assertTrue(history.add(second, SIGNER, 18, READY, NOW + 400));
        assertEquals("two", history.events.get(0).card);
    }

    @Test public void removingAnAccountDiscardsPendingEntriesWithoutRelabellingThem() {
        history.link(source("one", "two"));
        history.add(SHOP, SIGNER, 1, READY, NOW + 1);
        history.add(SHOP, SIGNER, 2, OrderParser.parse("Заказ № 444 принят", ""), NOW + 2);
        history.assign(history.events.get(0).id, "two");
        history.add(SHOP, SIGNER, 3, OrderParser.parse("Заказ № 555 принят", ""), NOW + 3);
        history.assign(history.events.get(0).id, "one");
        history.link(new OrderHistory.Source(SHOP, SIGNER, Collections.singletonList("one"), NOW + 5));
        assertEquals(1, history.events.size());
        assertEquals("555", history.events.get(0).fact.number);
        assertFalse(history.add(SHOP, SIGNER, 4, ACCEPTED, NOW + 4));
        assertFalse(history.assign(history.events.get(0).id, "two"));
    }
}
