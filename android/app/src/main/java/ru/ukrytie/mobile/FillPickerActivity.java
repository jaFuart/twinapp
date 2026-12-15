package ru.ukrytie.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

public final class FillPickerActivity extends FormFillActivity {
    @Override boolean handlesRegistration() { return false; }

    @Override void showOptions() {
        screen("Выберите карточку");
        request(() -> api.autofillList(target), page -> {
            if (!unlocked(page)) return;
            JSONArray items = page.optJSONArray("items");
            if (items == null || items.length() == 0) {
                note(ticket.form.webHost == null
                        ? "Для этого приложения нет карточек. Откройте карточку в Укрытии и выберите «Приложения для входа»."
                        : "Для этого адреса сайта нет активной карточки с логином и паролем.");
                if (ticket.form.webHost == null) button("Открыть Укрытие", false, this::openApp);
                button("Закрыть", false, this::finish);
                return;
            }
            for (int i = 0; i < items.length(); i++) {
                JSONObject item = items.optJSONObject(i);
                if (item == null) continue;
                String label = item.optString("label"), login = item.optString("login"), id = item.optString("id");
                button(label + "\n" + login, false, () -> fill(id, label));
            }
            button("Отмена", false, this::finish);
        }, this::vaultError);
    }

    private void fill(String id, String label) {
        if (FillAccount.current(this) != api || !validRequest()) { finish(); return; }
        request(() -> api.autofillFill(target, id), pair -> {
            if (FillAccount.current(this) != api || !validRequest()) { finish(); return; }
            returnDataset(label, pair.optString("login"), pair.optString("password"));
        }, this::vaultError);
    }
}
