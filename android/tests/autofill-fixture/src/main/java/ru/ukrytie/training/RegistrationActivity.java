package ru.ukrytie.training;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.util.Patterns;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/** The disposable form remembers only a digest, scoped to this test run. */
public final class RegistrationActivity extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(24, 80, 24, 24);
        form.setFocusableInTouchMode(true);
        setContentView(form);
        EditText email = LoginActivity.input(row(form), R.id.username, "Email address", "emailAddress",
                InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        EditText password = LoginActivity.input(row(form), R.id.password, "New password", "newPassword",
                InputType.TYPE_TEXT_VARIATION_PASSWORD);
        EditText confirm = LoginActivity.input(row(form), R.id.confirm_password, "Confirm password", "newPassword",
                InputType.TYPE_TEXT_VARIATION_PASSWORD);
        Button submit = new Button(this);
        submit.setText("Check registration");
        form.addView(submit);
        TextView status = new TextView(this);
        form.addView(status);
        String run = getIntent().getStringExtra("registration");
        submit.setOnClickListener(v -> {
            String address = email.getText().toString();
            String secret = password.getText().toString();
            boolean valid = run != null && Patterns.EMAIL_ADDRESS.matcher(address).matches()
                    && secret.length() >= 16 && secret.contentEquals(confirm.getText());
            if (valid) {
                SharedPreferences records = getSharedPreferences("registrations", MODE_PRIVATE);
                String digest = LoginActivity.digest(address + "\n" + secret);
                String previous = records.getString(run, null);
                valid = previous == null ? records.edit().putString(run, digest).commit() : digest.equals(previous);
            }
            status.setText(valid ? "Registration verified" : "Registration not verified");
        });
    }

    private FrameLayout row(LinearLayout form) {
        FrameLayout row = new FrameLayout(this);
        form.addView(row);
        return row;
    }
}
