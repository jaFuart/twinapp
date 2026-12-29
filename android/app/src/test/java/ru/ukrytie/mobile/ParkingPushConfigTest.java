package ru.ukrytie.mobile;

import org.junit.Test;
import java.util.Collections;
import static org.junit.Assert.*;

public class ParkingPushConfigTest {
    private static final String ORIGIN = ServerConnection.PUBLIC_ORIGIN;
    private static final String PROJECT = "twin-test-123";
    private static final String APP = "1:123456788:android:abc123456789ff";
    private static final String KEY = "AIza" + "abcdefghijklmnopqrstuvwxyz123456789";

    @Test public void initialRegistrationCannotReuseAnotherGrant() {
        assertEquals(ParkingPushConfig.Binding.REGISTER, ParkingPushConfig.binding(false, true, true, true));
        assertEquals(ParkingPushConfig.Binding.REGISTER, ParkingPushConfig.binding(true, false, false, false));
        assertEquals(ParkingPushConfig.Binding.REGISTER, ParkingPushConfig.binding(true, false, true, false));
        assertEquals(ParkingPushConfig.Binding.BOUND, ParkingPushConfig.binding(true, true, true, false));
    }

    @Test public void retiredTokenMustBeReplacedEvenAfterAnOfflineRetry() {
        assertEquals(ParkingPushConfig.Binding.REPLACE_TOKEN, ParkingPushConfig.binding(true, true, false, false));
        assertEquals(ParkingPushConfig.Binding.REPLACE_TOKEN, ParkingPushConfig.binding(true, false, false, true));
        assertEquals(ParkingPushConfig.Binding.REGISTER, ParkingPushConfig.binding(false, true, false, false));
    }

    @Test public void acceptsOnlyProductionConfiguration() {
        ParkingPushConfig ok = ParkingPushConfig.parse(ORIGIN, PROJECT, APP, KEY);
        assertNotNull(ok);
        assertEquals("123456788", ok.sender);
        assertTrue(ok.matches(ParkingPushConfig.parse(ORIGIN, PROJECT, APP, KEY)));
        assertFalse(ok.matches(ParkingPushConfig.parse(ORIGIN, PROJECT + "2", APP, KEY)));
        assertFalse(ok.matches(null));
        for (String origin : new String[]{null, "http://twinapp.ru", ORIGIN + ".invalid",
                "https://10.0.2.2:18443", ServerConnection.USB_ORIGIN})
            assertNull(ParkingPushConfig.parse(origin, PROJECT, APP, KEY));
        assertNull(ParkingPushConfig.parse(ORIGIN, null, APP, KEY));
        assertNull(ParkingPushConfig.parse(ORIGIN, "a/b/c/d", APP, KEY));
        assertNull(ParkingPushConfig.parse(ORIGIN, PROJECT, APP.replace("android","ios"), KEY));
        assertNull(ParkingPushConfig.parse(ORIGIN, PROJECT, APP, KEY + "1"));
        assertNull(ParkingPushConfig.parse(ORIGIN, PROJECT, APP, "bad"));
    }

    @Test public void rejectsUnknownSendersOrMessages() {
        ParkingPushConfig cfg = ParkingPushConfig.parse(ORIGIN, PROJECT, APP, KEY);
        assertTrue(cfg.accepts(cfg.sender, Collections.singletonMap("kind", "parking.sync.v1")));
        assertFalse(cfg.accepts(null, Collections.singletonMap("kind", "parking.sync.v1")));
        assertFalse(cfg.accepts("88888888", Collections.singletonMap("kind", "parking.sync.v1")));
        assertFalse(cfg.accepts(cfg.sender, Collections.singletonMap("kind", "parking.reply")));
        assertFalse(cfg.accepts(cfg.sender, null));
        assertFalse(cfg.accepts(cfg.sender, Collections.emptyMap()));
    }
}
