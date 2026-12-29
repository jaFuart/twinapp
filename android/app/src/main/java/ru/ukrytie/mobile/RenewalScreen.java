package ru.ukrytie.mobile;

import android.Manifest;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.InputMethodManager;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.YearMonth;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.function.BiConsumer;
import java.util.function.Consumer;

final class RenewalScreen {
    static final int PERMISSION = 74;

    static final class State {
        final Handler main = new Handler(Looper.getMainLooper());
        final Map<String, String> masks = new LinkedHashMap<>();
        List<Renewal> rows;
        YearMonth month = YearMonth.now();
        LocalDate date = LocalDate.now();
        int limit = 12;
        boolean all, busy, permissionPending;
        long synced;
        int scroll;
        String error = "";
        RenewalEditor.Draft draft;
        RenewalScreen owner;
        Consumer<RenewalScreen> deferred;

        String rememberMask(JSONObject card) {
            if (card == null) return "";
            String id = card.optString("id", "");
            JSONObject org = card.optJSONObject("organizer");
            JSONObject email = card.optJSONObject("email_alias");
            if (!Renewal.validId(id) || email == null || email.isNull("address")
                    || (org != null && !"active".equals(org.optString("folder", "active")))) return "";
            String address = email.optString("address", "");
            if (address.isEmpty()) return "";
            String name = card.isNull("label") ? "" : card.optString("label", "");
            masks.put(id, name.isEmpty() ? address : name + " · " + address);
            return id;
        }
    }

    private final PhoneLayout ui;
    private final State state;
    private final ApiClient api;
    private final ExecutorService queue;
    private final Consumer<ApiClient.ApiException> failed;
    private RenewalEditor editor;

    RenewalScreen(PhoneLayout ui, State state, ApiClient api, ExecutorService queue,
                  Consumer<ApiClient.ApiException> failed) {
        this.ui = ui;
        this.state = state;
        this.api = api;
        this.queue = queue;
        this.failed = failed;
        state.owner = this;
        render(false);
        if (state.deferred != null) {
            Consumer<RenewalScreen> deferred = state.deferred;
            state.deferred = null;
            state.main.post(() -> deliver(state, deferred));
        } else if (state.rows == null && !state.busy && state.error.isEmpty()) refresh();
    }

    void dispose() {
        if (state.owner == this) {
            state.scroll = ui.scroll.getScrollY();
            state.owner = null;
        }
    }

    void resumed() {
        if (state.busy || state.draft != null || state.rows == null || state.permissionPending) return;
        if (SystemClock.elapsedRealtime() - state.synced >= 30_000 || !state.date.equals(LocalDate.now())) refresh();
        else render(false);
    }

    private void hideKeyboard() {
        ui.activity.getSystemService(InputMethodManager.class)
                .hideSoftInputFromWindow(ui.body.getWindowToken(), 0);
    }

    void render(boolean top) {
        if (state.owner != this) return;
        int offset = top ? 0 : Math.max(state.scroll, ui.scroll.getScrollY());
        state.scroll = 0;
        ui.body.removeAllViews();
        editor = null;
        if (state.draft == null) new RenewalOverview(ui, state, this).draw();
        else {
            editor = new RenewalEditor(ui, state.draft, this);
            editor.draw();
        }
        ui.error(state.error);
        progress();
        ui.scroll.post(() -> ui.scroll.scrollTo(0, offset));
    }

    private void progress() {
        ui.progress.setVisibility(state.busy ? View.VISIBLE : View.INVISIBLE);
        if (state.busy) freeze(ui.body);
    }

    private static void freeze(View view) {
        if (view.isClickable() || view.isFocusable()) view.setEnabled(false);
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup)view;
            for (int i = 0; i < group.getChildCount(); i++) freeze(group.getChildAt(i));
        }
    }

    private interface Request<T> { T run(ApiClient client) throws ApiClient.ApiException; }

    private static void deliver(State state, Consumer<RenewalScreen> done) {
        if (state.owner == null) state.deferred = done;
        else done.accept(state.owner);
    }

    private <T> void request(Request<T> request, BiConsumer<RenewalScreen, T> done) {
        if (state.busy || state.owner != this) return;
        state.busy = true;
        state.error = "";
        ui.error("");
        progress();
        State current = state;
        ApiClient client = api;
        queue.execute(() -> {
            try {
                T data = request.run(client);
                current.main.post(() -> deliver(current, s -> {
                    current.busy = false;
                    done.accept(s, data);
                }));
            } catch (ApiClient.ApiException error) {
                current.main.post(() -> deliver(current, s -> s.error(error)));
            }
        });
    }

    private void error(ApiClient.ApiException error) {
        state.busy = false;
        if (!api.hasSession()) {
            failed.accept(error);
            return;
        }
        state.error = error.getMessage();
        render(true);
        if (state.draft != null && ("VERSION_CONFLICT".equals(error.code)
                || "IDEMPOTENCY_CONFLICT".equals(error.code) || error.status == 404)) {
            new AlertDialog.Builder(ui.activity).setTitle("Календарь изменился")
                    .setMessage(state.error + " Загрузить текущие записи и закрыть эту форму?")
                    .setPositiveButton("Загрузить", (d, which) -> { state.draft = null; refresh(); })
                    .setNegativeButton("Остаться", null).show();
        }
    }

    void refresh() {
        request(ApiClient::renewals, (screen, items) -> {
            screen.state.rows = items;
            LocalDate today = LocalDate.now();
            if (YearMonth.from(screen.state.date).equals(screen.state.month))
                screen.state.month = YearMonth.from(today);
            screen.state.date = today;
            screen.state.synced = SystemClock.elapsedRealtime();
            screen.render(false);
            if (RenewalAlerts.enabled(screen.ui.activity)) screen.updateAlarms(false);
        });
    }

    boolean editing() { return state.draft != null; }

    boolean back() {
        if (state.draft == null) return false;
        if (state.busy) return true;
        if (!state.draft.changed()) cancel();
        else new AlertDialog.Builder(ui.activity).setTitle("Закрыть без сохранения?")
                .setMessage("Изменения в этой форме будут потеряны.")
                .setPositiveButton("Закрыть", (d, which) -> cancel()).setNegativeButton("Остаться", null).show();
        return true;
    }

    private void cancel() {
        hideKeyboard();
        state.draft = null;
        state.error = "";
        render(true);
    }

    void edit(Renewal row) {
        if (state.busy || state.draft != null) return;
        state.draft = new RenewalEditor.Draft(row);
        state.error = "";
        render(true);
    }

    void save(Renewal row, String key) {
        hideKeyboard();
        request(client -> client.saveRenewal(row, key), (screen, saved) -> screen.changed(saved, false));
    }

    void remove(Renewal row) {
        hideKeyboard();
        request(client -> { client.removeRenewal(row); return row; }, (screen, removed) -> screen.changed(removed, true));
    }

    private void changed(Renewal row, boolean deleted) {
        state.rows.removeIf(r -> r.id.equals(row.id));
        if (!deleted) {
            state.rows.add(row);
            LocalDate next = row.next(LocalDate.now());
            if (next == null || next.getYear() > 2199) state.all = true;
            else if (!state.all) state.month = YearMonth.from(next);
        }
        state.draft = null;
        state.limit = 12;
        render(true);
        Toast.makeText(ui.activity, deleted ? "Запись удалена" : "Подписка сохранена", Toast.LENGTH_SHORT).show();
        if (RenewalAlerts.enabled(ui.activity)) updateAlarms(false);
    }

    String maskLabel(String id) {
        if (id.isEmpty()) return "Привязать маску";
        String label = state.masks.get(id);
        return label == null ? "Маска привязана · изменить" : label;
    }

    void pickMask() {
        hideKeyboard();
        loadMasks(null);
    }

    private void loadMasks(String cursor) {
        request(client -> client.cards(cursor), (screen, page) -> {
            screen.render(false);
            screen.maskDialog(page);
        });
    }

    private void maskDialog(JSONObject page) {
        ArrayList<String> ids = new ArrayList<>();
        ArrayList<String> labels = new ArrayList<>();
        ids.add("");
        labels.add("Без маски");
        JSONArray cards = page.optJSONArray("items");
        for (int i = 0; cards != null && i < cards.length(); i++) {
            String id = state.rememberMask(cards.optJSONObject(i));
            if (id.isEmpty()) continue;
            ids.add(id);
            labels.add(state.masks.get(id));
        }
        String next = page.isNull("next_cursor") ? "" : page.optString("next_cursor", "");
        if (!next.isEmpty()) labels.add("Следующие маски");
        String title = labels.size() == 1 ? "Нет доступных масок" : "Маска подписки";
        new AlertDialog.Builder(ui.activity).setTitle(title)
                .setSingleChoiceItems(labels.toArray(new String[0]), ids.indexOf(state.draft.identity), (d, which) -> {
                    d.dismiss();
                    if (which == ids.size()) loadMasks(next);
                    else {
                        state.draft.identity = ids.get(which);
                        editor.showMask();
                    }
                }).setNegativeButton("Отмена", null).show();
    }

    void toggle() {
        if (state.busy || state.permissionPending) return;
        if (RenewalAlerts.enabled(ui.activity)) {
            RenewalAlerts.disable(ui.activity);
            render(false);
            return;
        }
        RenewalAlerts.channel(ui.activity);
        if (Build.VERSION.SDK_INT >= 33 && ui.activity.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            state.permissionPending = true;
            ui.activity.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, PERMISSION);
        } else enable();
    }

    void permission() {
        if (!state.permissionPending) return;
        state.permissionPending = false;
        enable();
    }

    private void enable() {
        if (RenewalAlerts.canShow(ui.activity)) updateAlarms(true);
        else new AlertDialog.Builder(ui.activity).setTitle("Показ уведомлений отключён")
                .setMessage("Разрешите уведомления Твина и канал «Подписки» в настройках Android. Затем включите напоминания ещё раз.")
                .setPositiveButton("Настройки Android", (d, which) -> settings())
                .setNegativeButton("Позже", null).show();
    }

    void settings() {
        boolean app = !ui.activity.getSystemService(android.app.NotificationManager.class).areNotificationsEnabled();
        Intent intent = new Intent(app ? Settings.ACTION_APP_NOTIFICATION_SETTINGS : Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, ui.activity.getPackageName());
        if (!app) intent.putExtra(Settings.EXTRA_CHANNEL_ID, RenewalAlerts.CHANNEL);
        try { ui.activity.startActivity(intent); }
        catch (android.content.ActivityNotFoundException e) {
            Toast.makeText(ui.activity, "Откройте настройки уведомлений Твина в Android.", Toast.LENGTH_LONG).show();
        }
    }

    private void updateAlarms(boolean enable) {
        State current = state;
        if (enable) {
            current.busy = true;
            progress();
        }
        RenewalAlerts.update(ui.activity, api, current.rows, enable, ok -> {
            if (enable) deliver(current, s -> {
                current.busy = false;
                current.error = ok ? "" : "Не удалось включить напоминания. Проверьте настройки уведомлений.";
                s.render(!ok);
            });
            else if (!ok && current.owner != null && !RenewalAlerts.enabled(current.owner.ui.activity)) {
                current.error = "Напоминания выключены. Проверьте разрешение на уведомления.";
                current.owner.ui.error(current.error);
            }
        });
    }
}
