package ru.ukrytie.mobile;

import org.junit.Test;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.util.Arrays;
import java.util.Collections;

import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;

import static org.junit.Assert.*;
import static ru.ukrytie.mobile.Renewal.Period.*;
import static ru.ukrytie.mobile.RenewalTest.row;

public class RenewalAgendaTest {
    private static final LocalDate DATE = LocalDate.of(2026, 3, 29);

    private static RenewalAgenda agenda(Renewal... rows) {
        return RenewalAgenda.refresh(Arrays.asList(rows), DATE, null);
    }

    private static ZonedDateTime time(String value) { return ZonedDateTime.parse(value); }

    @Test public void nineLocalHandlesDstAndTimezoneChanges() {
        RenewalAgenda rules = agenda(row("2026-03-30", MONTH, 100, 1, true));
        ZonedDateTime justBefore = time("2026-03-29T08:59+02:00[Europe/Berlin]");
        RenewalAgenda.Batch early = rules.plan(justBefore);
        assertEquals(0, early.count());
        assertEquals(justBefore.plusMinutes(1).toInstant().toEpochMilli(), early.nextMillis);
        ZonedDateTime moscow = justBefore.withZoneSameInstant(java.time.ZoneId.of("Europe/Moscow"));
        assertEquals(1, rules.plan(moscow).count());
        assertEquals(1, rules.plan(justBefore.plusMinutes(1)).count());
    }

    @Test public void expiredOnceAndPausedAreNeverNotified() {
        RenewalAgenda plan = agenda(row("2026-03-28", ONCE, 100, 1, true),
                row("2026-03-29", WEEK, 100, 7, false), row("2026-03-29", ONCE, 100, 0, true));
        ZonedDateTime late = time("2026-03-29T18:00Z");
        RenewalAgenda.Batch batch = plan.plan(late);
        assertEquals(1, batch.count());
        assertEquals(DATE, batch.earliest);
        batch.acknowledge();
        assertEquals(0, plan.plan(late).count());
        assertEquals(Long.MAX_VALUE, plan.plan(late).nextMillis);
    }

    @Test public void oneBatchCatchesUpAndDoesNotRepeatOnRebootOrSync() throws Exception {
        Renewal a = row("2026-03-30", ONCE, 100, 3, true);
        Renewal b = row("2026-03-29", MONTH, 200, 1, true);
        ZonedDateTime day = time("2026-03-29T12:00Z");
        RenewalAgenda initial = agenda(a, b);
        RenewalAgenda.Batch first = initial.plan(day);
        assertEquals(2, first.count());
        assertEquals(DATE, first.earliest);
        first.acknowledge();
        RenewalAgenda restored = RenewalAgenda.decode(initial.encode());
        assertEquals(0, restored.plan(day).count());
        RenewalAgenda updated = RenewalAgenda.refresh(Arrays.asList(a, b), DATE, restored);
        assertFalse(updated.supersedes(restored));
        assertEquals(0, updated.plan(day).count());
        assertEquals(time("2026-04-28T09:00Z").toInstant().toEpochMilli(), updated.plan(day).nextMillis);
        assertTrue(RenewalAgenda.refresh(Collections.singletonList(a), DATE, updated).supersedes(updated));
    }

    @Test public void longLeadDoesNotFloodTheWeekOrRepeatOnClockRollback() {
        RenewalAgenda rules = agenda(row("2026-03-29", WEEK, 100, 30, true));
        ZonedDateTime now = time("2026-03-29T10:00Z");
        RenewalAgenda.Batch batch = rules.plan(now);
        assertEquals(1, batch.count());
        batch.acknowledge();
        assertEquals(0, rules.plan(now).count());
        assertEquals(0, rules.plan(now.plusHours(22)).count());
        assertEquals(time("2026-03-30T09:00Z").toInstant().toEpochMilli(), rules.plan(now).nextMillis);
        RenewalAgenda.Batch next = rules.plan(now.plusDays(1));
        assertEquals(DATE.plusWeeks(1), next.earliest);
        next.acknowledge();
        assertEquals(0, rules.plan(now.minusDays(1)).count());
        assertEquals(0, rules.plan(now.plusDays(5)).count());
    }

    @Test public void stalePlansAreBoundedUntilSignedInSync() {
        Renewal r = row("2026-03-29", WEEK, 100, 6, true);
        RenewalAgenda rules = agenda(r);
        ZonedDateTime stale = time("2026-03-29T11:00Z").plusDays(91);
        assertEquals(0, rules.plan(stale).count());
        assertEquals(Long.MAX_VALUE, rules.plan(stale).nextMillis);
        RenewalAgenda fresh = RenewalAgenda.refresh(Collections.singletonList(r), stale.toLocalDate(), rules);
        assertEquals(1, fresh.plan(stale).count());
    }

    @Test public void offlineCopyOmitsDetailsAndEnforcesScope() throws Exception {
        Renewal row = new Renewal("11111111-2222-4333-8444-555555555555", 1, "Local video", 47997,
                LocalDate.of(2026, 4, 1), MONTH, 3, "66666666-7777-4888-8999-aaaaaaaaaaaa",
                "Personal", "8123", true);
        byte[] raw = agenda(row).encode();
        String encoded = new String(raw, StandardCharsets.ISO_8859_1);
        assertTrue(encoded.contains(row.id));
        assertFalse(encoded.contains(row.name));
        assertFalse(encoded.contains(row.identity));
        assertFalse(encoded.contains(row.cardName));
        assertFalse(encoded.contains(row.last4));
        assertFalse(encoded.contains("47997"));
        SecretKey key = KeyGenerator.getInstance("AES").generateKey();
        String a = LocalArchive.scope("renewal-v1-", "test", "one");
        String b = LocalArchive.scope("renewal-v1-", "test", "two");
        String other = LocalArchive.scope("orders-v1-", "test", "one");
        byte[] sealed = LocalArchive.seal(raw, key, a);
        assertArrayEquals(raw, LocalArchive.open(sealed, key, a));
        assertThrows(GeneralSecurityException.class, () -> LocalArchive.open(sealed, key, b));
        assertThrows(GeneralSecurityException.class, () -> LocalArchive.open(sealed, key, other));
        assertThrows(IOException.class, () -> RenewalAgenda.decode(Arrays.copyOf(raw, raw.length - 1)));
        assertThrows(IOException.class, () -> RenewalAgenda.decode(Arrays.copyOf(raw, raw.length + 1)));
    }
}
