package ru.ukrytie.mobile;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Account-scoped storage for small local archives. Each feature has its own key and domain. */
final class LocalArchive {
    private static final int IV_BYTES = 12;
    private static final int MAX_BYTES = 1024 * 1024;

    static String scope(String prefix, String connection, String owner) {
        if (connection.isEmpty() || owner.isEmpty()) throw new IllegalArgumentException();
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest((connection + "\n" + owner).getBytes(StandardCharsets.UTF_8));
            StringBuilder id = new StringBuilder(prefix);
            for (byte b : digest) id.append(Character.forDigit((b & 255) >>> 4, 16)).append(Character.forDigit(b & 15, 16));
            return id.toString();
        } catch (GeneralSecurityException unavailable) {
            throw new IllegalStateException(unavailable);
        }
    }

    static byte[] seal(byte[] clear, SecretKey key, String scope) throws GeneralSecurityException, IOException {
        if (clear.length > MAX_BYTES - 64) throw new IOException();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key);
        cipher.updateAAD(scope.getBytes(StandardCharsets.UTF_8));
        byte[] iv = cipher.getIV();
        if (iv.length != IV_BYTES) throw new GeneralSecurityException();
        byte[] encrypted = cipher.doFinal(clear);
        byte[] result = Arrays.copyOf(iv, iv.length + encrypted.length);
        System.arraycopy(encrypted, 0, result, iv.length, encrypted.length);
        return result;
    }

    static byte[] open(byte[] data, SecretKey key, String scope) throws GeneralSecurityException, IOException {
        if (data.length < IV_BYTES + 16 || data.length > MAX_BYTES) throw new IOException();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, Arrays.copyOf(data, IV_BYTES)));
        cipher.updateAAD(scope.getBytes(StandardCharsets.UTF_8));
        return cipher.doFinal(data, IV_BYTES, data.length - IV_BYTES);
    }

    private LocalArchive() {}
}
