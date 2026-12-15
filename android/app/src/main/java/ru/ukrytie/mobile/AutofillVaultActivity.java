package ru.ukrytie.mobile;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import org.json.JSONObject;
import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Foreground account authentication shared by the system's fill and save flows. */
abstract class AutofillVaultActivity extends Activity {
    private final ExecutorService queue = Executors.newSingleThreadExecutor();
    PhoneLayout ui;
    ApiClient api;
    String destination;
    private boolean pending, usingVault;
    private Runnable dismissPrompt;

    abstract boolean validRequest();
    abstract void showOptions();
    boolean acceptsAccount(ApiClient client) { return true; }

    @Override public void onCreate(Bundle ignored) {
        super.onCreate(null);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    }

    private void list() {
        if (FillAccount.current(this) != api || !validRequest()) { finish(); return; }
        usingVault = true;
        showOptions();
    }

    final void screen(String title) {
        ui = new PhoneLayout(this, this::finish, null);
        ui.body.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        ui.heading(title);
        if (destination != null) ui.add(ui.body, ui.text(destination, 16, PhoneLayout.INK, true), 8);
    }

    final void note(String text) { ui.add(ui.body, ui.text(text, 16, PhoneLayout.MUTED, false), 12); }
    final void button(String text, boolean primary, Runnable click) {
        Button btn = ui.button(text, primary, () -> { if (!pending) click.run(); });
        ui.add(ui.body, btn, 12);
    }

    final void begin() {
        usingVault = false;
        api = FillAccount.current(this);
        if (api != null) { list(); return; }
        api = FillAccount.paired(this);
        if (api == null) {
            screen("Подключите Укрытие по Wi-Fi");
            note("Подключитесь к серверу в Укрытии, затем вернитесь к форме входа.");
            button("Открыть Укрытие", true, this::openApp);
        } else login("");
    }

    final void openApp() {
        startActivity(new Intent(this, MainActivity.class));
        finish();
    }

    private void login(String message) {
        screen("Вход в Укрытие");
        LinearLayout panel = ui.panel();
        EditText email = ui.input(panel, "Почта аккаунта", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        EditText password = ui.input(panel, "Пароль Укрытия", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        email.setFilters(new InputFilter[] { new InputFilter.LengthFilter(254) });
        password.setFilters(new InputFilter[] { new InputFilter.LengthFilter(1024) });
        button("Войти", true, () -> {
            String user = email.getText().toString().trim(), proof = password.getText().toString();
            if (user.isEmpty() || proof.isEmpty()) { ui.error("Введите почту и пароль аккаунта."); return; }
            password.setText("");
            request(() -> api.login(user, proof), reply -> {
                if (reply.optBoolean("mfa_required")) mfa(reply.optString("token"));
                else signedIn();
            }, e -> login(e.getMessage()));
        });
        ui.error(message);
    }

    private void mfa(String challenge) {
        screen("Подтверждение входа");
        EditText input = ui.input(ui.panel(), "Код MFA или резервный код", "",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        button("Подтвердить", true, () -> {
            String code = input.getText().toString().trim();
            input.setText("");
            request(() -> api.mfa(challenge, code), ignored -> signedIn(), e -> {
                if ("INVALID_TOKEN".equals(e.code)) login(e.getMessage());
                else ui.error(e.getMessage());
            });
        });
    }

    private void signedIn() {
        ApiClient active = FillAccount.current(this);
        if ((active != null && active != api) || !acceptsAccount(api)) { finish(); return; }
        FillAccount.signedIn(this, api);
        if (FillAccount.current(this) != api) { finish(); return; }
        list();
    }

    private void unlock(String message) {
        screen("Подтвердите вход");
        FillUnlockForm.show(ui, (password, code) ->
            request(() -> api.stepUp(password, code), ignored -> list(), error -> unlock(error.getMessage())));
        ui.error(message);
    }

    final boolean unlocked(JSONObject reply) {
        String keyId = reply.optString("key_id", "");
        if (api.vaultReady(keyId)) return true;
        keyScreen(keyId, "");
        return false;
    }

    private void keyScreen(String keyId, String message) {
        screen("Ключ хранилища");
        boolean saved = BiometricVault.matches(this, api, keyId);
        if (!keyId.matches("[a-zA-Z0-9_-]{43}")) {
            note("Откройте в веб-кабинете «Настройки» → «Ключ хранилища». Создайте и сохраните ключ.");
            button("Проверить снова", true, this::list);
        } else {
            String unavailable = BiometricVault.unavailable(this);
            if (saved && unavailable == null) {
                button("Открыть по биометрии", true, () -> prompt(keyId, null));
                note("Или введите ключ из веб-кабинета. Хранилище откроется на 10 минут.");
            } else {
                note("Введите ключ из веб-кабинета. Хранилище откроется на 10 минут.");
            }
            LinearLayout panel = ui.panel();
            EditText input = ui.input(panel, "Ключ из 43 символов", "",
                    InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
            input.setImeOptions(EditorInfo.IME_ACTION_DONE | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
            input.setSaveEnabled(false);
            CheckBox enroll = new CheckBox(this);
            if (!saved && unavailable == null) {
                enroll.setText("Включить биометрию");
                enroll.setSaveEnabled(false);
                ui.add(panel, enroll, 6);
            }
            Runnable submit = () -> {
                if (pending || !mayUnlock()) return;
                getSystemService(InputMethodManager.class).hideSoftInputFromWindow(input.getWindowToken(), 0);
                String text = input.getText().toString().trim();
                input.setText("");
                try {
                    VaultCipher candidate = VaultCipher.unlock(text, keyId);
                    if (enroll.isChecked()) prompt(keyId, candidate);
                    else openVault(candidate, api.vaultEpoch());
                } catch (GeneralSecurityException invalid) {
                    ui.error("Ключ не подходит для этого аккаунта. Проверьте все 43 символа.");
                }
            };
            input.setOnEditorActionListener((field, action, event) -> {
                if (action != EditorInfo.IME_ACTION_DONE) return false;
                submit.run();
                return true;
            });
            button("Открыть хранилище", !saved || unavailable != null, submit);
            if (unavailable != null) note(unavailable);
        }
        button("Отмена", false, this::finish);
        ui.error(message);
    }

    final boolean mayUnlock() {
        return !isFinishing() && !isDestroyed() && FillAccount.current(this) == api && validRequest();
    }

    private void prompt(String keyId, VaultCipher candidate) {
        if (Build.VERSION.SDK_INT < 30 || !mayUnlock()) {
            if (candidate != null) candidate.lock();
            finish();
            return;
        }
        pending = true;
        try {
            BiometricVault.Operation op = new BiometricVault.Operation(this, api, keyId, candidate);
            VaultPrompt prompt = new VaultPrompt(this, op);
            dismissPrompt = () -> prompt.dismiss("");
            prompt.show();
        } catch (IOException | GeneralSecurityException | RuntimeException error) {
            if (candidate != null) candidate.lock();
            BiometricVault.clear(this);
            promptFinished(keyId, "Биометрия недоступна или изменилась. Введите ключ вручную и настройте её заново.");
        }
    }

    final void promptFinished(String keyId, String message) {
        dismissPrompt = null;
        pending = false;
        if (mayUnlock()) keyScreen(keyId, message);
        else finish();
    }

    final void openVault(VaultCipher candidate, long epoch) {
        dismissPrompt = null;
        pending = false;
        if (!mayUnlock()) { candidate.lock(); finish(); return; }
        if (api.unlockVault(candidate, epoch)) list();
        else finish();
    }

    final void vaultError(ApiClient.ApiException error) {
        if ("STEP_UP_REQUIRED".equals(error.code)) {
            api.lockVault();
            unlock("");
        }
        else if ("VAULT_LOCKED".equals(error.code)) list();
        else if (error.status == 401) begin();
        else {
            screen("Автозаполнение");
            ui.error(error.getMessage());
            button("Повторить", true, this::list);
            button("Отмена", false, this::finish);
        }
    }

    interface Call { JSONObject run() throws ApiClient.ApiException; }

    final void request(Call call, Consumer<JSONObject> success, Consumer<ApiClient.ApiException> failure) {
        if (pending) return;
        if (!validRequest() || (usingVault && FillAccount.current(this) != api)) { finish(); return; }
        pending = true;
        ui.progress.setVisibility(View.VISIBLE);
        queue.execute(() -> {
            try {
                JSONObject reply = call.run();
                runOnUiThread(() -> complete(false, () -> success.accept(reply)));
            } catch (ApiClient.ApiException error) {
                runOnUiThread(() -> complete(error.status == 401, () -> failure.accept(error)));
            }
        });
    }

    private void complete(boolean unauthorized, Runnable action) {
        if (isFinishing() || isDestroyed()) return;
        pending = false;
        ui.progress.setVisibility(View.INVISIBLE);
        if (!validRequest()) { finish(); return; }
        if (usingVault && FillAccount.current(this) != api) {
            if (unauthorized && FillAccount.current(this) == null) begin();
            else finish();
            return;
        }
        action.run();
    }

    @Override protected void onResume() {
        super.onResume();
        if (!validRequest() || (usingVault && FillAccount.current(this) != api)) finish();
    }

    @Override protected void onStop() {
        if (dismissPrompt != null) dismissPrompt.run();
        super.onStop();
    }

    @Override protected void onDestroy() {
        if (dismissPrompt != null) dismissPrompt.run();
        queue.shutdownNow();
        super.onDestroy();
    }
}
