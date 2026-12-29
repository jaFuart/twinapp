package ru.ukrytie.mobile;

import org.junit.Test;
import static org.junit.Assert.*;
import static ru.ukrytie.mobile.ParkingCheck.*;

public class ParkingCheckTest {
    @Test public void readinessNeedsBothEnds() {
        for (int mask = 0; mask < 32; mask++) {
            ParkingCheck status = connection((mask & 1) != 0, (mask & 2) != 0, (mask & 4) != 0,
                    (mask & 8) != 0, (mask & 16) != 0);
            assertEquals(mask == 31, status == READY);
        }
        assertEquals(POLL, connection(false, false, false, false, false));
        assertEquals(NO_GOOGLE, connection(true, false, true, true, true));
        assertEquals(NO_WORKER, connection(true, true, false, true, true));
        assertEquals(STARTING, connection(true, true, true, false, true));
    }

    @Test public void blockedMutedAndInactiveAreIndependent() {
        String blocked = READY.explain(false, false, false, false);
        assertTrue(blocked.contains("блокирует"));
        assertTrue(blocked.contains("QR-код отключён"));
        assertFalse(blocked.contains("Проба проверяет"));
        String quiet = POLL.explain(true, true, true, true);
        assertTrue(quiet.contains("без звука"));
        assertTrue(quiet.contains("без push"));
        assertTrue(quiet.contains("в фоне"));
        assertTrue(quiet.contains("другом устройстве"));
    }

    @Test public void revokedCredentialsAreDifferentFromOffline() {
        assertEquals(EXPIRED, failed(401));
        assertEquals(EXPIRED, failed(403));
        assertEquals(OFFLINE, failed(0));
        assertEquals(UNAVAILABLE, failed(503));
        assertEquals(UNAVAILABLE, failed(429));
    }
}
