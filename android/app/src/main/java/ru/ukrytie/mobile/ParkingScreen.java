package ru.ukrytie.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.text.DateFormat;
import java.util.Collections;
import java.util.Date;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.function.Consumer;

final class ParkingScreen {
    static final int ALERTS = 72, EXPORT = 73;
    private final PhoneLayout ui;
    private final Activity host;
    private final ApiClient api;
    private final ExecutorService queue;
    private final Consumer<ApiClient.ApiException> expired;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable tick = () -> refresh(false);
    private final boolean alertsAllowed;
    private final LinearLayout contents, feed;
    private ParkingData.Card card, exporting;
    private Map<String, Parking.Signal> signals = Collections.emptyMap();
    private Button alerts;
    private TextView alertStatus;
    private long turn;
    private boolean ready, visible = true, disposed, loading, saving;
    private boolean checking;

    ParkingScreen(PhoneLayout ui, ApiClient api, ExecutorService queue, Consumer<ApiClient.ApiException> expired) {
        this.ui = ui;
        host = ui.activity;
        this.api = api;
        this.queue = queue;
        this.expired = expired;
        alertsAllowed = api.server.origin.startsWith("https://");
        ui.heading("Парковка");
        contents = ui.column();
        ui.add(ui.body, contents, 8);
        feed = ui.column();
        feed.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        refresh(true);
    }

    void dispose() { disposed = true; visible = false; turn++; main.removeCallbacks(tick); }
    void paused() { visible = false; main.removeCallbacks(tick); }
    void resumed() {
        visible = true;
        notificationStatus();
        if (alertsAllowed) ParkingAlerts.onVisible(host);
        refresh(false);
    }

    private void later() {
        main.removeCallbacks(tick);
        if (!disposed && visible) main.postDelayed(tick, card != null && card.live ? 4000 : 14000);
    }

    private void warning(String text) {
        ui.error(text);
        ui.scroll.smoothScrollTo(0,0);
    }

    private void progress(boolean active) {
        ui.progress.setVisibility(active ? View.VISIBLE : View.INVISIBLE);
    }

    private void refresh(boolean forced) {
        if (disposed || loading || saving || !visible) return;
        loading = true;
        if (forced || !ready) progress(true);
        final long version = ++turn;
        final ParkingData.Card known = card;
        final boolean first = !ready;
        main.removeCallbacks(tick);
        queue.execute(() -> {
            try {
                JSONObject list = api.parkingSignals();
                int revision = list.getInt("version");
                ParkingData.Card next = known;
                if (first || revision != (known == null ? 0 : known.version)) {
                    JSONObject check = api.parkingCard(false);
                    next = check.isNull("card") ? null : new ParkingData.Card(check.getJSONObject("card"), api.server);
                }
                Map<String, Parking.Signal> items = next == null || !next.live || next.version != revision ?
                        Collections.emptyMap() : ParkingData.signals(list,false);
                final ParkingData.Card loaded = next;
                main.post(() -> {
                    if (disposed || turn != version) return;
                    progress(false);
                    loading = false;
                    boolean changed = !sameContents(items);
                    signals = items;
                    if (card != loaded || !ready) {
                        card = loaded;
                        ready = true;
                        draw();
                    } else if (changed) drawSignals();
                    notificationStatus();
                    ui.error("");
                    later();
                });
            } catch (Exception e) { main.post(() -> failure(version,e)); }
        });
    }

    private boolean sameContents(Map<String,Parking.Signal> entries) {
        if (!entries.keySet().equals(signals.keySet())) return false;
        for (Parking.Signal entry : entries.values()) {
            Parking.Signal old = signals.get(entry.id);
            if (old == null || old.answer != entry.answer || old.reason != entry.reason) return false;
        }
        return true;
    }

    private void failure(long version, Exception error) {
        if (disposed || turn != version) return;
        loading = saving = false;
        progress(false);
        if (error instanceof ApiClient.ApiException && !api.hasSession()) {
            expired.accept((ApiClient.ApiException)error);
            return;
        }
        if (!ready) {
            contents.removeAllViews();
            ui.add(contents, ui.button("Повторить",true,() -> refresh(true)),8);
        }
        ui.error(error instanceof ApiClient.ApiException ? error.getMessage() : "Не удалось обновить парковку.");
        later();
    }

    private interface Operation { void run() throws Exception; }

    private void change(Operation operation, String closeId, boolean reset) {
        if (disposed || saving) return;
        saving = true;
        loading = false;
        long version = ++turn;
        main.removeCallbacks(tick);
        ui.error("");
        progress(true);
        queue.execute(() -> {
            try {
                operation.run();
                main.post(() -> {
                    if (disposed || turn != version) return;
                    if (reset) ParkingAlerts.cancelSignals(host);
                    if (closeId != null) ParkingAlerts.dismiss(host,closeId);
                    saving = false;
                    progress(false);
                    refresh(true);
                });
            } catch (Exception e) { main.post(() -> failure(version,e)); }
        });
    }

    private void draw() {
        contents.removeAllViews();
        alerts = null;
        alertStatus = null;
        ui.add(contents,ui.text("Мой автомобиль",18,PhoneLayout.INK,true),0);
        final ParkingData.Card pass = card;
        if (pass == null) {
            ui.add(contents,ui.text("Оставьте под стеклом QR-код. Другой водитель сможет позвать вас без звонка и регистрации.",
                    16,PhoneLayout.MUTED,false),9);
            ui.add(contents,ui.button("Создать QR-код",true,() -> change(() -> api.parkingCard(true), null,false)),18);
            ui.add(contents,ui.text("Распечатайте карточку и включите сигналы. Ответить можно прямо из уведомления.",
                    14,PhoneLayout.MUTED,false),14);
            return;
        }
        LinearLayout ticket = ui.column();
        ticket.setBackground(ui.shape(PhoneLayout.WHITE,16,PhoneLayout.LINE));
        ui.add(contents,ticket,13);
        ParkingPass picture = new ParkingPass(host,pass);
        picture.setAlpha(pass.live ? 1f : .65f);
        ui.add(ticket,picture,0);
        Switch live = new Switch(host);
        live.setChecked(pass.live);
        live.setText(pass.live ? "QR-код активен" : "QR-код отключён");
        live.setTextSize(15);
        live.setTextColor(PhoneLayout.INK);
        live.setTrackTintList(ColorStateList.valueOf(pass.live ? PhoneLayout.PURPLE : PhoneLayout.MUTED));
        live.setThumbTintList(ColorStateList.valueOf(PhoneLayout.WHITE));
        live.setMinHeight(ui.dp(54));
        live.setPadding(ui.dp(15),0,ui.dp(15),0);
        live.setFilterTouchesWhenObscured(true);
        live.setOnClickListener(v -> {
            live.setChecked(pass.live);
            change(() -> api.parkingSwitch(pass.version,!pass.live),null,pass.live);
        });
        ui.add(ticket,live,0);
        ui.add(contents,feed,12);
        drawSignals();
        if (alertsAllowed) {
            alerts = ui.button("",true,this::toggleAlerts);
            alertStatus = ui.text("",13,PhoneLayout.MUTED,false);
            ui.add(contents,alerts,14);
            ui.add(contents,alertStatus,6);
            notificationStatus();
            ui.add(contents,ui.button("Проверить уведомления",false,this::checkNotifications),8);
        }
        if (!ServerConnection.PUBLIC_ORIGIN.equals(api.server.origin)) {
            ui.add(contents,ui.text("Тестовая карточка открывается только на компьютере с локальным сервером.",
                    13,PhoneLayout.MUTED,false),8);
        }
        LinearLayout actions = ui.row();
        Button print = ui.button("Печать",false,() -> {
            try { ParkingPass.print(host, pass); }
            catch (RuntimeException error) { warning("Служба печати недоступна. Сохраните PDF."); }
        });
        actions.addView(print,new LinearLayout.LayoutParams(0,PhoneLayout.WRAP,1));
        Button save = ui.button("Сохранить PDF",false,() -> save(pass));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0,PhoneLayout.WRAP,1.35f);
        params.setMarginStart(ui.dp(8));
        actions.addView(save,params);
        ui.add(contents,actions,16);
        ui.add(contents,ui.text("Размер карточки 110 × 60 мм при печати в масштабе 100%. Пауза завершит все диалоги.",
                13,PhoneLayout.MUTED,false),8);
        ui.add(contents,ui.button("Заменить QR-код",false,() -> new AlertDialog.Builder(host)
                .setTitle("Заменить QR-код?")
                .setMessage("Старая карточка перестанет работать, диалоги закроются. Новый QR-код нужно будет распечатать заново.")
                .setNegativeButton("Отмена",null)
                .setPositiveButton("Заменить",(dialog, which) -> change(() -> api.parkingRotate(pass.version),null,true))
                .show()),14);
    }

    private void drawSignals() {
        feed.removeAllViews();
        if (card == null) return;
        if (signals.isEmpty()) {
            LinearLayout panel = ui.column();
            panel.setBackground(ui.shape(PhoneLayout.WHITE,16,PhoneLayout.LINE));
            panel.setPadding(ui.dp(12),ui.dp(18),ui.dp(12),ui.dp(18));
            TextView title = ui.text(card.live ? "Сигналов пока нет" : "Связь на паузе",17,PhoneLayout.INK,true);
            title.setGravity(Gravity.CENTER);
            ui.add(panel,title,0);
            TextView hint = ui.text(card.live ? "Когда кто-то напишет, здесь появятся варианты ответа."
                    : "Включите QR-код, чтобы снова получать сигналы.",14,PhoneLayout.MUTED,false);
            hint.setGravity(Gravity.CENTER);
            ui.add(panel,hint,5);
            ui.add(feed,panel,0);
        } else for (Parking.Signal signal : signals.values()) {
            LinearLayout panel = ui.column();
            panel.setBackground(ui.shape(PhoneLayout.WHITE,16,PhoneLayout.LINE));
            panel.setPadding(ui.dp(14),ui.dp(14),ui.dp(14),ui.dp(10));
            String time = DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date(signal.created*1000L));
            ui.add(panel,ui.text("Сообщение с парковки · " + time,13,PhoneLayout.PURPLE,true),0);
            ui.add(panel,ui.text(signal.reason.title,19,PhoneLayout.INK,true),5);
            if (signal.answer < 0) {
                for (int i=0; i<2; i++) {
                    final int option = i;
                    ui.add(panel,ui.button(signal.reason.answer(i),i==0,() ->
                            change(() -> api.parkingReply(signal.id,option),signal.id,false)),9);
                }
            } else {
                ui.add(panel,ui.text("Ваш ответ",13,PhoneLayout.MUTED,false),10);
                ui.add(panel,ui.text(signal.reason.answer(signal.answer),16,PhoneLayout.PURPLE,true),2);
            }
            Button close = ui.button(signal.answer < 0 ? "Закрыть без ответа" : "Завершить диалог",false,
                    () -> change(() -> api.parkingReply(signal.id,-1),signal.id,false));
            close.setBackground(ui.pressed(ui.shape(PhoneLayout.WHITE,12,0)));
            ui.add(panel,close,5);
            ui.add(feed,panel,feed.getChildCount() == 0 ? 0 : 10);
        }
    }

    private void notificationStatus() {
        if (alerts == null) return;
        boolean on = ParkingAlerts.enabled(host);
        alerts.setText(on ? "Выключить сигналы" : "Включить сигналы");
        alertStatus.setText(!on ? "Получайте сигналы и отвечайте без входа в аккаунт. Для push используется Google."
                : ParkingPush.active(host) ? "Push-уведомления включены · Ответить можно прямо из уведомления."
                : ParkingService.running ? "Уведомления включены · Резервная проверка сигналов."
                : "Включена фоновая проверка. Уведомления могут приходить с задержкой.");
    }

    private void checkNotifications() {
        if (checking || disposed || saving || card == null) return;
        ParkingAlerts.channels(host);
        AlertSession grant = ParkingAlerts.forAccount(host, api);
        if (grant == null) {
            report(ParkingCheck.OFF, card.live);
            return;
        }
        checking = true;
        alertStatus.setText("Проверяю связь с сервером…");
        queue.execute(() -> {
            ParkingCheck status;
            Boolean live = null;
            try {
                JSONObject feed = AlertTransport.parking(grant, "events", null);
                live = feed.getBoolean("live");
                boolean configured = feed.optJSONObject("firebase") != null;
                status = ParkingCheck.connection(configured, configured && ParkingPush.hasGoogle(host),
                        feed.optBoolean("ready"), feed.optBoolean("push"), ParkingPush.active(host));
            } catch (AlertTransport.Status error) { status = ParkingCheck.failed(error.value); }
            catch (Exception offline) { status = ParkingCheck.OFFLINE; }
            ParkingCheck outcome = status;
            Boolean active = live;
            main.post(() -> {
                checking = false;
                if (disposed || !visible || card == null) return;
                notificationStatus();
                if (grant != ParkingAlerts.forAccount(host, api)) {
                    warning("Настройки изменились. Повторите проверку.");
                    return;
                }
                report(outcome, active == null ? card.live : active);
            });
        });
    }

    private void report(ParkingCheck status, boolean live) {
        boolean enabled = ParkingAlerts.available(host);
        NotificationManager manager = host.getSystemService(NotificationManager.class);
        NotificationChannel channel = manager.getNotificationChannel(ParkingAlerts.CHANNEL);
        boolean quiet = channel != null && (channel.getSound() == null
                || channel.getImportance() < NotificationManager.IMPORTANCE_DEFAULT);
        AlertDialog.Builder dialog = new AlertDialog.Builder(host).setTitle("Проверка уведомлений")
                .setMessage(status.explain(enabled, quiet, live, ParkingService.running))
                .setNegativeButton("Закрыть", null)
                .setNeutralButton("Настройки", (d, which) -> {
                    String page = manager.areNotificationsEnabled() ? Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS
                            : Settings.ACTION_APP_NOTIFICATION_SETTINGS;
                    try {
                        host.startActivity(new Intent(page).putExtra(Settings.EXTRA_APP_PACKAGE, host.getPackageName())
                                .putExtra(Settings.EXTRA_CHANNEL_ID, ParkingAlerts.CHANNEL));
                    } catch (android.content.ActivityNotFoundException e) {
                        warning("Откройте настройки уведомлений Твина в Android.");
                    }
                });
        if (enabled) dialog.setPositiveButton("Проба", (d, which) -> {
            if (!disposed && !ParkingAlerts.preview(host)) warning("Android не разрешил показать уведомление.");
        });
        dialog.show();
    }

    private void toggleAlerts() {
        if (saving || disposed) return;
        if (ParkingAlerts.enabled(host)) {
            ParkingAlerts.disable(host);
            notificationStatus();
            return;
        }
        ParkingAlerts.channels(host);
        if (Build.VERSION.SDK_INT >= 33 && host.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            host.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},ALERTS);
        } else permission();
    }

    void permission() {
        if (disposed || saving || card == null) return;
        if (!ParkingAlerts.available(host)) {
            new AlertDialog.Builder(host).setTitle("Сигналы с парковки")
                    .setMessage("Разрешите уведомления Твина и канал «Парковка», затем включите сигналы.")
                    .setNegativeButton("Отмена",null)
                    .setPositiveButton("Настройки",(dialog,which) -> host.startActivity(
                            new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,host.getPackageName())))
                    .show();
            return;
        }
        if (alerts != null) alerts.setEnabled(false);
        ParkingAlerts.enable(host.getApplicationContext(),api,error -> {
            if (disposed) return;
            if (alerts != null) alerts.setEnabled(true);
            if (!error.isEmpty()) warning(error);
            notificationStatus();
        });
    }

    private void save(ParkingData.Card pass) {
        if (disposed || saving) return;
        exporting = pass;
        try {
            host.startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/pdf").putExtra(Intent.EXTRA_TITLE,"Twin-Parking.pdf"),EXPORT);
        } catch (RuntimeException unavailable) {
            exporting = null;
            warning("Сохранение недоступно. Попробуйте выбрать PDF через «Печать».");
        }
    }

    void saveResult(Uri uri) {
        ParkingData.Card pass = exporting;
        exporting = null;
        if (uri == null) return;
        if (pass == null || pass != card || !api.hasSession() || !"content".equals(uri.getScheme())) {
            warning("Карточка изменилась. Выберите файл заново.");
            return;
        }
        queue.execute(() -> {
            try (OutputStream out = host.getContentResolver().openOutputStream(uri,"wt")) {
                if (out == null) throw new IOException();
                ParkingPass.export(out,pass);
            } catch (IOException | RuntimeException error) {
                main.post(() -> { if (!disposed) warning("PDF не сохранён. Проверьте место и доступ к файлу."); });
                return;
            }
            main.post(() -> { if (!disposed) Toast.makeText(host,"Карточка сохранена",Toast.LENGTH_SHORT).show(); });
        });
    }
}
