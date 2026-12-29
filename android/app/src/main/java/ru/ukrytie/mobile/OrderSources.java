package ru.ukrytie.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ResolveInfo;
import android.os.Build;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.ArrayAdapter;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Consent for order events is independent of mail alerts and credential autofill. */
final class OrderSources {
    private final PhoneLayout ui;
    private final Activity activity;
    private final OrderScreen.State state;
    private final Map<String, String> choices;
    private final Consumer<Consumer<OrderHistory>> change;
    private final ExecutorService queue = Executors.newSingleThreadExecutor();
    private boolean disposed, picking;
    private OrderHistory history;
    List<FillTarget> hints = Collections.emptyList();

    OrderSources(PhoneLayout ui, OrderScreen.State state, Map<String, String> choices,
                 Consumer<Consumer<OrderHistory>> change) {
        this.ui = ui;
        this.activity = ui.activity;
        this.state = state;
        this.choices = choices;
        this.change = change;
    }

    void dispose() { disposed = true; queue.shutdownNow(); }

    void draw(OrderHistory data, boolean ready, Map<String, String> apps) {
        history = data;
        ui.body.removeAllViews();
        ui.heading("Приложения");
        ui.add(ui.body, ui.text("Заказы, доставки и чеки · Только на этом телефоне", 15, PhoneLayout.MUTED, false), 6);
        if (!ready) return;
        boolean granted = OrderListener.granted(activity);
        boolean empty = data.sources.isEmpty();
        boolean running = data.enabled && granted;
        LinearLayout panel = ui.panel();
        String status = empty ? "Добавьте магазин или доставку" : running
                ? (OrderListener.connected() ? "Сбор включён" : "Ожидаем подключения Android")
                : data.enabled ? "Нет доступа к уведомлениям" : "Сбор выключен";
        ui.add(panel, ui.text(status, 18, PhoneLayout.INK, true), 0);
        ui.add(panel, ui.text(empty ? "Выберите приложение и карточку. Затем включите сбор. Доступ к паролям не изменится."
                : "Сохраняем до 300 статусов за 30 дней. Исходный текст, коды и банковские сообщения в историю не входят.",
                14, PhoneLayout.MUTED, false), 6);
        if (!empty) {
            if (!running)
                ui.add(panel, ui.button("Включить сбор", true, this::disclose), 12);
            if (data.enabled)
                ui.add(panel, ui.button("Приостановить сбор", false, () ->
                        change.accept(h -> h.collect(false, System.currentTimeMillis()))), 8);
        }
        if (granted || !empty) ui.add(panel, ui.button("Доступ в Android", false, () -> {
            if (granted) settings(); else disclose();
        }), 8);
        if (choices.isEmpty()) {
            ui.add(ui.body, ui.text("Сначала создайте активную карточку для магазина.", 15, PhoneLayout.MUTED, false), 14);
        } else {
            if (choices.containsKey(state.scope)) for (FillTarget hint : hints) {
                String pkg = hint.packageName;
                if (data.sources.containsKey(pkg)) continue;
                String name = hint.applicationLabel(activity);
                if (!OrderParser.allowedSource(pkg, name)) continue;
                LinearLayout box = ui.panel();
                ui.add(box, ui.text("Для входа в эту карточку", 14, PhoneLayout.MUTED, false), 0);
                ui.add(box, ui.text(name, 17, PhoneLayout.INK, true), 5);
                ui.add(box, ui.text(pkg, 13, PhoneLayout.MUTED, false), 3);
                ui.add(box, ui.button("Выбрать для ленты", false,
                        () -> selectCards(pkg, name, hint.fingerprint)), 10);
            }
            ui.add(ui.body, ui.button("Добавить приложение", empty, this::pick), 14);
        }
        for (OrderHistory.Source source : data.sources.values()) {
            String name = apps.getOrDefault(source.pkg, source.pkg);
            LinearLayout box = ui.panel();
            ui.add(box, ui.text(name, 17, PhoneLayout.INK, true), 0);
            if (!name.equals(source.pkg)) ui.add(box, ui.text(source.pkg, 13, PhoneLayout.MUTED, false), 3);
            List<String> labels = new ArrayList<>();
            for (String id : source.cards) {
                String choice = choices.get(id);
                labels.add(choice == null ? "Карточка недоступна" : choice.replace('\n', ' '));
            }
            ui.add(box, ui.text(String.join("\n", labels), 14, PhoneLayout.PURPLE, false), 6);
            if (source.cert.equals(FillTarget.signer(activity, source.pkg))) {
                if (!choices.isEmpty()) ui.add(box, ui.button("Изменить карточки", false,
                        () -> selectCards(source.pkg, name, source.cert)), 10);
            } else ui.add(box, ui.text("Нет приложения с этой подписью. Сбор для него остановлен.",
                    14, PhoneLayout.MUTED, false), 6);
            ui.add(box, ui.button("Отключить приложение", false, () -> unlink(source, name)), 8);
        }
        if (!data.events.isEmpty()) {
            ui.add(ui.body, ui.button("Очистить историю", false, this::clear), 16);
        }
    }

    private void disclose() {
        OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Добавлять статусы в ленту?")
                .setMessage("Android даёт широкий доступ к уведомлениям, в том числе в фоне. "
                        + "Твин проверяет выбранные приложения до разбора текста и сохраняет на телефоне только "
                        + "статус, номер заказа, сумму чека или оплаты и время. На сервер эти данные не отправляются.\n\n"
                        + "Сбор можно остановить здесь, а доступ отозвать в настройках Android.")
                .setNegativeButton("Отмена", null)
                .setPositiveButton(OrderListener.granted(activity) ? "Включить" : "Открыть настройки", (d, i) -> {
                    if (OrderListener.granted(activity)) enable();
                    else { state.requesting = true; settings(); }
                }));
    }

    private void enable() {
        state.requesting = false;
        change.accept(h -> h.collect(true, System.currentTimeMillis()));
    }

    void returned() {
        if (!state.settings || !state.requesting) return;
        state.requesting = false;
        if (OrderListener.granted(activity)) enable();
        else Toast.makeText(activity, "Нет доступа. Разрешите Твину доступ к уведомлениям в Android.",
                Toast.LENGTH_LONG).show();
    }

    private void settings() {
        if (Build.VERSION.SDK_INT >= 30) {
            Intent intent = new Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
                    .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,
                            new ComponentName(activity, OrderListener.class).flattenToString());
            try { activity.startActivity(intent); return; }
            catch (ActivityNotFoundException | SecurityException unavailable) { /* General settings below. */ }
        }
        try { activity.startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)); }
        catch (ActivityNotFoundException | SecurityException missing) {
            state.requesting = false;
            ui.error("В настройках Android найдите «Доступ к уведомлениям» и выберите Твин.");
        }
    }

    private void pick() {
        if (picking || disposed || !state.settings) return;
        picking = true;
        queue.execute(() -> {
            Map<String, String> names = new HashMap<>();
            Intent launcher = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
            for (ResolveInfo resolved : activity.getPackageManager().queryIntentActivities(launcher, 0)) {
                if (resolved.activityInfo == null || !resolved.activityInfo.enabled) continue;
                String pkg = resolved.activityInfo.packageName;
                if (activity.getPackageName().equals(pkg) || names.containsKey(pkg)) continue;
                String label = new FillTarget(pkg, "").applicationLabel(activity);
                if (OrderParser.allowedSource(pkg, label)) names.put(pkg, label);
            }
            List<String> packages = new ArrayList<>(names.keySet());
            Collections.sort(packages, (a, b) -> {
                int cmp = names.get(a).compareToIgnoreCase(names.get(b));
                return cmp == 0 ? a.compareTo(b) : cmp;
            });
            activity.runOnUiThread(() -> {
                picking = false;
                if (disposed || !state.settings || activity.isFinishing()) return;
                if (packages.isEmpty()) { ui.error("Нет доступных приложений."); return; }
                showApps(packages, names);
            });
        });
    }

    private void showApps(List<String> packages, Map<String, String> names) {
        LinearLayout box = ui.column();
        box.setFocusableInTouchMode(true);
        box.setPadding(ui.dp(20), 0, ui.dp(20), 0);
        EditText search = ui.input(box, "Поиск", "Название приложения",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        search.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        search.setImeOptions(EditorInfo.IME_ACTION_DONE | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        search.setFilters(new InputFilter[] { new InputFilter.LengthFilter(80) });
        List<String> shown = new ArrayList<>();
        ArrayAdapter<String> rows = new ArrayAdapter<>(activity, android.R.layout.simple_list_item_1);
        TextView empty = ui.text("Приложение не найдено", 15, PhoneLayout.MUTED, false);
        ui.add(box, empty, 12);
        ListView list = new ListView(activity);
        list.setAdapter(rows);
        list.setEmptyView(empty);
        list.setFilterTouchesWhenObscured(true);
        ui.add(box, list, 5);
        search.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) {
                String query = OrderParser.normalize(s.toString());
                shown.clear();
                rows.setNotifyOnChange(false);
                rows.clear();
                for (String pkg : packages) {
                    String item = names.get(pkg) + "\n" + pkg;
                    if (!OrderParser.normalize(item).contains(query)) continue;
                    shown.add(pkg);
                    rows.add(item);
                }
                rows.notifyDataSetChanged();
                list.setSelection(0);
            }
        });
        search.setText("");
        AlertDialog dialog = OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Магазин или доставка")
                .setView(box).setNegativeButton("Отмена", null));
        list.setOnItemClickListener((parent, view, index, id) -> {
            if (disposed || index < 0 || index >= shown.size()) return;
            String pkg = shown.get(index);
            dialog.dismiss();
            String cert = FillTarget.signer(activity, pkg);
            if (cert == null) { ui.error("Не удалось проверить подпись."); return; }
            selectCards(pkg, names.get(pkg), cert);
        });
    }

    private void selectCards(String pkg, String name, String cert) {
        OrderHistory.Source previous = history.sources.get(pkg);
        List<String> ids = new ArrayList<>(choices.keySet());
        Set<String> selected = new LinkedHashSet<>();
        if (previous != null && previous.cert.equals(cert)) {
            selected.addAll(previous.cards);
            selected.retainAll(ids);
        }
        if (ids.contains(state.scope)) selected.add(state.scope);
        if (ids.size() == 1) selected.add(ids.get(0));
        boolean[] checked = new boolean[ids.size()];
        for (int i = 0; i < checked.length; i++) checked[i] = selected.contains(ids.get(i));
        AlertDialog prompt = OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Карточки · " + name)
                .setMultiChoiceItems(choices.values().toArray(new String[0]), checked, (d, index, enabled) -> {
                    if (enabled) selected.add(ids.get(index)); else selected.remove(ids.get(index));
                    ((AlertDialog) d).getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(!selected.isEmpty());
                }).setNegativeButton("Отмена", null).setPositiveButton("Далее", (d, i) -> {
                    if (!selected.isEmpty()) confirm(pkg, name, cert, new ArrayList<>(selected), previous);
                }));
        prompt.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(!selected.isEmpty());
    }

    private void confirm(String pkg, String name, String cert, List<String> selected, OrderHistory.Source previous) {
        StringBuilder text = new StringBuilder(pkg);
        for (String id : selected) text.append("\n\n").append(choices.get(id));
        if (selected.size() > 1)
            text.append("\n\nДля неизвестного заказа Твин предложит выбрать карточку в общей ленте.");
        if (previous != null && (!previous.cert.equals(cert) || !selected.containsAll(previous.cards)))
            text.append("\n\nСтатусы удалённых привязок и спорные события этого приложения будут удалены с телефона.");
        text.append(history.enabled ? "\n\nБудут добавляться новые статусы заказов." : "\n\nЧтобы получать статусы, включите сбор.");
        OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Подключить " + name + "?")
                .setMessage(text).setNegativeButton("Отмена", null)
                .setPositiveButton("Сохранить", (d, i) -> {
                    if (!cert.equals(FillTarget.signer(activity, pkg)) || !choices.keySet().containsAll(selected)) {
                        ui.error("Приложение или карточки изменились. Выберите ещё раз.");
                        return;
                    }
                    change.accept(h -> h.link(new OrderHistory.Source(pkg, cert, selected, System.currentTimeMillis())));
                }));
    }

    private void unlink(OrderHistory.Source source, String name) {
        OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Отключить " + name + "?")
                .setMessage("Статусы этого приложения будут удалены на телефоне. Письма и данные для входа останутся.")
                .setNegativeButton("Отмена", null)
                .setPositiveButton("Отключить", (d, i) -> change.accept(h -> h.unlink(source.pkg))));
    }

    private void clear() {
        OrderScreen.dialog(new AlertDialog.Builder(activity).setTitle("Очистить историю приложений?")
                .setMessage("С телефона будут удалены статусы заказов и чеки этого аккаунта. Подключения и письма сохранятся.")
                .setNegativeButton("Отмена", null).setPositiveButton("Очистить", (d, i) ->
                        change.accept(h -> h.events.clear())));
    }
}
