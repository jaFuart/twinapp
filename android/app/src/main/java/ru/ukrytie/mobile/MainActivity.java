package ru.ukrytie.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.ActivityNotFoundException;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.provider.Settings;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.View;
import android.view.autofill.AutofillManager;
import android.net.Uri;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.DateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class MainActivity extends Activity {
    private enum Screen { CONNECTION, LOGIN, MFA, CARDS, CREATE, CARD, LETTER, FEED, PARKING, RENEWALS }
    private static final int TEXT = InputType.TYPE_CLASS_TEXT;
    private static final int NO_SUGGEST = InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS;
    private static final int MAIL_PERMISSION = 28;
    private static final String[] GROUPS = {"Карточки", "Избранное", "Скрытые", "Корзина"};
    private static final String[] CATEGORIES = {"Покупки", "Подписки", "Общение", "Поездки", "Работа", "Доставка", "Без категории"};

    // Retained only across configuration changes. Disk and Android instance state contain no sessions or mail.
    private static final class State {
        ApiClient api;
        final ExecutorService queue = Executors.newSingleThreadExecutor();
        final Handler main = new Handler(Looper.getMainLooper());
        final LinkedHashMap<String, JSONObject> cards = new LinkedHashMap<>();
        final LinkedHashMap<String, JSONObject> inbox = new LinkedHashMap<>();
        MainActivity owner;
        Runnable deferred;
        Screen screen = Screen.CONNECTION;
        long revision;
        boolean pending, mutation, cardsLoaded, inboxLoaded;
        boolean requestingMailPermission, renewMail;
        Screen requested;
        RenewalScreen.State renewals;
        long lastCalendarSync;
        QuickLogin.Enrollment enrollment;
        int used, group, quota = -1;
        String cardsCursor = "", inboxCursor = "", error = "", email = "", challenge = "";
        String connectionDraft = "";
        String draftName = "", draftSite = "", issuedName = "", issuedSite = "", issueKey = "";
        JSONObject card, letter;
        OrderScreen.State feed;
        void clearAccount() {
            enrollment = null;
            cards.clear();
            inbox.clear();
            card = letter = null;
            feed = null;
            renewals = null;
            lastCalendarSync = 0;
            cardsCursor = inboxCursor = challenge = email = "";
            draftName = draftSite = issuedName = issuedSite = issueKey = "";
            quota = -1;
            used = group = 0;
            cardsLoaded = inboxLoaded = requestingMailPermission = renewMail = false;
        }
    }

    private interface Job { JSONObject run(ApiClient client) throws ApiClient.ApiException; }
    private interface Done { void accept(MainActivity ui, JSONObject data); }
    private interface TextChange { void accept(String value); }
    private State state;
    private PhoneLayout ui;
    private OrderScreen feed;
    private ParkingScreen parking;
    private RenewalScreen renewals;
    private CancellationSignal loginPrompt;
    private Button mailButton;
    private Button fillButton;
    private final List<View> actions = new ArrayList<>();

    @Override public void onCreate(Bundle ignored) {
        super.onCreate(null);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(PhoneLayout.PAPER);
        getWindow().setNavigationBarColor(PhoneLayout.PAPER);
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                | WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        state = (State) getLastNonConfigurationInstance();
        boolean fresh = state == null;
        if (fresh) {
            state = new State();
            String saved = settings().getString("connection", null);
            if (saved != null) {
                try {
                    ServerConnection server = ServerConnection.USB_ORIGIN.equals(saved)
                            ? ServerConnection.usb() : ServerConnection.savedHttps(saved);
                    state.api = new ApiClient(server);
                    state.screen = Screen.LOGIN;
                } catch (IllegalArgumentException error) {
                    state.error = "Обновите строку подключения с компьютера.";
                }
            }
        }
        state.owner = this;
        draw();
        if (state.deferred != null) {
            Runnable deferred = state.deferred;
            state.deferred = null;
            deferred.run();
        }
        if (fresh) acceptIntent(getIntent());
    }

    private SharedPreferences settings() {
        return getSharedPreferences("server", MODE_PRIVATE);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        acceptIntent(intent);
    }

    private void acceptIntent(Intent intent) {
        if (intent != null && (ParkingAlerts.OPEN.equals(intent.getAction())
                || RenewalAlerts.OPEN.equals(intent.getAction()))) {
            setIntent(new Intent(this, MainActivity.class).setAction(Intent.ACTION_MAIN));
            Screen target = ParkingAlerts.OPEN.equals(intent.getAction()) ? Screen.PARKING : Screen.RENEWALS;
            if (renewals != null && renewals.editing()) {
                Toast.makeText(this, "Сначала завершите редактирование подписки.", Toast.LENGTH_SHORT).show();
                return;
            }
            if (target == Screen.RENEWALS) state.renewals = null;
            if (state.api != null && state.api.hasSession() && !state.pending) {
                state.requested = null;
                go(target);
            } else {
                state.requested = target;
                // After process death Android may replay the original Wi-Fi pairing link
                // before delivering the notification. Use only the already saved connection.
                if (state.api != null && !state.pending && state.screen == Screen.CONNECTION) {
                    state.connectionDraft = "";
                    go(Screen.LOGIN);
                }
            }
            return;
        }
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) return;
        setIntent(new Intent(this, MainActivity.class).setAction(Intent.ACTION_MAIN));
        if (state.pending || (state.screen != Screen.LOGIN && state.screen != Screen.CONNECTION)
                || (state.api != null && state.api.hasSession())) {
            Toast.makeText(this, "Подключение можно изменить на экране входа.", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            if (!"ukrytie".equals(intent.getScheme()) && !"twinapp".equals(intent.getScheme())) return;
            ServerConnection target = ServerConnection.fromLink(intent.getDataString());
            state.connectionDraft = target.savedValue();
            go(Screen.CONNECTION);
        } catch (IllegalArgumentException error) {
            state.connectionDraft = "";
            go(Screen.CONNECTION);
            alert(error.getMessage());
        }
    }

    @Override public Object onRetainNonConfigurationInstance() { return state; }

    @Override protected void onResume() {
        super.onResume();
        ApiClient shared = FillAccount.current(this);
        if (shared != null && state.api != shared) {
            state.clearAccount();
            state.api = shared;
            signedIn();
        } else if (!state.pending && state.api != null && !state.api.hasSession()
                && state.screen != Screen.LOGIN && state.screen != Screen.CONNECTION && state.screen != Screen.MFA) {
            disableMail();
            state.clearAccount();
            go(Screen.LOGIN);
        }
        MailAlerts.onVisible(this);
        ParkingAlerts.onVisible(this);
        if (parking != null) parking.resumed();
        if (renewals != null) renewals.resumed();
        else syncCalendar();
        updateMailButton();
        updateFillButton();
        if (feed != null) feed.resumed();
    }

    @Override protected void onPause() {
        if (parking != null) parking.paused();
        super.onPause();
    }

    @Override protected void onDestroy() {
        cancelLoginPrompt();
        if (renewals != null) renewals.dispose();
        if (parking != null) parking.dispose();
        if (feed != null) feed.dispose();
        if (state.owner == this) state.owner = null;
        if (!isChangingConfigurations()) {
            state.revision++;
            state.queue.shutdown();
            state.clearAccount();
        }
        super.onDestroy();
    }

    @Override public void onBackPressed() {
        if (state.pending && state.mutation) return;
        switch (state.screen) {
            case CONNECTION:
                if (state.api != null) go(Screen.LOGIN);
                else super.onBackPressed();
                break;
            case LETTER:
                state.letter = null;
                if (state.feed != null) go(Screen.FEED);
                else { go(Screen.CARD); reloadInbox(false); }
                break;
            case FEED:
                if (feed != null && feed.back()) break;
                boolean single = !state.feed.scope.isEmpty();
                state.feed = null;
                if (single) { go(Screen.CARD); reloadInbox(false); }
                else { go(Screen.CARDS); loadCards(false); }
                break;
            case RENEWALS:
                if (renewals != null && renewals.back()) break;
                go(Screen.CARDS);
                loadCards(false);
                break;
            case PARKING:
            case CARD:
            case CREATE: go(Screen.CARDS); loadCards(false); break;
            case MFA: state.challenge = ""; go(Screen.LOGIN); break;
            default: super.onBackPressed();
        }
    }

    private void go(Screen screen) {
        cancelLoginPrompt();
        if (screen != Screen.RENEWALS) state.renewals = null;
        state.revision++;
        state.screen = screen;
        state.pending = state.mutation = false;
        state.error = "";
        draw();
    }

    private void draw() {
        if (renewals != null) { renewals.dispose(); renewals = null; }
        if (feed != null) { feed.dispose(); feed = null; }
        if (parking != null) { parking.dispose(); parking = null; }
        actions.clear();
        mailButton = null;
        fillButton = null;
        boolean root = state.screen == Screen.LOGIN || state.screen == Screen.CARDS
                || (state.screen == Screen.CONNECTION && state.api == null);
        ui = new PhoneLayout(this, root ? null : this::onBackPressed, state.screen == Screen.CARDS ? this::logout : null);
        switch (state.screen) {
            case CONNECTION: connectionScreen(); break;
            case LOGIN: loginForm(false); break;
            case MFA: loginForm(true); break;
            case CARDS: cardsScreen(); break;
            case CREATE: createScreen(); break;
            case CARD: cardScreen(); break;
            case LETTER: letterScreen(); break;
            case PARKING:
                parking = new ParkingScreen(ui, state.api, state.queue, this::failed);
                break;
            case RENEWALS:
                if (state.renewals == null) {
                    state.renewals = new RenewalScreen.State();
                    for (JSONObject card : state.cards.values()) state.renewals.rememberMask(card);
                }
                renewals = new RenewalScreen(ui, state.renewals, state.api, state.queue, this::failed);
                return;
            case FEED:
                feed = new OrderScreen(ui, state.feed, state.api, state.queue, state.cards,
                        mail -> { if (!state.pending) openLetter(mail.card, mail.id); }, this::failed);
                break;
        }
        ui.error(state.error);
        busy();
    }

    private void busy() {
        ui.progress.setVisibility(state.pending ? View.VISIBLE : View.INVISIBLE);
        for (View action : actions) {
            action.setEnabled(!state.pending);
            action.setAlpha(state.pending ? 0.62f : 1f);
        }
    }

    private void perform(boolean mutation, Job job, Done done) {
        perform(mutation, job, done, null);
    }

    private void perform(boolean mutation, Job job, Done done, Consumer<JSONObject> discard) {
        final State s = state;
        if (s.pending) return;
        final ApiClient client = s.api;
        s.pending = true;
        s.mutation = mutation;
        s.error = "";
        ui.error("");
        busy();
        long version = s.revision;
        s.queue.execute(() -> {
            JSONObject result = null;
            ApiClient.ApiException error = null;
            try { result = job.run(client); }
            catch (ApiClient.ApiException e) { error = e; }
            final JSONObject value = result;
            final ApiClient.ApiException failure = error;
            s.main.post(() -> {
                Runnable complete = () -> {
                    if (version != s.revision) {
                        if (discard != null && value != null) discard.accept(value);
                        return;
                    }
                    s.pending = s.mutation = false;
                    s.owner.busy();
                    if (failure != null) s.owner.failed(failure);
                    else done.accept(s.owner, value);
                };
                if (s.owner == null && s.revision == version) s.deferred = complete;
                else complete.run();
            });
        });
    }

    private void failed(ApiClient.ApiException error) {
        if (state.screen == Screen.LOGIN && "DEVICE_LOGIN_EXPIRED".equals(error.code)) {
            QuickLogin.clear(this);
            draw();
            alert("Срок быстрого входа истёк или телефон отключён. Войдите по паролю.");
        } else if (state.screen == Screen.MFA && "INVALID_TOKEN".equals(error.code)) {
            state.challenge = "";
            go(Screen.LOGIN);
            alert("Время подтверждения истекло. Войдите ещё раз.");
        } else if (state.screen != Screen.CONNECTION && state.screen != Screen.LOGIN
                && state.screen != Screen.MFA && !state.api.hasSession()) {
            disableMail();
            state.clearAccount();
            go(Screen.LOGIN);
            alert(error.status == 401 ? "Сеанс завершён. Войдите ещё раз." : error.getMessage());
        } else {
            alert(error.getMessage());
        }
        busy();
    }

    private void alert(String text) {
        state.error = text;
        ui.error(text);
        ui.scroll.smoothScrollTo(0, 0);
    }

    private Button action(LinearLayout parent, String label, boolean primary, int gap, Runnable click) {
        Button btn = ui.button(label, primary, () -> { if (!state.pending) click.run(); });
        actions.add(btn);
        ui.add(parent, btn, gap);
        return btn;
    }

    private void field(EditText input, String initial, int maxLength, TextChange changes) {
        input.setFilters(new InputFilter[] { new InputFilter.LengthFilter(maxLength) });
        input.setText(initial);
        if (changes != null) input.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            public void onTextChanged(CharSequence s, int start, int before, int count) { changes.accept(s.toString()); }
            public void afterTextChanged(Editable s) {}
        });
        actions.add(input);
    }

    private void enterSubmits(EditText input, Button button) {
        input.setImeOptions(EditorInfo.IME_ACTION_DONE);
        input.setOnEditorActionListener((view, actionId, event) ->
                actionId == EditorInfo.IME_ACTION_DONE && button.isEnabled() && button.performClick());
    }

    private void hideKeyboard(View input) {
        InputMethodManager keyboard = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        if (keyboard != null) keyboard.hideSoftInputFromWindow(input.getWindowToken(), 0);
    }

    private void connectionScreen() {
        ui.heading("Подключение");
        ui.add(ui.body, ui.text("Локальный сервер", 18, PhoneLayout.INK, true), 28);
        ui.add(ui.body, ui.text("В одной сети Wi-Fi с компьютером вставьте строку подключения или откройте QR-код камерой телефона.",
                15, PhoneLayout.MUTED, false), 6);
        LinearLayout form = ui.panel();
        EditText link = ui.input(form, "Строка подключения", "https://192.168…", TEXT | InputType.TYPE_TEXT_VARIATION_URI | NO_SUGGEST);
        link.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        TextView destination = ui.text("", 15, PhoneLayout.INK, true);
        field(link, state.connectionDraft, 512, value -> {
            state.connectionDraft = value;
            showDestination(destination, value);
        });
        showDestination(destination, state.connectionDraft);
        ui.add(form, destination, 8);
        Button submit = action(form, "Подключиться по Wi-Fi", false, 14, () -> {
            try {
                ServerConnection target = ServerConnection.fromLink(link.getText().toString());
                hideKeyboard(link);
                connect(target);
            } catch (IllegalArgumentException invalid) {
                alert(invalid.getMessage());
            }
        });
        enterSubmits(link, submit);
        action(ui.body, "Подключиться по USB", false, 14, () -> { hideKeyboard(link); connect(ServerConnection.usb()); });
    }

    private void showDestination(TextView destination, String value) {
        try {
            destination.setText(ServerConnection.fromLink(value).origin);
            destination.setVisibility(View.VISIBLE);
        } catch (IllegalArgumentException invalid) {
            destination.setVisibility(View.GONE);
        }
    }

    private void connect(ServerConnection target) {
        ApiClient candidate = new ApiClient(target);
        perform(true, ignored -> candidate.checkConnection(), (a, ignored) -> {
            if (a.state.api == null || !a.state.api.server.savedValue().equals(target.savedValue())) {
                a.disableMail();
                ParkingAlerts.disable(a);
                RenewalAlerts.clear(a);
                QuickLogin.clear(a);
                a.state.requested = null;
                BiometricVault.clear(a);
                OrderStore.signedOut(a);
            }
            FillAccount.clear();
            a.state.clearAccount();
            a.state.connectionDraft = "";
            a.state.api = candidate;
            a.settings().edit().putString("connection", target.savedValue()).apply();
            a.go(Screen.LOGIN);
        });
    }

    private void loginForm(boolean mfa) {
        ui.heading(mfa ? "Подтверждение входа" : "Вход в Твин");
        ui.add(ui.body, ui.text(state.api.server.origin, 15, PhoneLayout.MUTED, false), 6);
        LinearLayout form = ui.panel();
        if (mfa) {
            EditText factor = ui.input(form, "Код из приложения или резервный код", "", TEXT | NO_SUGGEST);
            factor.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
            field(factor, "", 128, null);
            Button submit = action(form, "Подтвердить вход", true, 18, () -> {
                String code = factor.getText().toString().trim();
                if (code.isEmpty()) { factor.setError("Введите код"); return; }
                String token = state.challenge;
                hideKeyboard(factor);
                factor.setText("");
                perform(true, api -> api.mfa(token, code), MainActivity::passwordAccepted);
            });
            enterSubmits(factor, submit);
            return;
        }
        boolean canRemember = QuickLogin.available(this, state.api);
        String handle = QuickLogin.credential(this, state.api);
        boolean quick = canRemember && !handle.isEmpty();
        if (quick) {
            action(form, "Быстрый вход", true, 0, () -> quickLogin(handle));
            ui.add(form, ui.text("Подтвердите вход биометрией или кодом телефона.", 14, PhoneLayout.MUTED, false), 8);
        }
        EditText email = ui.input(form, "Электронная почта", "name@example.com", TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        email.setAutofillHints(View.AUTOFILL_HINT_EMAIL_ADDRESS);
        field(email, state.email, 254, value -> state.email = value);
        EditText password = ui.input(form, "Пароль", "", TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        password.setAutofillHints(View.AUTOFILL_HINT_PASSWORD);
        field(password, "", 1024, null);
        CheckBox remember = new CheckBox(this);
        if (canRemember) {
            remember.setText(R.string.remember_device);
            remember.setTextColor(PhoneLayout.INK);
            remember.setTextSize(15);
            remember.setButtonTintList(android.content.res.ColorStateList.valueOf(PhoneLayout.PURPLE));
            remember.setChecked(quick);
            ui.add(form, remember, 10);
            if (!quick) ui.add(form, ui.text("Подтверждайте вход биометрией или кодом телефона. Только для личного устройства.",
                    14, PhoneLayout.MUTED, false), 2);
        }
        Button submit = action(form, "Войти", !quick, 18, () -> {
            String account = email.getText().toString().trim();
            String proof = password.getText().toString();
            if (account.isEmpty()) { email.setError("Введите почту"); return; }
            if (proof.isEmpty()) { password.setError("Введите пароль"); return; }
            hideKeyboard(password);
            password.setText("");
            state.api = new ApiClient(state.api.server);
            QuickLogin.Enrollment enrollment = canRemember && remember.isChecked()
                    ? new QuickLogin.Enrollment(this, state.api) : null;
            state.enrollment = enrollment;
            perform(true, api -> enrollment == null ? api.login(account, proof)
                    : api.remember(account, proof, enrollment.create()), (a, result) -> {
                if (result.optBoolean("mfa_required")) {
                    a.state.challenge = str(result, "token");
                    a.go(Screen.MFA);
                } else a.passwordAccepted(result);
            });
        });
        enterSubmits(password, submit);
        if (!handle.isEmpty()) {
            action(ui.body, "Отключить быстрый вход", false, 12, () -> {
                QuickLogin.clear(this);
                draw();
            });
        }
        action(ui.body, "Изменить подключение", false, 14, () -> {
            state.connectionDraft = state.api.server.savedValue().contains("#") ? state.api.server.savedValue() : "";
            go(Screen.CONNECTION);
        });
        if (MailAlerts.enabled(this)) {
            action(ui.body, "Выключить уведомления", false, 8, () -> {
                disableMail();
                draw();
            });
        }
        if (ParkingAlerts.enabled(this)) {
            action(ui.body, "Выключить сигналы парковки", false, 8, () -> {
                ParkingAlerts.disable(this);
                draw();
            });
        }
        if (RenewalAlerts.enabled(this)) {
            action(ui.body, "Выключить напоминания о подписках", false, 8, () -> {
                RenewalAlerts.disable(this);
                draw();
            });
        }
    }

    private void cancelLoginPrompt() {
        if (loginPrompt != null) loginPrompt.cancel();
        loginPrompt = null;
    }

    private void quickLogin(String handle) {
        cancelLoginPrompt();
        state.enrollment = null;
        state.api = new ApiClient(state.api.server);
        perform(true, api -> api.deviceChallenge(handle), (a, challenge) -> {
            String nonce = str(challenge, "challenge");
            ApiClient client = a.state.api;
            CancellationSignal prompt = new CancellationSignal();
            a.loginPrompt = prompt;
            QuickLogin.confirm(a, client, handle, nonce, prompt, proof -> {
                if (a.loginPrompt != prompt || a.state.api != client || a.state.screen != Screen.LOGIN) return;
                a.loginPrompt = null;
                a.perform(true, api -> api.resumeDevice(handle, nonce, proof), (host, ignored) -> host.signedIn());
            }, message -> {
                if (a.loginPrompt != prompt) return;
                a.loginPrompt = null;
                a.draw();
                a.alert(message);
            });
        });
    }

    private void passwordAccepted(JSONObject result) {
        QuickLogin.Enrollment enrollment = state.enrollment;
        state.enrollment = null;
        if (enrollment == null) {
            if (!QuickLogin.credential(this, state.api).isEmpty()) QuickLogin.clear(this);
        } else if (!enrollment.save(this, state.api, result.optString("android_credential"))) {
            android.widget.Toast.makeText(this, "Вход выполнен. Быстрый вход подключить не удалось.",
                    android.widget.Toast.LENGTH_LONG).show();
        }
        signedIn();
    }

    private void signedIn() {
        FillAccount.signedIn(this, state.api);
        if (ServerConnection.USB_ORIGIN.equals(state.api.server.origin)) {
            ApiClient client = state.api;
            Context app = getApplicationContext();
            OrderStore.bind(app, client);
            RenewalAlerts.bind(app, client);
            String accountId = client.ownerId();
            client.onSessionExpiry(() -> {
                OrderStore.signedOut(app);
                RenewalAlerts.expired(app, client, accountId);
            });
        }
        state.renewMail = MailAlerts.enabled(this) && MailAlerts.available(this)
                && mailOwner().equals(settings().getString("mailOwner", ""));
        if (!state.renewMail) disableMail();
        state.challenge = "";
        go(Screen.CARDS);
        loadCards(false);
        syncCalendar();
    }

    private void syncCalendar() {
        ApiClient client = state.api;
        if (client == null || !client.hasSession() || !RenewalAlerts.enabled(this)
                || state.requested == Screen.RENEWALS) return;
        long now = android.os.SystemClock.elapsedRealtime();
        if (state.lastCalendarSync != 0 && now - state.lastCalendarSync < 30_000) return;
        state.lastCalendarSync = now;
        State current = state;
        Context app = getApplicationContext();
        current.queue.execute(() -> {
            try {
                List<Renewal> rows = client.renewals();
                RenewalAlerts.update(app, client, rows, false, null);
            } catch (ApiClient.ApiException error) {
                // Preserve offline alarms when a refresh cannot reach the server.
                current.main.post(() -> {
                    if (current.owner != null && current.api == client && !client.hasSession())
                        current.owner.failed(error);
                });
            }
        });
    }

    private void logout() {
        if (state.pending) return;
        QuickLogin.clear(this);
        OrderStore.signedOut(this);
        FillAccount.clear();
        BiometricVault.clear(this);
        disableMail();
        ParkingAlerts.disable(this);
        RenewalAlerts.clear(this);
        state.requested = null;
        perform(true, api -> { api.logout(); return null; }, (a, ignored) -> {
            a.state.clearAccount();
            a.go(Screen.LOGIN);
        });
    }

    private static String str(JSONObject obj, String key) {
        return obj == null || obj.isNull(key) ? "" : obj.optString(key, "");
    }
    private static String alias(JSONObject card) {
        return card == null ? "" : str(card.optJSONObject("email_alias"), "address");
    }
    private static boolean disabled(JSONObject card) {
        return "disabled".equals(str(card.optJSONObject("email_alias"), "state"));
    }
    private static String title(JSONObject obj, String key, String fallback) {
        String value = str(obj, key);
        return value.isEmpty() ? fallback : value;
    }
    private static String time(JSONObject obj) {
        long seconds = obj.optLong("created_at", 0);
        return seconds <= 0 ? "" : DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT)
                .format(new Date(seconds * 1000L));
    }
    private static void collect(LinkedHashMap<String, JSONObject> rows, JSONObject page, boolean append) {
        if (!append) rows.clear();
        JSONArray items = page.optJSONArray("items");
        for (int i = 0; items != null && i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            String id = str(item, "id");
            if (!id.isEmpty()) rows.put(id, item);
        }
    }

    private boolean visible(JSONObject card) {
        JSONObject meta = card.optJSONObject("organizer");
        if (meta == null) return state.group == 0;
        String folder = meta.optString("folder", "active");
        if (state.group == 2) return "ignored".equals(folder);
        if (state.group == 3) return "trash".equals(folder);
        return "active".equals(folder) && (state.group == 0 || meta.optBoolean("star"));
    }

    private void changeGroup() {
        new AlertDialog.Builder(this).setTitle("Показать карточки").setItems(GROUPS, (dialog, index) -> {
            state.group = index;
            draw();
            loadCards(false);
        }).show();
    }

    private void organize(JSONObject card, String field, Object value) {
        String id = str(card, "id");
        JSONObject meta = card.optJSONObject("organizer");
        if (meta == null || state.card != card || state.screen != Screen.CARD) return;
        int version = meta.optInt("version", -1);
        perform(true, api -> api.organize(id, version, field, value), (a, updated) -> {
            a.state.cards.put(id, updated);
            a.state.card = updated;
            a.draw();
        });
    }

    private void organizeMenu(JSONObject card) {
        JSONObject meta = card.optJSONObject("organizer");
        if (meta == null || state.pending) return;
        String folder = meta.optString("folder");
        boolean starred = meta.optBoolean("star"), hidden = "ignored".equals(folder), trash = "trash".equals(folder);
        if (trash) {
            new AlertDialog.Builder(this).setTitle("Вернуть карточку?")
                    .setMessage("Приём писем останется выключенным. Включить его можно в веб-кабинете.")
                    .setPositiveButton("Восстановить", (d, w) -> organize(card, "folder", "active"))
                    .setNegativeButton("Отмена", null).show();
            return;
        }
        String[] items = {starred ? "Убрать из избранного" : "В избранное", "Изменить категорию",
                hidden ? "Вернуть из скрытых" : "Скрыть", "В корзину"};
        new AlertDialog.Builder(this).setTitle("Управление карточкой").setItems(items, (dialog, index) -> {
            if (index == 0) organize(card, "star", !starred);
            if (index == 1) new AlertDialog.Builder(this).setTitle("Категория")
                    .setItems(CATEGORIES, (d, i) -> organize(card, "category", CATEGORIES[i])).show();
            if (index == 2) organize(card, "folder", hidden ? "active" : "ignored");
            if (index == 3) new AlertDialog.Builder(this).setTitle("Переместить в корзину?")
                    .setMessage("Твин отключит приём писем на этот адрес и автозаполнение. Карточку можно восстановить.")
                    .setPositiveButton("В корзину", (d, i) -> organize(card, "folder", "trash"))
                    .setNegativeButton("Отмена", null).show();
        }).show();
    }

    private void cardsScreen() {
        ui.heading("Карточки");
        if (state.quota > 0) ui.add(ui.body, ui.text("Выдано адресов · " + state.used + " из " + state.quota, 15, PhoneLayout.MUTED, false), 4);
        action(ui.body, "Создать адрес", true, 14, () -> {
            state.draftName = state.draftSite = state.issueKey = "";
            go(Screen.CREATE);
        });
        feedActions("", "Обновить карточки", () -> loadCards(false));
        Button lot = ui.button("Парковка", false, () -> go(Screen.PARKING));
        Button calendar = ui.button("Подписки", false, () -> go(Screen.RENEWALS));
        actions.add(lot);
        actions.add(calendar);
        ui.pairedButtons(lot, calendar, 8, 1f);
        if (!ServerConnection.USB_ORIGIN.equals(state.api.server.origin)) {
            mailButton = action(ui.body, "Включить уведомления", false, 8, this::toggleMail);
            updateMailButton();
            fillButton = action(ui.body, "Включить автозаполнение", false, 8, this::autofillSettings);
            updateFillButton();
            action(ui.body, "Хранилище паролей", false, 8, this::vaultSettings);
        }
        if (state.cardsLoaded && (!state.cards.isEmpty() || state.group != 0)) {
            action(ui.body, "Папка · " + GROUPS[state.group], false, 8, this::changeGroup);
        }
        if (state.cardsLoaded && state.cards.isEmpty()) {
            LinearLayout empty = ui.panel();
            ui.add(empty, ui.text("Пока нет карточек", 18, PhoneLayout.INK, true), 0);
            ui.add(empty, ui.text("Создайте первый адрес для сайта. Письма на этот адрес появятся в его карточке.", 15, PhoneLayout.MUTED, false), 5);
        }
        int shown = 0;
        for (JSONObject card : state.cards.values()) {
            if (!visible(card)) continue;
            shown++;
            JSONObject org = card.optJSONObject("organizer");
            String info = disabled(card) ? "Приём отключён" : str(card, "site_host");
            if (org != null) {
                String category = str(org, "category");
                if (!category.isEmpty()) info = category + (info.isEmpty() ? "" : " · " + info);
                if (org.optBoolean("star")) info = "★ " + info;
            }
            ui.item(title(card, "label", "Карточка"), alias(card), info,
                    true, () -> { if (!state.pending) openCard(card); });
        }
        if (shown == 0 && !state.cards.isEmpty()) ui.add(ui.body, ui.text(state.cardsCursor.isEmpty()
                ? "В этой папке пока пусто" : "Загрузите ещё карточки для поиска в этой папке", 15, PhoneLayout.MUTED, false), 12);
        if (!state.cardsCursor.isEmpty()) action(ui.body, "Ещё карточки", false, 12, () -> loadCards(true));
    }

    private void updateMailButton() {
        if (mailButton != null) {
            mailButton.setText(MailAlerts.enabled(this) ? "Выключить уведомления" : "Включить уведомления");
        }
    }

    private void vaultSettings() {
        String unavailable = BiometricVault.unavailable(this);
        boolean enabled = BiometricVault.enabled(this, state.api);
        boolean open = state.api.vaultOpen();
        String status = open ? "Хранилище открыто." : "Хранилище заблокировано.";
        String detail = enabled ? "Биометрия включена на этом телефоне. После отключения потребуется ключ хранилища."
                : "Чтобы включить биометрию, при следующем вводе ключа в автозаполнении отметьте «Включить биометрию».";
        if (unavailable != null) detail = unavailable + " Введите ключ вручную при автозаполнении.";
        AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle("Хранилище паролей")
                .setMessage(status + "\n\n" + detail).setNegativeButton("Закрыть", null);
        if (open) dialog.setPositiveButton("Заблокировать", (d, which) -> {
            state.api.lockVault();
            Toast.makeText(this, "Хранилище заблокировано", Toast.LENGTH_SHORT).show();
        });
        if (enabled) dialog.setNeutralButton("Отключить биометрию", (d, which) ->
                new AlertDialog.Builder(this).setTitle("Отключить биометрию?")
                        .setMessage("Хранилище заблокируется. Чтобы открыть его снова, понадобится ключ из 43 символов. Убедитесь, что он у вас есть.")
                        .setNegativeButton("Отмена", null)
                        .setPositiveButton("Отключить", (confirm, button) -> {
                            state.api.lockVault();
                            BiometricVault.clear(this);
                            Toast.makeText(this, "Биометрия отключена", Toast.LENGTH_SHORT).show();
                        }).show());
        dialog.show();
    }

    private boolean autofillSelected() {
        AutofillManager manager = getSystemService(AutofillManager.class);
        return manager != null && manager.hasEnabledAutofillServices();
    }

    private void updateFillButton() {
        if (fillButton != null) fillButton.setText(autofillSelected() ? "Выключить автозаполнение" : "Включить автозаполнение");
    }

    private void autofillSettings() {
        AutofillManager manager = getSystemService(AutofillManager.class);
        if (manager == null || !manager.isAutofillSupported()) {
            alert("В этом профиле Android автозаполнение недоступно.");
            return;
        }
        try {
            if (autofillSelected()) {
                new AlertDialog.Builder(this).setTitle("Выключить автозаполнение?")
                        .setMessage("Android перестанет предлагать карточки Твина в формах входа. Биометрия для хранилища на этом телефоне отключится.")
                        .setNegativeButton("Отмена", null)
                        .setPositiveButton("Выключить", (dialog, which) -> {
                            manager.disableAutofillServices();
                            state.api.lockVault();
                            BiometricVault.clear(this);
                            SaveDraft.invalidateAll();
                            updateFillButton();
                        }).show();
            } else {
                startActivity(new Intent(Settings.ACTION_REQUEST_SET_AUTOFILL_SERVICE, Uri.parse("package:" + getPackageName())));
            }
        } catch (ActivityNotFoundException unavailable) {
            alert("В настройках Android откройте «Пароли и автозаполнение» и выберите Твин.");
        }
    }

    private String mailOwner() {
        return state.api.server.savedValue() + "\n" + state.api.ownerId();
    }

    private void disableMail() {
        state.renewMail = false;
        MailAlerts.disable(this);
        settings().edit().remove("mailOwner").apply();
    }

    private void toggleMail() {
        if (state.requestingMailPermission) return;
        if (MailAlerts.enabled(this)) {
            disableMail();
            updateMailButton();
            return;
        }
        MailAlerts.channels(this);
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            if (settings().getBoolean("askedMailPermission", false)
                    && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
                showNotificationSettings();
                return;
            }
            settings().edit().putBoolean("askedMailPermission", true).apply();
            state.requestingMailPermission = true;
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, MAIL_PERMISSION);
            return;
        }
        startMail(false);
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode == RenewalScreen.PERMISSION) {
            if (renewals != null && state.api.hasSession()) renewals.permission();
            return;
        }
        if (requestCode == ParkingScreen.ALERTS) {
            if (parking != null && state.api.hasSession()) parking.permission();
            return;
        }
        if (requestCode != MAIL_PERMISSION || !state.requestingMailPermission) return;
        state.requestingMailPermission = false;
        if (state.screen != Screen.CARDS || state.pending || !state.api.hasSession()) return;
        if (results.length == 1 && results[0] == PackageManager.PERMISSION_GRANTED) startMail(false);
        else alert("Для уведомлений о письмах разрешите их показ в настройках Android.");
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == ParkingScreen.EXPORT && parking != null)
            parking.saveResult(resultCode == RESULT_OK && data != null ? data.getData() : null);
    }

    private void showNotificationSettings() {
        new AlertDialog.Builder(this).setTitle("Уведомления о письмах")
                .setMessage("Разрешите показ уведомлений Твина в настройках Android, затем включите их в карточках.")
                .setNegativeButton("Отмена", null)
                .setPositiveButton("Открыть настройки", (dialog, which) -> startActivity(
                        new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())))
                .show();
    }

    private void startMail(boolean renew) {
        if (!MailAlerts.available(this)) { showNotificationSettings(); return; }
        ServerConnection server = state.api.server;
        JSONObject continuation = renew ? MailAlerts.continuation(this, server) : new JSONObject();
        String previousToken = continuation.optString("previous_token", "");
        perform(true, api -> {
            try { return api.subscribeToMail(continuation); }
            catch (ApiClient.ApiException error) {
                MailAlerts.endContinuation(previousToken);
                throw error;
            }
        }, (a, reply) -> {
            try {
                MailAlerts.enable(a, server, reply.optString("token"), reply.optString("cursor"),
                        reply.optBoolean("resumed"), previousToken);
                a.settings().edit().putString("mailOwner", a.mailOwner()).apply();
                a.updateMailButton();
                a.openRequestedScreen();
            } catch (Exception error) {
                a.alert("Не удалось включить уведомления. Проверьте разрешение на их показ и попробуйте ещё раз.");
            }
        }, reply -> {
            MailAlerts.endContinuation(previousToken);
            MailAlerts.revoke(server, reply.optString("token"));
        });
    }

    private void openRequestedScreen() {
        if (state.requested != null && state.screen == Screen.CARDS && !state.pending) {
            Screen screen = state.requested;
            state.requested = null;
            go(screen);
        }
    }

    private void loadCards(boolean append) {
        String cursor = append ? state.cardsCursor : null;
        int scrollY = append ? ui.scroll.getScrollY() : 0;
        perform(false, api -> api.cards(cursor), (a, page) -> {
            State s = a.state;
            collect(s.cards, page, append);
            s.cardsLoaded = true;
            s.cardsCursor = str(page, "next_cursor");
            JSONObject quota = page.optJSONObject("quota");
            if (quota != null) {
                s.used = quota.optInt("used", 0);
                s.quota = quota.optInt("limit", -1);
            }
            a.redrawAt(scrollY);
            if (s.renewMail) {
                s.renewMail = false;
                a.startMail(true);
            } else a.openRequestedScreen();
        });
    }

    private void redrawAt(int y) {
        draw();
        if (y != 0) {
            PhoneLayout active = ui;
            active.scroll.post(() -> active.scroll.scrollTo(0, y));
        }
    }

    private void createScreen() {
        ui.heading("Новый адрес");
        LinearLayout form = ui.panel();
        EditText name = ui.input(form, "Название карточки", "Например, книжный магазин", TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        field(name, state.draftName, 80, value -> state.draftName = value);
        EditText site = ui.input(form, "Сайт · необязательно", "example.com", TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field(site, state.draftSite, 500, value -> state.draftSite = value);
        Button submit = action(form, "Создать адрес", true, 18, () -> {
            String label = state.draftName.trim();
            String host = state.draftSite.trim();
            if (label.isEmpty()) { name.setError("Введите название карточки"); name.requestFocus(); return; }
            if (state.issueKey.isEmpty() || !state.issuedName.equals(label) || !state.issuedSite.equals(host)) {
                state.issueKey = UUID.randomUUID().toString();
                state.issuedName = label;
                state.issuedSite = host;
            }
            String key = state.issueKey;
            hideKeyboard(site);
            perform(true, api -> api.createCard(label, host, key), (a, card) -> {
                a.state.issueKey = a.state.draftName = a.state.draftSite = "";
                a.state.cards.put(str(card, "id"), card);
                a.openCard(card);
            });
        });
        enterSubmits(site, submit);
    }

    private void openCard(JSONObject card) {
        state.card = card;
        state.letter = null;
        state.inbox.clear();
        state.inboxCursor = "";
        state.inboxLoaded = false;
        go(Screen.CARD);
        reloadInbox(false);
    }

    private void feedActions(String card, String refresh, Runnable reload) {
        Button open = ui.button(card.isEmpty() ? "Лента" : "Лента карточки", false, () -> {
            if (state.pending) return;
            state.feed = new OrderScreen.State(card);
            go(Screen.FEED);
        });
        Button update = ui.button(refresh, false, () -> { if (!state.pending) reload.run(); });
        actions.add(open);
        actions.add(update);
        ui.pairedButtons(open, update, 8, card.isEmpty() ? 0.68f : 0.95f);
    }

    private void cardScreen() {
        JSONObject card = state.card;
        ui.heading(title(card, "label", "Карточка"));
        LinearLayout contact = ui.panel();
        ui.add(contact, ui.text("Почтовый адрес", 14, PhoneLayout.MUTED, true), 0);
        String address = alias(card);
        ui.add(contact, ui.text(address, 20, PhoneLayout.INK, true), 5);
        String host = str(card, "site_host");
        if (!host.isEmpty()) ui.add(contact, ui.text(host, 15, PhoneLayout.MUTED, false), 6);
        if (disabled(card)) ui.add(contact, ui.text("Приём писем отключён", 15, PhoneLayout.MUTED, false), 6);
        if (!address.isEmpty()) action(contact, "Скопировать адрес", false, 12, () -> copy("Адрес Твина", address));
        if (!ServerConnection.USB_ORIGIN.equals(state.api.server.origin)) {
            action(contact, "Приложения для входа", false, 8, () -> {
                Intent manage = new Intent(this, AppBindingsActivity.class);
                manage.putExtra("identity_id", str(card, "id")).putExtra("label", title(card, "label", "Карточка"));
                startActivity(manage);
            });
        }
        JSONObject meta = card.optJSONObject("organizer");
        if (meta != null) {
            String category = str(meta, "category");
            String caption = (meta.optBoolean("star") ? "★ " : "") + (category.isEmpty() ? "Категория и папка" : category);
            if ("trash".equals(str(meta, "folder"))) caption = "Восстановить из корзины";
            action(contact, caption, false, 8, () -> organizeMenu(card));
        }
        String note = str(card, "note");
        if (!note.isEmpty()) ui.add(contact, ui.text(note, 15, PhoneLayout.INK, false), 10);
        ui.add(ui.body, ui.text("Входящие", 22, PhoneLayout.INK, true), 22);
        if (meta == null || "active".equals(str(meta, "folder")))
            feedActions(str(card, "id"), "Обновить письма", () -> reloadInbox(false));
        else action(ui.body, "Обновить письма", false, 8, () -> reloadInbox(false));
        if (state.inboxLoaded && state.inbox.isEmpty()) {
            LinearLayout empty = ui.panel();
            ui.add(empty, ui.text("Писем пока нет", 17, PhoneLayout.INK, true), 0);
            ui.add(empty, ui.text("Когда сайт отправит письмо на этот адрес, нажмите «Обновить письма».", 15, PhoneLayout.MUTED, false), 4);
        }
        for (JSONObject mail : state.inbox.values()) {
            String stamp = time(mail);
            boolean unread = !mail.optBoolean("read");
            String readLabel = unread ? (stamp.isEmpty() ? "Новое" : "Новое · " + stamp) : stamp;
            ui.item(title(mail, "subject", "Без темы"), str(mail, "sender"), readLabel, unread,
                    () -> { if (!state.pending) openLetter(mail); });
        }
        if (!state.inboxCursor.isEmpty()) action(ui.body, "Ещё письма", false, 12, () -> reloadInbox(true));
    }

    private void reloadInbox(boolean append) {
        String id = str(state.card, "id");
        String cursor = append ? state.inboxCursor : null;
        int y = append ? ui.scroll.getScrollY() : 0;
        perform(false, api -> {
            JSONObject currentCard = append ? null : api.card(id);
            JSONObject page = api.inbox(id, cursor);
            if (currentCard != null) {
                try { page.put("current_card", currentCard); }
                catch (org.json.JSONException invalid) { throw new IllegalStateException(invalid); }
            }
            return page;
        }, (a, page) -> {
            State s = a.state;
            if (page.optJSONObject("current_card") != null) {
                s.card = page.optJSONObject("current_card");
                s.cards.put(id, s.card);
            }
            collect(s.inbox, page, append);
            s.inboxLoaded = true;
            s.inboxCursor = str(page, "next_cursor");
            a.redrawAt(y);
        });
    }

    private void openLetter(JSONObject row) {
        openLetter(str(state.card, "id"), str(row, "id"));
    }

    private void openLetter(String cardId, String mailId) {
        perform(false, api -> api.message(cardId, mailId), (a, letter) -> {
            a.state.letter = letter;
            a.go(Screen.LETTER);
        });
    }

    private void letterScreen() {
        JSONObject mail = state.letter;
        ui.heading(title(mail, "subject", "Без темы"));
        ui.add(ui.body, ui.text(str(mail, "sender"), 16, PhoneLayout.INK, true), 7);
        ui.add(ui.body, ui.text(time(mail), 14, PhoneLayout.MUTED, false), 3);
        String code = str(mail, "verification_code");
        if (code.matches("[0-9]{4,8}")) {
            LinearLayout codeBox = ui.panel();
            codeBox.setBackground(ui.shape(PhoneLayout.TINT, 16, 0));
            ui.add(codeBox, ui.text("Код подтверждения", 15, PhoneLayout.PURPLE, true), 0);
            TextView digits = ui.text(code, 36, PhoneLayout.INK, true);
            digits.setTypeface(android.graphics.Typeface.MONOSPACE);
            digits.setLetterSpacing(0.09f);
            ui.add(codeBox, digits, 4);
            action(codeBox, "Скопировать код", true, 12, () -> copy("Код подтверждения", code));
        }
        LinearLayout body = ui.panel();
        ui.add(body, ui.text(title(mail, "body_text", "В письме нет текстовой части."), 16, PhoneLayout.INK, false), 0);
    }

    private void copy(String label, String value) {
        ClipboardManager clipboard = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (clipboard == null) { alert("Буфер обмена недоступен."); return; }
        ClipData clip = ClipData.newPlainText(label, value);
        PersistableBundle extras = new PersistableBundle();
        extras.putBoolean("android.content.extra.IS_SENSITIVE", true);
        clip.getDescription().setExtras(extras);
        clipboard.setPrimaryClip(clip);
        if (Build.VERSION.SDK_INT < 33) Toast.makeText(this, "Скопировано", Toast.LENGTH_SHORT).show();
    }
}
