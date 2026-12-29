package ru.ukrytie.mobile;

import org.junit.Test;
import java.nio.charset.StandardCharsets;
import static org.junit.Assert.*;

public class QuickLoginTest {
    private static String fixture(int start) {
        byte[] bytes = new byte[32];
        for (int i = 0; i < bytes.length; i++) bytes[i] = (byte) (start + i);
        return java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    private static final String CREDENTIAL = fixture(0);
    private static final String NONCE = fixture(32);

    @Test public void proofIsBoundToCredentialNonceAndTwinLogin() {
        assertEquals("twin:android-login:v1:" + CREDENTIAL + ":" + NONCE,
                new String(QuickLogin.message(CREDENTIAL, NONCE), StandardCharsets.US_ASCII));
        for (String invalid : new String[]{"", "123", NONCE + "A", ":" + NONCE.substring(1), NONCE.substring(0, 42) + "/"}) {
            assertThrows(IllegalArgumentException.class, () -> QuickLogin.message(CREDENTIAL, invalid));
            assertThrows(IllegalArgumentException.class, () -> QuickLogin.message(invalid, NONCE));
        }
    }
}
