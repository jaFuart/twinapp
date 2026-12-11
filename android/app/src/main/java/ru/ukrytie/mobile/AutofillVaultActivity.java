package ru.ukrytie.mobile;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import org.json.JSONObject;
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

    final void vaultError(ApiClient.ApiException error) {
        if ("STEP_UP_REQUIRED".equals(error.code)) unlock("");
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

    @Override protected void onDestroy() { queue.shutdownNow(); super.onDestroy(); }
}
