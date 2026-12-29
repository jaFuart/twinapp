package ru.ukrytie.mobile;

import org.junit.Before;
import org.junit.Test;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Arrays;

import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;

import static org.junit.Assert.*;
import static ru.ukrytie.mobile.OrderHistoryTest.*;

public class OrderArchiveTest {
    private static final String OWNER = OrderArchive.scope("https://server.example", "user");
    private final OrderHistory history = new OrderHistory();
    private SecretKey key;

    @Before public void init() throws Exception {
        key = KeyGenerator.getInstance("AES").generateKey();
        history.link(source("one", "two"));
        history.collect(true, NOW);
        history.add(SHOP, SIGNER, 17, DELIVERY, NOW + 100);
        history.assign(history.events.get(0).id, "two");
        history.markRead(history.events.get(0).id);
        history.add(SHOP, SIGNER, 18, OrderParser.parse("Электронный чек", "Заказ № 421 · 320 ₽"), NOW + 200);
    }

    @Test public void metadataAndSelectionsSurviveRestart() throws Exception {
        byte[] sealed = OrderArchive.seal(history, key, OWNER);
        assertFalse(new String(sealed, StandardCharsets.ISO_8859_1).contains(SHOP));
        assertFalse(Arrays.equals(sealed, OrderArchive.seal(history, key, OWNER)));
        OrderHistory copy = OrderArchive.open(sealed, key, OWNER);
        assertEquals(NOW, copy.started);
        assertEquals(Arrays.asList("one", "two"), copy.sources.get(SHOP).cards);
        assertTrue(copy.canReceive(SHOP, SIGNER, NOW + 300));
        assertEquals(2, copy.events.size());
        assertEquals("320 ₽", copy.events.get(0).fact.amount);
        assertEquals("two", copy.events.get(0).card);
        assertEquals(history.events.get(1).id, copy.events.get(1).id);
        assertEquals(17, copy.events.get(1).notification);
        assertTrue(copy.events.get(1).read);
        assertFalse(copy.events.get(0).read);
    }

    @Test public void separateAccountsAndServers() throws Exception {
        byte[] sealed = OrderArchive.seal(history, key, OWNER);
        String otherOwner = OrderArchive.scope("https://server.example", "other");
        String otherServer = OrderArchive.scope("https://wifi.example", "user");
        assertThrows(GeneralSecurityException.class, () -> OrderArchive.open(sealed, key, otherOwner));
        assertThrows(GeneralSecurityException.class, () -> OrderArchive.open(sealed, key, otherServer));
        assertThrows(IllegalArgumentException.class, () -> OrderArchive.scope("server", ""));
    }

    @Test public void rejectsWrongKeyTruncationAndCorruption() throws Exception {
        byte[] sealed = OrderArchive.seal(history, key, OWNER);
        SecretKey wrong = KeyGenerator.getInstance("AES").generateKey();
        assertThrows(GeneralSecurityException.class, () -> OrderArchive.open(sealed, wrong, OWNER));
        assertThrows(IOException.class, () -> OrderArchive.open(new byte[11], key, OWNER));
        assertThrows(GeneralSecurityException.class, () -> OrderArchive.open(Arrays.copyOf(sealed, sealed.length - 1), key, OWNER));
        sealed[21] ^= 1;
        assertThrows(GeneralSecurityException.class, () -> OrderArchive.open(sealed, key, OWNER));
    }

    @Test public void pausedAccountStaysPaused() throws Exception {
        history.collect(false, NOW + 1000);
        OrderHistory copy = OrderArchive.open(OrderArchive.seal(history, key, OWNER), key, OWNER);
        assertFalse(copy.canReceive(SHOP, SIGNER, NOW + 2000));
        assertEquals(2, copy.events.size());
    }
}
