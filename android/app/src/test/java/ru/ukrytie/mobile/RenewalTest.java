package ru.ukrytie.mobile;

import org.junit.Test;

import java.time.LocalDate;
import java.time.YearMonth;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.UUID;

import static org.junit.Assert.*;
import static ru.ukrytie.mobile.Renewal.Period.*;

public class RenewalTest {
    static Renewal row(String first, Renewal.Period interval, int amount, int lead, boolean active) {
        return new Renewal(UUID.randomUUID().toString(), 1, "Local video", amount, LocalDate.parse(first),
                interval, lead, UUID.randomUUID().toString(), "Personal", "8123", active);
    }

    @Test public void amountsAreIntegerKopecksWithEitherSeparator() {
        assertEquals(1, Renewal.kopecks("0,01"));
        assertEquals(10, Renewal.kopecks(" 0.1 "));
        assertEquals(19900, Renewal.kopecks("199"));
        assertEquals(999999999, Renewal.kopecks("9999999.99"));
        assertEquals("12\u00a0345\u00a0678,05\u00a0₽", Renewal.money(1234567805L));
        assertEquals("0\u00a0₽", Renewal.money(0));
        for (String invalid : Arrays.asList("-1", "+0.1", "3,456", "1.2.3", "10000000", "", "2e5", "1,", "0x11"))
            assertTrue(invalid, Renewal.kopecks(invalid) < 0);
        for (int n : new int[]{1, 10, 9823, 900900, 999999999})
            assertEquals(n, Renewal.kopecks(Renewal.decimal(n)));
    }

    @Test public void namesAndCardFieldsRejectNumbersAndControlCharacters() {
        assertTrue(Renewal.validName("Кино • 4K"));
        assertFalse(Renewal.validName("1111 2222-3333 4444"));
        assertFalse(Renewal.validName("foo\nbar"));
        assertFalse(Renewal.validName(" "));
        assertFalse(Renewal.validName(String.join("", Collections.nCopies(81, "🎬"))));
        assertTrue(Renewal.validCardName("Для себя 02"));
        assertFalse(Renewal.validCardName("Код 321"));
        assertFalse(Renewal.validCardName("4111 1111 1111 1111"));
        assertThrows(IllegalArgumentException.class, () -> new Renewal("",0,"New",100,
                LocalDate.now(),MONTH,1,"","","12345",true));
    }

    @Test public void draftAndVersionHaveDistinctInvariants() {
        RenewalEditor.Draft draft = new RenewalEditor.Draft(null);
        assertFalse(draft.changed());
        assertTrue(Renewal.validId(draft.key));
        draft.name = " Music ";
        draft.amount = "200,05";
        Renewal data = draft.value();
        assertTrue(draft.changed());
        assertEquals(0, data.version);
        assertEquals("", data.id);
        assertEquals("Music", data.name);
        assertEquals(20005, data.amount);
        assertNotEquals(draft.key, new RenewalEditor.Draft(null).key);
        Renewal saved = row("2026-02-13", WEEK, 4900, 0, false);
        RenewalEditor.Draft edit = new RenewalEditor.Draft(saved);
        assertFalse(edit.changed());
        edit.active = true;
        assertTrue(edit.changed());
        assertEquals(saved.identity, edit.value().identity);
        assertEquals(saved.last4, edit.value().last4);
        assertEquals(saved.version, edit.value().version);
        assertEquals(saved.id, edit.value().id);
        edit.notice = "31";
        assertThrows(IllegalArgumentException.class, edit::value);
    }

    @Test public void invalidRecordsCannotEnterCalendar() {
        assertThrows(IllegalArgumentException.class, () -> row("2001-01-01", ONCE, 0, 0, true));
        assertThrows(IllegalArgumentException.class, () -> row("2001-01-01", ONCE, 1000000000, 0, true));
        assertThrows(IllegalArgumentException.class, () -> row("2001-01-01", MONTH, 100, -1, true));
        assertThrows(IllegalArgumentException.class, () -> row("1999-12-31", MONTH, 100, 30, true));
        assertThrows(IllegalArgumentException.class, () -> new Renewal("", 1, "X", 1, LocalDate.now(),
                WEEK, 0, "", "", "", true));
        assertThrows(IllegalArgumentException.class, () -> new Renewal("bad-id", 1, "X", 1, LocalDate.now(),
                WEEK, 0, "", "", "", true));
    }

    @Test public void monthEndReturnsToOriginalDay() {
        LocalDate anchor = LocalDate.of(2024, 1, 31);
        assertEquals(LocalDate.of(2024, 2, 29), MONTH.next(anchor, LocalDate.of(2024, 2, 1)));
        assertEquals(LocalDate.of(2024, 3, 31), MONTH.next(anchor, LocalDate.of(2024, 3, 1)));
        assertEquals(LocalDate.of(2025, 2, 28), MONTH.next(anchor, LocalDate.of(2025, 2, 28)));
        assertEquals(LocalDate.of(2024, 4, 30), QUARTER.next(anchor, anchor.plusDays(2)));
        assertEquals(LocalDate.of(2024, 7, 31), QUARTER.next(anchor, LocalDate.of(2024, 5, 1)));
        assertEquals(LocalDate.of(2028, 2, 29), YEAR.next(LocalDate.of(2024, 2, 29), LocalDate.of(2028, 1, 5)));
    }

    @Test public void oncePausedAndWeeklyDatesAreCountedExactly() {
        Renewal weekly = row("2026-01-01", WEEK, 19999, 3, true);
        Renewal once = row("2026-01-01", ONCE, 1, 0, true);
        Renewal inactive = row("2026-01-01", MONTH, 1500, 1, false);
        List<Renewal> rows = Arrays.asList(weekly, once, inactive);
        Renewal.Month january = new Renewal.Month(rows, YearMonth.of(2026, 1));
        assertEquals(6, january.charges.size());
        assertEquals(20000, january.days[0]);
        assertEquals(19999, january.days[28]);
        assertEquals(0, january.days[29]);
        assertEquals(99996, january.total);
        assertEquals(4, new Renewal.Month(rows, YearMonth.of(2026, 2)).charges.size());
        assertNull(once.next(once.first.plusDays(1)));
        assertNull(inactive.next(inactive.first));
        assertTrue(Renewal.upcoming(rows, once.first.plusDays(3)).isEmpty());
        assertEquals(1, Renewal.upcoming(rows, once.first.plusDays(4)).size());
    }

    @Test public void totalsDoNotOverflowAtQuota() {
        List<Renewal> rows = new ArrayList<>();
        for (int i = 0; i < 200; i++) rows.add(row("2026-01-01", WEEK, 999999999, 30, true));
        Renewal.Month month = new Renewal.Month(rows, YearMonth.of(2026, 1));
        assertEquals(1000, month.charges.size());
        assertEquals(999999999000L, month.total);
        assertEquals(199999999800L, month.days[0]);
        assertEquals("9\u00a0999\u00a0999\u00a0990\u00a0₽", Renewal.money(month.total));
    }
}
