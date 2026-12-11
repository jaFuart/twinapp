package ru.ukrytie.mobile;

import android.app.KeyguardManager;
import android.app.assist.AssistStructure;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.service.autofill.Dataset;
import android.text.InputFilter;
import android.text.InputType;
import android.view.autofill.AutofillManager;
import android.view.autofill.AutofillValue;
import android.widget.EditText;
import android.widget.LinearLayout;

import org.json.JSONException;
import org.json.JSONObject;

abstract class FormFillActivity extends AutofillVaultActivity {
    abstract boolean handlesRegistration();
    UkrytieAutofillService.Ticket ticket;
    JSONObject target;

    @Override public void onCreate(Bundle ignored) {
        super.onCreate(null);
        setResult(RESULT_CANCELED);
        if (getIntent().getData() != null)
            ticket = UkrytieAutofillService.take(getIntent().getData().getLastPathSegment());
        if (!validRequest() || ticket.form.registration() != handlesRegistration()) { finish(); return; }
        try {
            AssistStructure structure = getIntent().getParcelableExtra(AutofillManager.EXTRA_ASSIST_STRUCTURE);
            if (!ticket.form.same(FillForm.from(this, structure))) { finish(); return; }
        } catch (RuntimeException invalid) { finish(); return; }
        getIntent().removeExtra(AutofillManager.EXTRA_ASSIST_STRUCTURE);
        FillForm form = ticket.form;
        if (form.webHost != null) { consent(); return; }
        target = FillTarget.nativeTarget(form.target.packageName, form.target.fingerprint);
        String label = handlesRegistration() ? form.target.applicationLabel(this) : null;
        destination = label == null ? form.target.packageName : label + "\n" + form.target.packageName;
        begin();
    }

    @Override boolean validRequest() {
        return ticket != null && ticket.valid(this) && !getSystemService(KeyguardManager.class).isKeyguardLocked()
                && ticket.form.target.fingerprint.equals(FillTarget.signer(this, ticket.form.target.packageName));
    }

    private void consent() {
        screen("Проверка сайта");
        FillForm form = ticket.form;
        note("Браузер подтвердил домен формы " + form.webHost + ", но не передал её порт.");
        if (form.visibleAuthority == null) {
            note("Адресная строка скрыта от службы автозаполнения. Сверьте полный адрес открытой страницы и введите его или вставьте из адресной строки браузера.");
        }
        if (handlesRegistration() && form.incompleteSubmission)
            note("Браузер передал неполные сведения об отправке формы. Продолжайте только на знакомой странице регистрации.");
        note(handlesRegistration() ? "Сверьте адрес страницы регистрации. После подтверждения Укрытие заполнит адрес и оба поля пароля."
                : "Разрешить передачу пароля форме на любом HTTPS-порту этого домена только сейчас?");
        LinearLayout panel = ui.panel();
        EditText url = ui.input(panel, "Адрес открытого сайта", "https://" + form.webHost,
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        url.setFilters(new InputFilter[] { new InputFilter.LengthFilter(2048) });
        button("Разрешить один раз", true, () -> {
            String origin = form.confirmedOrigin(url.getText().toString().trim());
            if (origin == null) { url.setError("Введите HTTPS-адрес открытой страницы с тем же доменом и портом."); return; }
            destination = origin;
            try { target = new JSONObject().put("origin", origin); }
            catch (JSONException impossible) { throw new IllegalStateException(impossible); }
            begin();
        });
        button("Отмена", false, this::finish);
    }

    final void returnDataset(String label, String login, String password) {
        if (FillAccount.current(this) != api || !validRequest()) { finish(); return; }
        FillForm form = ticket.form;
        AutofillValue secret = AutofillValue.forText(password);
        Dataset.Builder data = new Dataset.Builder(UkrytieAutofillService.label(this, label))
                .setValue(form.login, AutofillValue.forText(login)).setValue(form.password, secret);
        if (form.registration()) data.setValue(form.confirmation, secret);
        else SaveDraft.rememberFilled(getIntent().getData().getLastPathSegment(), login, password);
        Intent result = new Intent().putExtra(AutofillManager.EXTRA_AUTHENTICATION_RESULT, data.build());
        if (Build.VERSION.SDK_INT >= 31) result.putExtra(AutofillManager.EXTRA_AUTHENTICATION_RESULT_EPHEMERAL_DATASET, true);
        setResult(RESULT_OK, result);
        finish();
    }
}
