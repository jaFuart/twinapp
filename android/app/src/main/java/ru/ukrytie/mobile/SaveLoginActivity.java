package ru.ukrytie.mobile;

import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputFilter;
import android.text.InputType;
import android.widget.EditText;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class SaveLoginActivity extends AutofillVaultActivity {
    private final Handler timer = new Handler(Looper.getMainLooper());
    private SaveDraft draft;
    private JSONObject target;
    private String appLabel;

    @Override public void onCreate(Bundle ignored) {
        super.onCreate(null);
        if (getIntent().getData() != null) draft = SaveDraft.open(this, getIntent().getData().getLastPathSegment());
        if (!validRequest()) { finish(); return; }
        timer.postDelayed(this::finish, draft.remaining());
        FillForm form = draft.form;
        if (form.webHost != null) {
            confirmSite();
        } else {
            target = FillTarget.nativeTarget(form.target.packageName, form.target.fingerprint);
            appLabel = form.target.applicationLabel(this);
            destination = appLabel == null ? form.target.packageName : appLabel + "\n" + form.target.packageName;
            begin();
        }
    }

    @Override boolean validRequest() { return draft != null && draft.valid(this); }

    @Override boolean acceptsAccount(ApiClient account) { return draft != null && draft.acceptsOwner(account); }

    private void confirmSite() {
        screen("Сохранение для сайта");
        FillForm form = draft.form;
        note("Домен формы — " + form.webHost + ". Android не подтвердил её порт. Сверьте полный адрес страницы входа в браузере и укажите его здесь.");
        EditText url = ui.input(ui.panel(), "Адрес открытого сайта", "https://" + form.webHost,
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        url.setFilters(new InputFilter[] { new InputFilter.LengthFilter(2048) });
        button("Продолжить", true, () -> {
            String origin = form.confirmedOrigin(url.getText().toString().trim());
            if (origin == null) { url.setError("Проверьте HTTPS-адрес, домен и порт страницы входа."); return; }
            destination = origin;
            try { target = new JSONObject().put("origin", origin); }
            catch (JSONException impossible) { throw new IllegalStateException(impossible); }
            begin();
        });
        button("Отмена", false, this::finish);
    }

    @Override void showOptions() {
        if (!draft.attach(this, api)) { finish(); return; }
        screen("Сохранить данные входа");
        String login = draft.login();
        note("Логин: " + login);
        request(() -> api.autofillSaveOptions(target, login), options -> {
            JSONArray cards = options.optJSONArray("items");
            if (cards.length() == 0 && options.optBoolean("can_create")) {
                note(draft.form.webHost == null
                        ? "Новая карточка сохранит логин и пароль и будет привязана к подписи этого приложения."
                        : "Новая карточка сохранит логин и пароль для указанного сайта.");
                button("Создать карточку", true, () -> save(null, null));
            } else if (cards.length() > 0) {
                for (int i = 0; i < cards.length(); i++) {
                    JSONObject card = cards.optJSONObject(i);
                    String label = card.optString("label"), id = card.optString("id");
                    String address = card.isNull("address") ? "" : card.optString("address");
                    if (cards.length() == 1) note("Карточка: " + label);
                    String action = cards.length() == 1 ? "Обновить пароль" :
                            "Обновить пароль · " + label + "\n" + (address.isEmpty() ? id : address);
                    button(action, true, () -> save(id, card.optInt("version")));
                }
            } else note("Создание карточки недоступно для этого аккаунта.");
            button("Отмена", false, this::finish);
        }, this::vaultError);
    }

    private void save(String cardId, Integer version) {
        ApiClient account = api;
        String login = draft.login();
        request(() -> {
            String secret = draft.confirmedPassword(this, account);
            if (secret == null) throw new ApiClient.ApiException(0, "FORM_EXPIRED", "Откройте форму входа ещё раз.");
            return account.autofillSave(target, login, secret, cardId, version, cardId == null ? appLabel : null);
        }, result -> {
            String status = result.optString("status");
            String message = "created".equals(status) ? "Карточка создана" :
                    "updated".equals(status) ? "Пароль обновлён" : "Этот пароль уже сохранён";
            Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
            finish();
        }, this::vaultError);
    }

    @Override protected void onDestroy() {
        timer.removeCallbacksAndMessages(null);
        if (draft != null) draft.close();
        super.onDestroy();
    }
}
