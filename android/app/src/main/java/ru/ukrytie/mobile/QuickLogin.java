package ru.ukrytie.mobile;

import android.annotation.TargetApi;
import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.Build;
import android.os.CancellationSignal;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;
import java.util.function.Consumer;

/** Opt-in login proof. The signing key never leaves Android Keystore and requires user presence. */
final class QuickLogin {
    private static final String STORE = "AndroidKeyStore";
    private static final String ALIAS = "twin-android-login-v1-";
    private static final Base64.Encoder ENCODE = Base64.getUrlEncoder().withoutPadding();

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("quick_login", Context.MODE_PRIVATE);
    }

    private static KeyStore store() throws Exception {
        KeyStore ks = KeyStore.getInstance(STORE);
        ks.load(null);
        return ks;
    }

    static boolean available(Context context, ApiClient api) {
        if (Build.VERSION.SDK_INT < 30 || !api.server.origin.startsWith("https://")) return false;
        KeyguardManager keyguard = context.getSystemService(KeyguardManager.class);
        BiometricManager auth = context.getSystemService(BiometricManager.class);
        return keyguard != null && keyguard.isDeviceSecure() && auth != null
                && auth.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG
                | BiometricManager.Authenticators.DEVICE_CREDENTIAL) == BiometricManager.BIOMETRIC_SUCCESS;
    }

    static String credential(Context ctx, ApiClient api) {
        SharedPreferences p = prefs(ctx);
        return api.server.savedValue().equals(p.getString("server", null)) ? p.getString("credential", "") : "";
    }

    static void bind(Context ctx, ApiClient api) {
        SharedPreferences p = prefs(ctx);
        if (p.contains("credential") && (credential(ctx, api).isEmpty()
                || !api.ownerId().equals(p.getString("owner", null)))) clear(ctx);
    }

    static void clear(Context ctx) {
        prefs(ctx).edit().clear().apply();
        remove(0);
        remove(1);
    }

    private static void remove(int slot) {
        try { store().deleteEntry(ALIAS + slot); }
        catch (Exception unavailable) { /* A missing key cannot be used to sign in. */ }
    }

    static final class Enrollment {
        private final int slot;
        private final String origin;
        Enrollment(Context ctx, ApiClient client) {
            slot = prefs(ctx).getInt("slot", 0) == 1 ? 0 : 1;
            origin = client.server.savedValue();
        }

        @TargetApi(30)
        String create() throws ApiClient.ApiException {
            try {
                KeyPairGenerator generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, STORE);
                generator.initialize(new KeyGenParameterSpec.Builder(ALIAS + slot,
                        KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                        .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                        .setDigests(KeyProperties.DIGEST_SHA256)
                        .setUserAuthenticationRequired(true)
                        .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG
                                | KeyProperties.AUTH_DEVICE_CREDENTIAL)
                        .build());
                return ENCODE.encodeToString(generator.generateKeyPair().getPublic().getEncoded());
            } catch (Exception error) {
                throw new ApiClient.ApiException(0, "DEVICE_KEY_INVALID",
                        "Не удалось создать ключ на телефоне. Снимите отметку быстрого входа и повторите.");
            }
        }

        boolean save(Context ctx, ApiClient api, String handle) {
            if (!api.hasSession() || !origin.equals(api.server.savedValue()) || !handle.matches("[A-Za-z0-9_-]{43}"))
                return false;
            if (!prefs(ctx).edit().clear().putInt("slot", slot).putString("server", origin)
                    .putString("owner", api.ownerId()).putString("credential", handle).commit()) {
                clear(ctx);
                return false;
            }
            remove(1 - slot);
            return true;
        }
    }

    static byte[] message(String credential, String challenge) {
        if (!credential.matches("[A-Za-z0-9_-]{43}") || !challenge.matches("[A-Za-z0-9_-]{43}"))
            throw new IllegalArgumentException();
        return ("twin:android-login:v1:" + credential + ":" + challenge).getBytes(StandardCharsets.US_ASCII);
    }

    @TargetApi(30)
    static void confirm(Activity host, ApiClient api, String handle, String nonce, CancellationSignal cancellation,
                        Consumer<String> success, Consumer<String> error) {
        try {
            SharedPreferences p = prefs(host);
            if (!available(host, api) || handle.isEmpty() || !handle.equals(credential(host, api)))
                throw new IllegalStateException();
            PrivateKey key = (PrivateKey) store().getKey(ALIAS + p.getInt("slot", -1), null);
            Signature signer = Signature.getInstance("SHA256withECDSA");
            signer.initSign(key);
            BiometricPrompt prompt = new BiometricPrompt.Builder(host)
                    .setTitle("Быстрый вход в Твин")
                    .setSubtitle("Подтвердите вход на этом телефоне")
                    .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG
                            | BiometricManager.Authenticators.DEVICE_CREDENTIAL).build();
            prompt.authenticate(new BiometricPrompt.CryptoObject(signer), cancellation, host.getMainExecutor(),
                    new BiometricPrompt.AuthenticationCallback() {
                @Override public void onAuthenticationError(int code, CharSequence reason) {
                    if (cancellation.isCanceled()) return;
                    if (code != BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED
                            && code != BiometricPrompt.BIOMETRIC_ERROR_CANCELED)
                        error.accept("Подтвердите вход на телефоне или используйте пароль.");
                }

                @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                    if (cancellation.isCanceled() || host.isDestroyed() || host.isFinishing()
                            || !handle.equals(credential(host, api)) || api.hasSession()) return;
                    try {
                        Signature authorized = result.getCryptoObject().getSignature();
                        if (authorized != signer) throw new IllegalStateException();
                        authorized.update(message(handle, nonce));
                        success.accept(ENCODE.encodeToString(authorized.sign()));
                    } catch (Exception denied) {
                        error.accept("Подтверждение не удалось. Повторите вход или введите пароль.");
                    }
                }
            });
        } catch (Exception invalidated) {
            if (handle.equals(credential(host, api))) clear(host);
            error.accept("Ключ телефона недоступен. Войдите по паролю и включите быстрый вход заново.");
        }
    }
}
