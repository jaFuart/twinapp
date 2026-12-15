package ru.ukrytie.mobile;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** The browser and Android authenticate the same card, revision and history length. */
final class VaultCipher {
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final Base64.Encoder ENCODER = Base64.getUrlEncoder().withoutPadding();
    private final byte[] key;
    final String keyId;
    private boolean locked;

    private VaultCipher(byte[] key, String keyId) {
        this.key = key;
        this.keyId = keyId;
    }

    static VaultCipher unlock(String input, String keyId) throws GeneralSecurityException {
        if (input.length() != 43) throw new GeneralSecurityException();
        return unlock(decode(input), keyId);
    }

    /** Takes ownership of the bytes, including when the fingerprint is incorrect. */
    static VaultCipher unlock(byte[] key, String keyId) throws GeneralSecurityException {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(key);
        if (key.length != 32 || !ENCODER.encodeToString(digest).equals(keyId)) {
            Arrays.fill(key, (byte) 0);
            throw new GeneralSecurityException();
        }
        return new VaultCipher(key, keyId);
    }

    synchronized byte[] sealForDevice(Cipher authenticated) throws GeneralSecurityException {
        if (locked) throw new GeneralSecurityException();
        return authenticated.doFinal(key);
    }

    synchronized void lock() {
        locked = true;
        Arrays.fill(key, (byte) 0);
    }

    private static byte[] decode(String encoded) throws GeneralSecurityException {
        try {
            byte[] value = Base64.getUrlDecoder().decode(encoded);
            if (!ENCODER.encodeToString(value).equals(encoded)) throw new GeneralSecurityException();
            return value;
        } catch (IllegalArgumentException invalid) {
            throw new GeneralSecurityException();
        }
    }

    static String nonce() {
        byte[] bytes = new byte[12];
        RANDOM.nextBytes(bytes);
        return ENCODER.encodeToString(bytes);
    }

    private synchronized Cipher cipher(int mode, String id, int version, int count, String nonce)
            throws GeneralSecurityException {
        if (locked || version < 1 || count < 1 || count > 5 || nonce.length() != 16) {
            throw new GeneralSecurityException();
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(mode, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, decode(nonce)));
        String context = "ukrytie:v2:" + keyId + ":" + id + ":" + version + ":" + count;
        cipher.updateAAD(context.getBytes(StandardCharsets.UTF_8));
        return cipher;
    }

    String seal(String id, int version, int count, String nonce, String history) throws GeneralSecurityException {
        Cipher aes = cipher(Cipher.ENCRYPT_MODE, id, version, count, nonce);
        return ENCODER.encodeToString(aes.doFinal(history.getBytes(StandardCharsets.UTF_8)));
    }

    String open(String id, int version, int count, String nonce, String ciphertext) throws GeneralSecurityException {
        Cipher aes = cipher(Cipher.DECRYPT_MODE, id, version, count, nonce);
        byte[] plaintext = aes.doFinal(decode(ciphertext));
        try {
            return new String(plaintext, StandardCharsets.UTF_8);
        } finally {
            Arrays.fill(plaintext, (byte) 0);
        }
    }
}
