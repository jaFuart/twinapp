package ru.ukrytie.mobile;

import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.time.LocalDate;
import java.time.YearMonth;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

final class RenewalOverview {
    private static final int LIGHT = 0xfff0eaff;
    private static final int PAGE = 12;
    private final PhoneLayout ui;
    private final RenewalScreen.State state;
    private final RenewalScreen screen;
    private final LocalDate today;
    private LinearLayout alertsPanel;

    RenewalOverview(PhoneLayout ui, RenewalScreen.State state, RenewalScreen screen) {
        this.ui = ui;
        this.state = state;
        this.screen = screen;
        today = LocalDate.now();
    }

    void draw() {
        ImageButton bell = new ImageButton(ui.activity);
        bell.setImageResource(R.drawable.ic_renewal_bell);
        bell.setBackground(ui.pressed(ui.shape(PhoneLayout.TINT, 24, 0)));
        bell.setContentDescription("Настройки напоминаний");
        bell.setOnClickListener(v -> {
            if (alertsPanel != null) ui.scroll.smoothScrollTo(0, alertsPanel.getTop());
        });
        ui.heading("Подписки", state.rows == null ? null : bell);
        if (state.rows == null) {
            if (!state.busy) ui.add(ui.body, ui.button("Обновить календарь", true, screen::refresh), 14);
            return;
        }
        Renewal.Month month = new Renewal.Month(state.rows, state.month);
        summary(month);
        ui.add(ui.body, ui.button("Добавить подписку", true, () -> screen.edit(null)), 14);
        tabs();
        if (state.rows.isEmpty()) {
            empty("Когда следующий платёж?", "Добавьте сервис, сумму и дату. Твин посчитает расходы и напомнит о платеже.");
        } else if (state.all) {
            all();
        } else {
            calendar(month);
        }
        alerts();
        ui.add(ui.body, ui.button("Обновить календарь", false, screen::refresh), 12);
        ui.add(ui.body, ui.text("Записи общие с веб-кабинетом. Суммы в календаре плановые. Твин не снимает деньги.",
                13, PhoneLayout.MUTED, false), 12);
    }

    private void tabs() {
        boolean narrow = ui.activity.getResources().getConfiguration().screenWidthDp < 350
                || ui.activity.getResources().getConfiguration().fontScale > 1.2f;
        LinearLayout group = narrow ? ui.column() : ui.row();
        group.setPadding(ui.dp(4), ui.dp(4), ui.dp(4), ui.dp(4));
        group.setBackground(ui.shape(PhoneLayout.TINT, 15, 0));
        for (boolean all : new boolean[] {false, true}) {
            boolean selected = all == state.all;
            Button tab = ui.button(all ? "Все подписки" : "Календарь", false, () -> select(all));
            tab.setSelected(selected);
            tab.setTextColor(selected ? PhoneLayout.PURPLE : PhoneLayout.MUTED);
            tab.setBackground(ui.pressed(ui.shape(selected ? PhoneLayout.WHITE : PhoneLayout.TINT, 12, 0)));
            if (narrow) ui.add(group, tab, 0);
            else group.addView(tab, new LinearLayout.LayoutParams(0, PhoneLayout.WRAP, 1f));
        }
        ui.add(ui.body, group, 12);
    }

    private void select(boolean all) {
        if (state.all == all) return;
        state.all = all;
        state.limit = PAGE;
        screen.render(true);
    }

    private void move(YearMonth month) {
        if (month.getYear() < 2000 || month.getYear() > 2199) return;
        state.month = month;
        state.limit = PAGE;
        state.all = false;
        screen.render(true);
    }

    private void summary(Renewal.Month month) {
        LinearLayout hero = ui.column();
        GradientDrawable bg = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[] {0xff684cd0, 0xff5338ae});
        bg.setCornerRadius(ui.dp(20));
        hero.setBackground(bg);
        hero.setPadding(ui.dp(16), ui.dp(14), ui.dp(16), ui.dp(16));
        ui.add(ui.body, hero, 12);
        LinearLayout nav = ui.row();
        nav.setGravity(Gravity.CENTER_VERTICAL);
        String name = Renewal.MONTH.format(state.month);
        name = name.substring(0, 1).toUpperCase(Renewal.RU) + name.substring(1);
        nav.addView(arrow("‹", "Предыдущий месяц", -1));
        TextView title = ui.text(name, 18, PhoneLayout.WHITE, true);
        title.setGravity(Gravity.CENTER);
        nav.addView(title, new LinearLayout.LayoutParams(0, PhoneLayout.WRAP, 1));
        nav.addView(arrow("›", "Следующий месяц", 1));
        ui.add(hero, nav, 0);
        TextView amount = ui.text(Renewal.money(month.total), 32, PhoneLayout.WHITE, true);
        amount.setMaxLines(1);
        amount.setAutoSizeTextTypeUniformWithConfiguration(14, 32, 1, android.util.TypedValue.COMPLEX_UNIT_SP);
        ui.add(hero, amount, 10);
        ui.add(hero, ui.text("Платежей по плану · " + month.charges.size(), 14, LIGHT, false), 2);
        if (!month.charges.isEmpty()) bars(hero, month.days);
        YearMonth current = YearMonth.from(today);
        if (!current.equals(state.month)) {
            Button reset = ui.button("Текущий месяц", false, () -> move(current));
            reset.setBackground(ui.pressed(ui.shape(0x28ffffff, 12, 0)));
            reset.setTextColor(PhoneLayout.WHITE);
            ui.add(hero, reset, 12);
        }
    }

    private Button arrow(String symbol, String label, int delta) {
        YearMonth target = state.month.plusMonths(delta);
        Button arrow = ui.button(symbol, false, () -> move(target));
        arrow.setContentDescription(label);
        arrow.setTextColor(PhoneLayout.WHITE);
        arrow.setTextSize(25);
        arrow.setPadding(0, 0, 0, ui.dp(3));
        arrow.setBackground(ui.pressed(ui.shape(0x20ffffff, 24, 0)));
        arrow.setLayoutParams(new LinearLayout.LayoutParams(ui.dp(48), ui.dp(48)));
        arrow.setEnabled(target.getYear() >= 2000 && target.getYear() <= 2199);
        if (!arrow.isEnabled()) arrow.setAlpha(.4f);
        return arrow;
    }

    private void bars(LinearLayout hero, long[] days) {
        LinearLayout graph = ui.row();
        graph.setGravity(Gravity.BOTTOM);
        graph.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        long peak = 1;
        for (long day : days) peak = Math.max(peak, day);
        for (long day : days) {
            View bar = new View(ui.activity);
            bar.setBackground(ui.shape(day == 0 ? 0x55ffffff : LIGHT, 3, 0));
            int height = day == 0 ? 4 : 9 + (int)(day * 28 / peak);
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, ui.dp(height), 1f);
            p.setMarginStart(ui.dp(1));
            p.setMarginEnd(ui.dp(1));
            graph.addView(bar, p);
        }
        ui.add(hero, graph, 18);
        LinearLayout scale = ui.row();
        scale.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        for (int i = 0; i < 3; i++) {
            TextView mark = ui.text(i == 0 ? "1" : i == 1 ? "15" : Integer.toString(days.length), 12, LIGHT, false);
            mark.setGravity(i == 0 ? Gravity.START : i == 1 ? Gravity.CENTER : Gravity.END);
            scale.addView(mark, new LinearLayout.LayoutParams(0, PhoneLayout.WRAP, 1f));
        }
        ui.add(hero, scale, 4);
    }

    private void calendar(Renewal.Month month) {
        if (state.month.equals(YearMonth.from(today))) {
            List<Renewal.Charge> soon = Renewal.upcoming(state.rows, today);
            if (!soon.isEmpty() && (month.charges.isEmpty()
                    || !month.charges.get(0).due.equals(soon.get(0).due))) {
                Renewal.Charge nearest = soon.get(0);
                String title = "Ближайший платёж · " + date(nearest.due);
                ui.item(title, nearest.row.name + " · " + Renewal.money(nearest.row.amount),
                        soon.size() == 1 ? "" : "Скоро к оплате · " + soon.size(),
                        true, () -> screen.edit(nearest.row));
            }
        }
        if (month.charges.isEmpty()) {
            empty("На этот месяц платежей нет", "Выберите другой месяц или откройте все подписки, включая приостановленные.");
            return;
        }
        LocalDate previous = null;
        for (int i = 0; i < Math.min(month.charges.size(), state.limit); i++) {
            Renewal.Charge charge = month.charges.get(i);
            if (!charge.due.equals(previous)) {
                previous = charge.due;
                ui.add(ui.body, ui.text(date(previous), 16, PhoneLayout.INK, true), 18);
            }
            row(charge.row, charge.row.period.label);
        }
        more(month.charges.size());
    }

    private String date(LocalDate date) {
        return date.equals(today) ? "Сегодня" : date.equals(today.plusDays(1)) ? "Завтра" : Renewal.SHORT.format(date);
    }

    private void all() {
        List<Renewal> sorted = new ArrayList<>(state.rows);
        sorted.sort(Comparator.comparing((Renewal row) -> row.next(today), Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(row -> row.name, String.CASE_INSENSITIVE_ORDER));
        for (int i = 0; i < Math.min(sorted.size(), state.limit); i++) {
            Renewal row = sorted.get(i);
            LocalDate next = row.next(today);
            String status = !row.active ? "На паузе" : next == null ? "Дата прошла" : Renewal.DATE.format(next);
            row(row, status + " · " + row.period.label);
        }
        more(sorted.size());
    }

    private void row(Renewal row, String info) {
        String card = row.cardName;
        if (!row.last4.isEmpty()) card += (card.isEmpty() ? "" : " ") + "•• " + row.last4;
        ui.item(row.name, Renewal.money(row.amount) + (card.isEmpty() ? "" : " · " + card), info,
                row.active, () -> screen.edit(row));
    }

    private void more(int total) {
        if (total > state.limit) ui.add(ui.body, ui.button("Показать ещё", false, () -> {
            state.limit += PAGE;
            screen.render(false);
        }), 8);
    }

    private void empty(String title, String detail) {
        LinearLayout box = ui.panel();
        ui.add(box, ui.text(title, 18, PhoneLayout.INK, true), 0);
        ui.add(box, ui.text(detail, 15, PhoneLayout.MUTED, false), 6);
    }

    private void alerts() {
        LinearLayout box = ui.panel();
        alertsPanel = box;
        boolean enabled = RenewalAlerts.enabled(ui.activity);
        boolean blocked = !RenewalAlerts.canShow(ui.activity);
        String status = enabled ? (blocked ? " · заблокированы" : " · включены") : "";
        ui.add(box, ui.text("Напоминания" + status, 18, PhoneLayout.INK, true), 0);
        ui.add(box, ui.text("На этом телефоне около 09:00 по местному времени. Без названий и сумм. "
                + "После изменений на сайте обновите календарь. Без связи расписание действует 90 дней.",
                14, PhoneLayout.MUTED, false), 6);
        if (enabled && blocked)
            ui.add(box, ui.button("Настройки Android", true, screen::settings), 12);
        ui.add(box, ui.button(enabled ? "Выключить напоминания" : "Включить напоминания",
                false, screen::toggle), 12);
    }
}
