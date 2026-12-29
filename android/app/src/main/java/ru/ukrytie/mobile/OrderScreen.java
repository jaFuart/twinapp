package ru.ukrytie.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.DateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.function.Consumer;

/** Renders the shared timeline and a card's filtered timeline using the existing native controls. */
final class OrderScreen {
    static final class State {
        final String scope;
        OrderFeed.Filter filter = OrderFeed.Filter.ALL;
        String query = "";
        int limit = 25;
        int scroll;
        boolean settings, requesting;

        State(String scope) { this.scope = scope; }
    }

    private final PhoneLayout ui;
    private final Activity activity;
    private final ApiClient api;
    private final ExecutorService queue;
    private final State state;
    private final Consumer<OrderFeed.Letter> openLetter;
    private final Consumer<ApiClient.ApiException> expired;
    private final Map<String, String> labels = new LinkedHashMap<>();
    private final Map<String, String> choices = new LinkedHashMap<>();
    private final Map<String, String> apps = new LinkedHashMap<>();
    private final Map<String, OrderFeed.Letter> mail = new LinkedHashMap<>();
    private final Runnable observer = this::local;
    private final OrderSources sources;
    private OrderHistory history = new OrderHistory();
    private List<OrderFeed.Row> rows = new ArrayList<>();
    private LinearLayout results;
    private Button filters, clear, settings;
    private EditText search;
    private TextView status;
    private String cursor = "", connectionError = "";
    private volatile boolean disposed;
    private boolean loading, storageError, ready, requestedHints;

    OrderScreen(PhoneLayout ui, State state, ApiClient api, ExecutorService queue, Map<String, JSONObject> known,
                Consumer<OrderFeed.Letter> openLetter, Consumer<ApiClient.ApiException> expired) {
        this.ui = ui;
        this.activity = ui.activity;
        this.state = state;
        this.api = api;
        this.queue = queue;
        this.openLetter = openLetter;
        this.expired = expired;
        this.sources = new OrderSources(ui, state, choices, this::change);
        cards(known.values());
        OrderStore.observe(observer);
        draw();
        local();
        refresh(false);
    }

    private boolean active() {
        return !disposed && !activity.isFinishing() && !activity.isDestroyed() && OrderStore.belongs(activity, api);
    }

    void dispose() {
        if (!disposed && !state.settings) state.scroll = ui.scroll.getScrollY();
        disposed = true;
        OrderStore.removeObserver(observer);
        sources.dispose();
    }

    void resumed() {
        if (!active()) return;
        sources.returned();
        local();
    }

    boolean back() {
        if (!state.settings) return false;
        state.settings = false;
        state.requesting = false;
        draw();
        return true;
    }

    private void local() {
        if (active()) OrderStore.update(activity, api, null, this::loaded);
    }

    private void change(Consumer<OrderHistory> edit) {
        if (active()) OrderStore.update(activity, api, edit, this::loaded);
    }

    private void loaded(OrderHistory data) {
        if (!active()) return;
        ready = true;
        storageError = data == null;
        if (data != null) {
            history = data;
            for (OrderHistory.Source app : history.sources.values()) {
                if (!apps.containsKey(app.pkg)) {
                    String name = new FillTarget(app.pkg, app.cert).applicationLabel(activity);
                    apps.put(app.pkg, name == null ? app.pkg : name);
                }
            }
        }
        render();
    }

    private void cards(Iterable<JSONObject> items) {
        labels.clear();
        choices.clear();
        for (JSONObject card : items) {
            JSONObject org = card.optJSONObject("organizer");
            if (org != null && !"active".equals(org.optString("folder", "active"))) continue;
            String id = card.optString("id");
            if (id.isEmpty()) continue;
            String label = card.optString("label", "Карточка");
            JSONObject email = card.optJSONObject("email_alias");
            String alias = email == null ? "" : email.optString("address", "");
            labels.put(id, label);
            choices.put(id, alias.isEmpty() ? label : label + "\n" + alias);
        }
    }

    private List<JSONObject> fetchCards() throws ApiClient.ApiException {
        List<JSONObject> cards = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        String token = "";
        do {
            JSONObject page = api.cards(token);
            JSONArray data = page.optJSONArray("items");
            if (data == null) throw new ApiClient.ApiException(0, "CARDS", "Не удалось обновить карточки.");
            for (int i = 0; i < data.length(); i++) {
                JSONObject item = data.optJSONObject(i);
                if (item != null) cards.add(item);
            }
            token = page.isNull("next_cursor") ? "" : page.optString("next_cursor");
            if (!token.isEmpty() && !seen.add(token)) throw new ApiClient.ApiException(0, "CURSOR", "Не удалось обновить карточки.");
        } while (!disposed && !token.isEmpty());
        return cards;
    }

    private void refresh(boolean append) {
        if (loading || !active()) return;
        loading = true;
        ui.progress.setVisibility(View.VISIBLE);
        String token = append ? cursor : "";
        queue.execute(() -> {
            try {
                if (disposed) return;
                List<JSONObject> all = append ? null : fetchCards();
                if (disposed) return;
                JSONObject page = api.inbox(state.scope.isEmpty() ? null : state.scope, token);
                List<OrderFeed.Letter> letters = new ArrayList<>();
                JSONArray data = page.optJSONArray("items");
                for (int i = 0; data != null && i < data.length(); i++) {
                    JSONObject item = data.optJSONObject(i);
                    if (item == null) continue;
                    String subject = item.optString("subject", "");
                    letters.add(new OrderFeed.Letter(item.optString("id"), item.optString("identity_id"),
                            subject.isEmpty() ? "Без темы" : subject, item.optString("sender", ""),
                            item.optBoolean("read"), item.optLong("created_at") * 1000L));
                }
                activity.runOnUiThread(() -> {
                    if (!active()) return;
                    loading = false;
                    connectionError = "";
                    ui.progress.setVisibility(View.INVISIBLE);
                    if (all != null) {
                        cards(all);
                        mail.clear();
                    }
                    for (OrderFeed.Letter letter : letters) mail.put(letter.id, letter);
                    cursor = page.isNull("next_cursor") ? "" : page.optString("next_cursor");
                    if (append) state.limit += 25;
                    render();
                });
            } catch (ApiClient.ApiException failure) {
                activity.runOnUiThread(() -> {
                    if (disposed) return;
                    loading = false;
                    ui.progress.setVisibility(View.INVISIBLE);
                    if (!api.hasSession()) { expired.accept(failure); return; }
                    connectionError = "Не удалось обновить письма. " + failure.getMessage();
                    render();
                });
            }
        });
    }

    private void hideKeyboard() {
        InputMethodManager keyboard = activity.getSystemService(InputMethodManager.class);
        if (keyboard != null && search != null) keyboard.hideSoftInputFromWindow(search.getWindowToken(), 0);
        ui.body.requestFocus();
    }

    // This existing per-card endpoint only receives the card ID. The list of apps on the phone stays local.
    private void suggestSignInApps() {
        if (state.scope.isEmpty() || requestedHints || ServerConnection.USB_ORIGIN.equals(api.server.origin)) return;
        requestedHints = true;
        queue.execute(() -> {
            try {
                if (disposed) return;
                JSONArray bindings = api.autofillBindings(state.scope).optJSONArray("items");
                List<FillTarget> installed = new ArrayList<>();
                for (int i = 0; bindings != null && i < bindings.length(); i++) {
                    JSONObject binding = bindings.optJSONObject(i);
                    if (binding == null) continue;
                    String pkg = binding.optString("package_name"), cert = binding.optString("cert_sha256");
                    if (pkg.isEmpty() || pkg.equals(activity.getPackageName()) || cert.length() != 64) continue;
                    if (cert.equals(FillTarget.signer(activity, pkg))) installed.add(new FillTarget(pkg, cert));
                }
                activity.runOnUiThread(() -> {
                    if (!active()) return;
                    sources.hints = installed;
                    if (state.settings && !installed.isEmpty()) render();
                });
            } catch (ApiClient.ApiException failure) {
                // Skip optional hints when offline or when the vault would require fresh authorization.
                activity.runOnUiThread(() -> {
                    if (!disposed && !api.hasSession()) expired.accept(failure);
                });
            }
        });
    }

    private void draw() {
        ui.body.removeAllViews();
        ui.body.setFocusableInTouchMode(true);
        if (state.settings) {
            ui.scroll.scrollTo(0, 0);
            render();
            suggestSignInApps();
            return;
        }
        ui.heading(state.scope.isEmpty() ? "Лента" : "Лента карточки");
        status = ui.text("", 14, PhoneLayout.MUTED, false);
        ui.add(ui.body, status, 5);
        settings = ui.button("Приложения", false, () -> {
            hideKeyboard();
            state.scroll = ui.scroll.getScrollY();
            state.settings = true;
            draw();
        });
        ui.pairedButtons(settings, ui.button("Обновить", false, () -> refresh(false)), 14, 1.4f);
        search = ui.input(ui.body, "Поиск", "Магазин, номер заказа или тема", InputType.TYPE_CLASS_TEXT
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        search.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        search.setFilters(new InputFilter[] { new InputFilter.LengthFilter(120) });
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        search.setText(state.query);
        search.setSelection(state.query.length());
        search.setOnEditorActionListener((v, action, event) -> { hideKeyboard(); return true; });
        search.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) {
                state.query = s.toString();
                state.limit = 25;
                list();
            }
        });
        filters = ui.button("", false, this::filters);
        clear = ui.button("Сбросить", false, () -> {
            state.filter = OrderFeed.Filter.ALL;
            search.setText("");
            hideKeyboard();
        });
        ui.pairedButtons(filters, clear, 10, 1.65f);
        results = ui.column();
        ui.add(ui.body, results, 5);
        render();
    }

    private void errors() {
        ui.error(storageError ? "Не удалось открыть историю на телефоне. Повторите попытку или сбросьте локальные данные." : connectionError);
    }

    private void render() {
        if (state.settings) {
            sources.draw(history, ready && !storageError, apps);
            if (storageError) ui.add(ui.body, ui.button("Сбросить локальные данные", false, () ->
                    dialog(new AlertDialog.Builder(activity).setTitle("Сбросить ленту приложений?")
                            .setMessage("Будут удалены подключения и локальные статусы этого аккаунта. Письма останутся.")
                            .setNegativeButton("Отмена", null).setPositiveButton("Сбросить", (d, w) ->
                                    OrderStore.reset(activity, api, this::local)))), 12);
            errors();
            return;
        }
        errors();
        String heading = state.scope.isEmpty() ? "Все карточки" : labels.getOrDefault(state.scope, "Карточка недоступна");
        status.setText(activity.getString(R.string.order_feed_state, heading,
                history.sources.isEmpty() ? "Письма и заказы"
                : !history.enabled || !OrderListener.granted(activity) ? "Сбор остановлен"
                : OrderListener.connected() ? "Сбор включён" : "Ожидаем подключения Android"));
        settings.setText(history.sources.isEmpty() ? "Приложения"
                : activity.getString(R.string.order_sources_count, history.sources.size()));
        rows = OrderFeed.build(history, new ArrayList<>(mail.values()), labels, apps, state.scope);
        list();
        if (state.scroll > 0 && !loading && ready) {
            int y = state.scroll;
            state.scroll = 0;
            ui.scroll.post(() -> ui.scroll.scrollTo(0, y));
        }
    }

    private void filters() {
        hideKeyboard();
        OrderFeed.Filter[] options = OrderFeed.Filter.values();
        List<OrderFeed.Filter> visible = new ArrayList<>();
        List<String> names = new ArrayList<>();
        for (OrderFeed.Filter option : options) {
            if (option == OrderFeed.Filter.UNASSIGNED && !state.scope.isEmpty()) continue;
            visible.add(option);
            names.add(option.label + " · " + OrderFeed.filter(rows, option, state.query).size());
        }
        dialog(new AlertDialog.Builder(activity).setTitle("Показать в ленте")
                .setSingleChoiceItems(names.toArray(new String[0]), visible.indexOf(state.filter), (d, i) -> {
                    d.dismiss();
                    state.filter = visible.get(i);
                    state.limit = 25;
                    list();
                }).setNegativeButton("Отмена", null));
    }

    private void list() {
        if (state.settings || results == null) return;
        filters.setText(activity.getString(R.string.order_filter, state.filter.label));
        clear.setVisibility(state.query.isEmpty() && state.filter == OrderFeed.Filter.ALL ? View.GONE : View.VISIBLE);
        results.removeAllViews();
        List<OrderFeed.Row> matches = OrderFeed.filter(rows, state.filter, state.query);
        if (!matches.isEmpty()) {
            ui.add(results, ui.text("Найдено · " + matches.size(), 14, PhoneLayout.MUTED, false), 8);
        } else if (ready && !loading) {
            boolean filtered = !state.query.isEmpty() || state.filter != OrderFeed.Filter.ALL;
            ui.add(results, ui.text(filtered ? "Совпадений нет" : "Пока нет событий", 18, PhoneLayout.INK, true), 18);
            ui.add(results, ui.text(filtered ? "Измените запрос или выберите другой фильтр."
                    : "Письма появятся здесь. В разделе «Приложения» можно добавить статусы заказов, доставок и чеки.",
                    15, PhoneLayout.MUTED, false), 6);
        }
        DateFormat date = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT);
        for (int i = 0; i < Math.min(matches.size(), state.limit); i++) {
            OrderFeed.Row row = matches.get(i);
            String via = row.event == null ? "Письмо" : row.app + (row.mail == null ? "" : " + письмо");
            String detail = row.label + (row.amount().isEmpty() ? "" : " · " + row.amount());
            if (row.event == null && !row.mail.sender.isEmpty()) detail += " · " + row.mail.sender;
            String meta = (row.unread() ? "Новое · " : "") + via + " · " + date.format(new Date(row.when));
            ui.item(results, row.title(), detail, meta, row.unread(), () -> open(row));
        }
        if (matches.size() > state.limit)
            ui.add(results, ui.button("Показать ещё", false, () -> { state.limit += 25; list(); }), 10);
        else if (!cursor.isEmpty())
            ui.add(results, ui.button(loading ? "Загрузка…" : "Загрузить ещё письма", false, () -> refresh(true)), 10);
        if (!history.sources.isEmpty()) ui.add(results, ui.text("Статусы из приложений видны только на этом телефоне.",
                13, PhoneLayout.MUTED, false), 16);
    }

    private void open(OrderFeed.Row row) {
        if (!active()) return;
        hideKeyboard();
        if (row.event == null) { openLetter.accept(row.mail); return; }
        OrderHistory.Event event = row.event;
        OrderHistory.Source source = history.sources.get(event.pkg);
        if (source == null) return;
        List<String> options = new ArrayList<>();
        List<Runnable> actions = new ArrayList<>();
        if (source.cards.size() > 1) {
            options.add(row.card.isEmpty() ? "Выбрать карточку" : "Изменить карточку");
            actions.add(() -> assign(source, event));
        }
        if (row.mail != null) {
            options.add("Открыть письмо");
            actions.add(() -> openLetter.accept(row.mail));
        }
        options.add("Открыть приложение");
        actions.add(() -> openSource(source));
        String title = row.title() + (row.amount().isEmpty() ? "" : " · " + row.amount());
        String stamp = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(new Date(event.when));
        dialog(new AlertDialog.Builder(activity).setTitle(title + "\n" + row.label + "\n" + row.app + " · " + stamp)
                .setItems(options.toArray(new String[0]), (d, index) -> { if (active()) actions.get(index).run(); })
                .setNegativeButton("Закрыть", null));
        if (!event.read) change(h -> h.markRead(event.id));
    }

    private void assign(OrderHistory.Source source, OrderHistory.Event event) {
        List<String> active = new ArrayList<>(), names = new ArrayList<>();
        String suggested = history.suggestedCard(event, mail.values());
        for (String id : source.cards) if (choices.containsKey(id)) {
            active.add(id);
            names.add(choices.get(id) + (id.equals(suggested) ? "\nНайдено письмо с этим номером" : ""));
        }
        dialog(new AlertDialog.Builder(activity).setTitle(event.fact.number.isEmpty()
                ? "Карточка для события" : "Карточка для заказа № " + event.fact.number)
                .setItems(names.toArray(new String[0]), (d, i) -> change(h -> h.assign(event.id, active.get(i))))
                .setNegativeButton("Отмена", null));
    }

    private void openSource(OrderHistory.Source source) {
        Intent launch = activity.getPackageManager().getLaunchIntentForPackage(source.pkg);
        if (launch != null && source.cert.equals(FillTarget.signer(activity, source.pkg))) {
            try { activity.startActivity(launch); return; }
            catch (android.content.ActivityNotFoundException | SecurityException unavailable) { /* Stale launcher. */ }
        }
        ui.error("Приложение недоступно или его подпись изменилась. Проверьте подключение.");
        ui.scroll.smoothScrollTo(0, 0);
    }

    static AlertDialog dialog(AlertDialog.Builder builder) {
        AlertDialog prompt = builder.create();
        if (prompt.getWindow() != null) prompt.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        prompt.show();
        return prompt;
    }
}
