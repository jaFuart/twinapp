package ru.ukrytie.mobile;

import android.graphics.Typeface;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

import org.json.JSONObject;

public final class RegistrationActivity extends FormFillActivity {
    private String generated;
    private boolean symbols = true, reveal;
    private int length;

    @Override boolean handlesRegistration() { return true; }

    @Override void showOptions() {
        screen("Регистрация");
        generated = null;
        reveal = false;
        FillForm form = ticket.form;
        if (form.minAddressLength > form.maxAddressLength || form.maxAddressLength < 3) {
            note("Ограничения длины поля логина не позволяют подставить почтовый адрес.");
            button("Закрыть", false, this::finish);
            return;
        }
        if (form.unsupportedPattern) {
            note("В форме задан собственный шаблон пароля. Укрытие не может проверить его на телефоне.");
            button("Закрыть", false, this::finish);
            return;
        }
        request(() -> api.autofillRegistrationStatus(target), plan -> {
            if (!unlocked(plan)) return;
            String state = plan.optString("state");
            if ("unavailable".equals(state)) {
                note(unavailable(plan.optString("reason")));
            } else if (("empty".equals(state) || "saved".equals(state)) && !acceptsAddress(plan.optString("address"))) {
                note("Адрес карточки не подходит по длине для поля логина.");
            } else if ("saved".equals(state)) {
                note(plan.optString("address"));
                note("Для этого адреса уже сохранён пароль. Укрытие подставит его в оба поля.");
                button("Заполнить из карточки", true, () -> reuse(plan));
            } else if (form.minimumLength > form.maximumLength) {
                note("Оба поля должны принимать один пароль длиной от 16 до 64 символов. У этой формы другие ограничения.");
            } else {
                note("empty".equals(state) ? "Адрес карточки · " + plan.optString("address")
                        : "Укрытие создаст адрес и сохранит его вместе с паролем в одной карточке.");
                length = Math.max(form.minimumLength, Math.min(form.maximumLength, length == 0 ? 24 : length));
                generator(form);
                button("Сохранить и заполнить", true, () -> register(plan));
            }
            button("Отмена", false, this::finish);
        }, this::vaultError);
    }

    private void generator(FillForm form) {
        LinearLayout panel = ui.panel();
        TextView count = ui.text("", 15, PhoneLayout.INK, true);
        ui.add(panel, count, 0);
        SeekBar slider = new SeekBar(this);
        slider.setContentDescription("Длина пароля");
        slider.setMax(form.maximumLength - form.minimumLength);
        slider.setProgress(length - form.minimumLength);
        if (form.maximumLength > form.minimumLength) ui.add(panel, slider, 6);
        CheckBox specials = new CheckBox(this);
        specials.setText("Использовать спецсимволы");
        specials.setChecked(symbols);
        ui.add(panel, specials, 6);
        CheckBox show = new CheckBox(this);
        show.setText("Показать пароль");
        ui.add(panel, show, 0);
        TextView preview = ui.text("", 16, PhoneLayout.INK, false);
        preview.setTypeface(Typeface.MONOSPACE);
        preview.setSaveEnabled(false);
        ui.add(panel, preview, 6);
        Runnable display = () -> preview.setText(reveal ? generated : "••••••••••••");
        Runnable generate = () -> {
            generated = RegistrationPassword.generate(length, symbols);
            count.setText("Длина пароля · " + length);
            display.run();
        };
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
                if (fromUser) { length = form.minimumLength + progress; generate.run(); }
            }
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
        });
        specials.setOnCheckedChangeListener((box, checked) -> { symbols = checked; generate.run(); });
        show.setOnCheckedChangeListener((box, checked) -> { reveal = checked; display.run(); });
        generate.run();
        button("Другой вариант", false, generate);
    }

    private boolean authorized(ApiClient account) { return validRequest() && account == FillAccount.current(this); }

    private boolean acceptsAddress(String address) {
        return address.length() >= ticket.form.minAddressLength && address.length() <= ticket.form.maxAddressLength;
    }

    private void register(JSONObject plan) {
        ApiClient account = api;
        String password = generated, expectedId = plan.optString("id", null);
        String appLabel = ticket.form.webHost == null ? ticket.form.target.applicationLabel(this) : null;
        generated = null;
        screen("Сохранение карточки");
        request(() -> {
            if (!authorized(account)) throw expired();
            return account.autofillRegister(target, password, expectedId, plan.optInt("version"), appLabel,
                    ticket.form.minAddressLength, ticket.form.maxAddressLength);
        }, result -> {
            String address = result.optString("address");
            if (!acceptsAddress(address) || (expectedId != null
                    && (!expectedId.equals(result.optString("id")) || !address.equals(plan.optString("address"))))) {
                changed();
                return;
            }
            returnDataset("Регистрация", address, password);
        }, this::vaultError);
    }

    private void reuse(JSONObject plan) {
        ApiClient account = api;
        String id = plan.optString("id"), address = plan.optString("address");
        request(() -> {
            if (!authorized(account)) throw expired();
            JSONObject fresh = account.autofillRegistrationStatus(target);
            if (!"saved".equals(fresh.optString("state")) || !id.equals(fresh.optString("id"))
                    || !address.equals(fresh.optString("address"))) throw stale();
            if (!authorized(account)) throw expired();
            return account.autofillFill(target, id);
        }, pair -> {
            String password = pair.optString("password");
            if (!address.equals(pair.optString("login")) || !address.equals(pair.optString("address"))) { changed(); return; }
            if (password.length() < ticket.form.formMinimum || password.length() > ticket.form.formMaximum) {
                screen("Регистрация");
                note("Длина сохранённого пароля не подходит для этой формы.");
                button("Закрыть", false, this::finish);
                return;
            }
            returnDataset("Регистрация", address, password);
        }, this::vaultError);
    }

    private static String unavailable(String reason) {
        switch (reason) {
            case "ambiguous": return "Для этой регистрации подходят несколько карточек. Проверьте привязки в Укрытии.";
            case "inactive": return "Адрес карточки отключён или удалён.";
            case "different_login": return "В карточке этого адреса сохранён другой логин.";
            case "quota": return "В вашем тарифе закончились свободные места для нового адреса.";
            default: return "Сейчас для этой формы нельзя создать адрес.";
        }
    }

    private static ApiClient.ApiException stale() {
        return new ApiClient.ApiException(409, "REGISTRATION_CHANGED", "Карточка изменилась. Проверьте её ещё раз.");
    }
    private static ApiClient.ApiException expired() {
        return new ApiClient.ApiException(0, "FORM_EXPIRED", "Откройте форму регистрации ещё раз.");
    }
    private void changed() { vaultError(stale()); }
    @Override protected void onDestroy() { generated = null; super.onDestroy(); }
}
