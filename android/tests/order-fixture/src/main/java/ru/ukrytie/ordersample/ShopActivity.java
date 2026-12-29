package ru.ukrytie.ordersample;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Independent offline shop. Posts only predefined examples after a tap. */
public final class ShopActivity extends Activity {
    private static final String CHANNEL = "examples";
    private static final int IRIS = 0xff6549c5;
    private LinearLayout root;
    private NotificationManager manager;
    private TextView status;
    private boolean second;
    private int sent;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(CHANNEL, "Учебные заказы", NotificationManager.IMPORTANCE_LOW));
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.setBackgroundColor(0xfff7f7fa);
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(20), dp(18), dp(20), dp(28));
        scroll.addView(root);
        setContentView(scroll);
        TextView heading = line(getApplicationInfo().loadLabel(getPackageManager()).toString(), 25);
        heading.setTypeface(Typeface.DEFAULT_BOLD);
        line("Выберите этот магазин в ленте Твина. Каждая кнопка ниже отправляет пример обычного уведомления на этот телефон.", 15);
        second = getPreferences(MODE_PRIVATE).getBoolean("second", false);
        status = line(getString(R.string.order, number()), 16);
        status.setTextColor(IRIS);
        button("Заказ оформлен", () -> send("Заказ № " + number() + " оформлен", "Спасибо за покупку", 1));
        button("Заказ в пути", () -> send("Заказ № " + number(), "Ваша посылка уже в пути", 1));
        button("Можно забирать", () -> send("Заказ № " + number() + " готов к выдаче", "Пункт на Лесной, 7", 1));
        button("Электронный чек", () -> send("Электронный чек", "Заказ № " + number() + " на сумму 2 490,50 ₽", 2));
        button("Сменить заказ", () -> {
            second = !second;
            getPreferences(MODE_PRIVATE).edit().putBoolean("second", second).apply();
            status.setText(getString(R.string.order, number()));
        });
        button("Пример с кодом", () -> send("Заказ № " + number() + " готов к выдаче", "Учебный код выдачи 000000", 3));
        button("Пример рекламы", () -> send("Скидка на заказ", "Закажите сегодня", 4));
        line("Код и реклама не должны появиться в ленте. На устройстве нет настоящих заказов этого магазина.", 14);
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
    }

    private String number() { return second ? "782" : "421"; }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private TextView line(String text, int size) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(0xff292633);
        view.setPadding(0, dp(6), 0, dp(6));
        root.addView(view);
        return view;
    }

    private void button(String text, Runnable task) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(15);
        b.setTextColor(0xffffffff);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(IRIS);
        bg.setCornerRadius(dp(12));
        b.setBackground(bg);
        b.setMinHeight(dp(48));
        b.setFilterTouchesWhenObscured(true);
        b.setOnClickListener(v -> task.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(8);
        root.addView(b, lp);
    }

    private void send(String title, String detail, int kind) {
        if (!manager.areNotificationsEnabled() || manager.getNotificationChannel(CHANNEL).getImportance() == 0) {
            startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
            return;
        }
        Notification n = new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.bag)
                .setColor(IRIS)
                .setContentTitle(title).setContentText(detail).setCategory(Notification.CATEGORY_STATUS)
                .setStyle(new Notification.BigTextStyle().bigText(detail)).setOnlyAlertOnce(true).build();
        manager.notify((second ? 10 : 0) + kind, n);
        status.setText(getString(R.string.sent, number(), ++sent));
    }
}
