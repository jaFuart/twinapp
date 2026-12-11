package ru.ukrytie.training;

import android.app.Activity;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Disposable, offline password form used by the Android system autofill test. */
public final class LoginActivity extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(24, 80, 24, 24);
        form.setFocusableInTouchMode(true);
        setContentView(form);
        EditText login = input(form, R.id.username, "Login", View.AUTOFILL_HINT_USERNAME,
                InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        EditText password = input(form, R.id.password, "Password", View.AUTOFILL_HINT_PASSWORD,
                InputType.TYPE_TEXT_VARIATION_PASSWORD);
        Button submit = new Button(this);
        submit.setText("Check form");
        form.addView(submit);
        TextView status = new TextView(this);
        form.addView(status);
        submit.setOnClickListener(v -> {
            String pair = login.getText().toString() + "\n" + password.getText().toString();
            String registration = getIntent().getStringExtra("registration");
            String expected = registration == null ? getIntent().getStringExtra("expected_sha256")
                    : getSharedPreferences("registrations", MODE_PRIVATE).getString(registration, "");
            boolean valid = digest(pair).equals(expected);
            status.setText(valid ? "Login verified" : "Login not verified");
            if (valid && getIntent().getBooleanExtra("commit_login", false)) {
                getSystemService(android.view.autofill.AutofillManager.class).commit();
                finish();
            }
        });
    }

    static String digest(String value) {
        try {
            byte[] bytes = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder hash = new StringBuilder();
            for (byte b : bytes) hash.append(String.format(java.util.Locale.ROOT, "%02x", b));
            return hash.toString();
        } catch (java.security.NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }

    static EditText input(ViewGroup form, int id, String label, String hint, int variation) {
        EditText field = new EditText(form.getContext());
        field.setId(id);
        field.setHint(label);
        field.setInputType(InputType.TYPE_CLASS_TEXT | variation);
        field.setSingleLine(true);
        field.setAutofillHints(hint);
        form.addView(field);
        return field;
    }
}
