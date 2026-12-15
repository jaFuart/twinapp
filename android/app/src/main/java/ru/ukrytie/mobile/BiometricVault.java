package ru.ukrytie.mobile;

import android.annotation.TargetApi;
import android.content.Context;
import android.content.SharedPreferences;
import android.hardware.biometrics.BiometricManager;
import android.os.Build;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** One opt-in, device-local copy. Every wrap and unwrap requires its own strong biometric. */
final class BiometricVault {
    private static final String ALIAS = "ukrytie-vault-biometric-v1";
    private static final String STORE = "AndroidKeyStore";
    private static final Base64.Encoder ENCODE = Base64.getUrlEncoder().withoutPadding();

    // All enrollment changes and prompt results run on the main thread.
    private static long generation;

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("vault_biometric", Context.MODE_PRIVATE);
    }

    private static String owner(ApiClient api) {
        String identity = api.server.savedValue() + "\n" + api.ownerId();
        try {
            return ENCODE.encodeToString(MessageDigest.getInstance("SHA-256")
                    .digest(identity.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    static void bind(Context context, ApiClient api) {
        String saved = prefs(context).getString("owner", null);
        if (saved != null && !saved.equals(owner(api))) clear(context);
    }

    static boolean enabled(Context context, ApiClient api) {
        return api.hasSession() && owner(api).equals(prefs(context).getString("owner", null));
    }

    static boolean matches(Context context, ApiClient api, String keyId) {
        if (!enabled(context, api)) return false;
        if (keyId.equals(prefs(context).getString("key_id", null))) return true;
        clear(context);
        return false;
    }

    static String unavailable(Context context) {
        if (Build.VERSION.SDK_INT < 30) return "Для биометрии нужен Android 11 или новее.";
        BiometricManager manager = context.getSystemService(BiometricManager.class);
        if (manager != null) {
            int status = manager.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG);
            if (status == BiometricManager.BIOMETRIC_SUCCESS) return null;
            if (status == BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED) {
                if (prefs(context).contains("owner")) clear(context);
                return "Для биометрии настройте отпечаток или другой надёжный способ распознавания в Android.";
            }
        }
        return "На этом устройстве сейчас недоступна биометрия высокого уровня защиты.";
    }

    private static KeyStore store() throws GeneralSecurityException, IOException {
        KeyStore store = KeyStore.getInstance(STORE);
        store.load(null);
        return store;
    }

    static void clear(Context context) {
        generation++;
        prefs(context).edit().clear().commit();
        try {
            store().deleteEntry(ALIAS);
        } catch (GeneralSecurityException | IOException | RuntimeException unavailable) {
            // The encrypted copy has already been removed. Enrollment always creates a fresh key.
        }
    }

    @TargetApi(30)
    private static SecretKey createKey() throws GeneralSecurityException {
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE);
        generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
                .setInvalidatedByBiometricEnrollment(true)
                .build());
        return generator.generateKey();
    }

    static final class Operation {
        final Cipher cipher;
        final String keyId;
        final String binding;
        final long epoch;
        private final long revision;
        private final byte[] ciphertext;
        private VaultCipher candidate;

        Operation(Context context, ApiClient api, String keyId, VaultCipher candidate)
                throws IOException, GeneralSecurityException {
            if (Build.VERSION.SDK_INT < 30 || !api.hasSession()) throw new GeneralSecurityException();
            this.keyId = keyId;
            this.binding = owner(api);
            this.candidate = candidate;
            epoch = api.vaultEpoch();
            cipher = Cipher.getInstance("AES/GCM/NoPadding");
            if (candidate != null) {
                if (enabled(context, api) || !candidate.keyId.equals(keyId)) throw new GeneralSecurityException();
                generation++;
                cipher.init(Cipher.ENCRYPT_MODE, createKey());
                ciphertext = null;
            } else {
                if (!matches(context, api, keyId)) throw new GeneralSecurityException();
                SharedPreferences saved = prefs(context);
                byte[] nonce = Base64.getUrlDecoder().decode(saved.getString("nonce", ""));
                ciphertext = Base64.getUrlDecoder().decode(saved.getString("wrapped", ""));
                if (nonce.length != 12 || ciphertext.length != 48) throw new GeneralSecurityException();
                SecretKey key = (SecretKey) store().getKey(ALIAS, null);
                if (key == null) throw new GeneralSecurityException();
                cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, nonce));
            }
            revision = generation;
        }

        boolean enrolling() { return candidate != null; }

        boolean current(ApiClient api) {
            return revision == generation && api.hasSession() && api.vaultEpoch() == epoch && binding.equals(owner(api));
        }

        VaultCipher complete(Context context, ApiClient api, Cipher authorized)
                throws GeneralSecurityException, IOException {
            if (authorized != cipher || !current(api)) throw new GeneralSecurityException();
            byte[] aad = ("ukrytie:biometric:v1:" + binding + ":" + keyId).getBytes(StandardCharsets.UTF_8);
            authorized.updateAAD(aad);
            if (!enrolling()) return VaultCipher.unlock(authorized.doFinal(ciphertext), keyId);
            byte[] nonce = authorized.getIV();
            byte[] wrapped = candidate.sealForDevice(authorized);
            if (nonce.length != 12 || wrapped.length != 48 || !prefs(context).edit().clear()
                    .putString("owner", binding).putString("key_id", keyId)
                    .putString("nonce", ENCODE.encodeToString(nonce))
                    .putString("wrapped", ENCODE.encodeToString(wrapped)).commit()) throw new IOException();
            VaultCipher result = candidate;
            candidate = null;
            return result;
        }

        void cancel(Context context) {
            if (candidate != null) {
                candidate.lock();
                candidate = null;
                if (revision == generation) clear(context);
            }
        }
    }
}
