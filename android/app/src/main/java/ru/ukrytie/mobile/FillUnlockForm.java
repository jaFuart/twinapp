package ru.ukrytie.mobile;

import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;

final class FillUnlockForm {
    interface Submit { void submit(String password, String code); }

    static void show(PhoneLayout ui, Submit callback) {
        LinearLayout form = ui.panel();
        form.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        EditText password = ui.input(form, "Пароль Укрытия", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        EditText factor = ui.input(form, "Код MFA, если включён", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        password.setFilters(new InputFilter[] { new InputFilter.LengthFilter(1024) });
        factor.setFilters(new InputFilter[] { new InputFilter.LengthFilter(128) });
        Button submit = ui.button("Разблокировать", true, () -> {
            String proof = password.getText().toString();
            if (proof.isEmpty()) { password.setError("Введите пароль"); return; }
            String code = factor.getText().toString().trim();
            password.setText("");
            factor.setText("");
            callback.submit(proof, code);
        });
        ui.add(form, submit, 14);
        factor.setImeOptions(EditorInfo.IME_ACTION_DONE);
        factor.setOnEditorActionListener((view, action, event) ->
            action == EditorInfo.IME_ACTION_DONE && submit.performClick());
    }
}
