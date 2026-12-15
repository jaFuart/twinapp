package ru.ukrytie.mobile;

import android.annotation.TargetApi;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.CancellationSignal;

import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.concurrent.Executor;

/** Holds a single foreground request. Late results from a dismissed prompt cannot reopen the vault. */
@TargetApi(30)
final class VaultPrompt extends BiometricPrompt.AuthenticationCallback {
    private final AutofillVaultActivity activity;
    private final BiometricVault.Operation operation;
    private final CancellationSignal cancel = new CancellationSignal();
    private boolean done;

    VaultPrompt(AutofillVaultActivity activity, BiometricVault.Operation operation) {
        this.activity = activity;
        this.operation = operation;
    }

    void show() {
        Executor ui = activity.getMainExecutor();
        boolean setup = operation.enrolling();
        BiometricPrompt prompt = new BiometricPrompt.Builder(activity)
                .setTitle(setup ? "Включить биометрию" : "Открыть хранилище")
                .setDescription(setup
                        ? "Сохранить зашифрованную копию ключа на этом телефоне. Доступ получат все, чья биометрия добавлена в Android."
                        : "Хранилище Укрытия откроется на 10 минут.")
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                .setConfirmationRequired(true)
                .setNegativeButton("Отмена", ui, (dialog, which) -> dismiss(""))
                .build();
        prompt.authenticate(new BiometricPrompt.CryptoObject(operation.cipher), cancel, ui, this);
    }

    void dismiss(String message) {
        if (done) return;
        done = true;
        cancel.cancel();
        operation.cancel(activity);
        activity.promptFinished(operation.keyId, message);
    }

    @Override public void onAuthenticationError(int code, CharSequence error) {
        boolean cancelled = code == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED
                || code == BiometricPrompt.BIOMETRIC_ERROR_CANCELED;
        dismiss(cancelled ? "" : "Не удалось подтвердить биометрию. Введите ключ вручную или повторите позже.");
    }

    @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
        if (done) return;
        if (!activity.mayUnlock() || !operation.current(activity.api)) {
            dismiss("");
            return;
        }
        VaultCipher key;
        try {
            key = operation.complete(activity, activity.api, result.getCryptoObject().getCipher());
        } catch (GeneralSecurityException | IOException | RuntimeException error) {
            if (!operation.enrolling()) BiometricVault.clear(activity);
            dismiss("Не удалось проверить ключ. Введите его вручную и настройте биометрию заново.");
            return;
        }
        done = true;
        activity.openVault(key, operation.epoch);
    }
}
