package ru.ukrytie.mobile;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.res.ColorStateList;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.text.method.DigitsKeyListener;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.UUID;
import java.util.function.Consumer;

/** In-memory draft retained across rotation, never written to Android saved state. */
final class RenewalEditor {
    static final class Draft {
        final Renewal original;
        final String key = UUID.randomUUID().toString();
        String name = "", amount = "", notice = "3", identity = "", cardName = "", last4 = "";
        LocalDate first = LocalDate.now();
        Renewal.Period period = Renewal.Period.MONTH;
        boolean active = true;
        boolean showCard;
        Draft(Renewal row) {
            original = row;
            if (row == null) return;
            name = row.name;
            amount = Renewal.decimal(row.amount);
            notice = Integer.toString(row.noticeDays);
            identity = row.identity;
            first = row.first;
            period = row.period;
            cardName = row.cardName;
            last4 = row.last4;
            showCard = !last4.isEmpty() || !cardName.isEmpty();
            active = row.active;
        }
        Renewal value() {
            if (!notice.matches("[0-9]{1,2}") || Integer.parseInt(notice) > 30)
                throw new IllegalArgumentException("Напоминание можно настроить за 0–30 дней.");
            return new Renewal(original == null ? "" : original.id, original == null ? 0 : original.version,
                    name.trim(), Renewal.kopecks(amount), first, period, Integer.parseInt(notice), identity,
                    cardName.trim(), last4.trim(), active);
        }
        boolean changed() {
            Draft saved = new Draft(original);
            return !name.equals(saved.name) || !amount.equals(saved.amount) || !notice.equals(saved.notice)
                    || !identity.equals(saved.identity) || !first.equals(saved.first) || period != saved.period
                    || !cardName.equals(saved.cardName) || !last4.equals(saved.last4) || active != saved.active;
        }
    }

    private static final int TEXT = InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS;
    private static final int NUMBER = InputType.TYPE_CLASS_NUMBER;
    private final PhoneLayout ui;
    private final Draft draft;
    private final RenewalScreen screen;
    private Button date, interval, identity, cardToggle;
    private TextView estimate, validation;
    private EditText name, amount, lead, card, digits;

    RenewalEditor(PhoneLayout ui, Draft draft, RenewalScreen screen) {
        this.ui = ui;
        this.draft = draft;
        this.screen = screen;
    }

    void draw() {
        ui.heading(draft.original == null ? "Новая подписка" : "Изменить подписку");
        LinearLayout form = ui.panel();
        form.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        name = field(form, "Сервис", "Например, онлайн-кинотеатр", TEXT, draft.name, s -> draft.name = s);
        amount = field(form, "Сумма, ₽", "299,90", NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL,
                draft.amount, s -> draft.amount = s);
        amount.setKeyListener(DigitsKeyListener.getInstance("0123456789,."));
        caption(form, "Первый платёж");
        date = ui.button(Renewal.DATE.format(draft.first), false, this::dateDialog);
        ui.add(form, date, 6);
        caption(form, "Повторять");
        interval = ui.button(draft.period.label, false, this::intervalDialog);
        ui.add(form, interval, 6);
        lead = field(form, "За сколько дней напомнить", "От 0 до 30", NUMBER, draft.notice, s -> draft.notice = s);
        ui.add(form, ui.text("0 — в день платежа. Напоминания включаются в календаре.", 13, PhoneLayout.MUTED, false), 6);
        CheckBox active = new CheckBox(ui.activity);
        active.setText("Учитывать в календаре");
        active.setTextSize(15);
        active.setTextColor(PhoneLayout.INK);
        active.setButtonTintList(ColorStateList.valueOf(PhoneLayout.PURPLE));
        active.setChecked(draft.active);
        active.setMinHeight(ui.dp(48));
        active.setOnCheckedChangeListener((button, checked) -> { draft.active = checked; estimate(); });
        ui.add(form, active, 8);
        estimate = ui.text("", 14, PhoneLayout.PURPLE, true);
        ui.add(form, estimate, 2);
        estimate();

        LinearLayout extra = ui.panel();
        extra.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        ui.add(extra, ui.text("Маска и карта", 17, PhoneLayout.INK, true), 0);
        ui.add(extra, ui.text("По желанию. Твин не проводит платежи.", 14, PhoneLayout.MUTED, false), 4);
        identity = ui.button(screen.maskLabel(draft.identity), false, screen::pickMask);
        ui.add(extra, identity, 10);
        LinearLayout cardFields = ui.column();
        cardToggle = ui.button("Указать карту", false, () -> {
            draft.showCard = true;
            cardFields.setVisibility(View.VISIBLE);
            cardToggle.setVisibility(View.GONE);
        });
        cardToggle.setVisibility(draft.showCard ? View.GONE : View.VISIBLE);
        ui.add(extra, cardToggle, 8);
        cardFields.setVisibility(draft.showCard ? View.VISIBLE : View.GONE);
        ui.add(extra, cardFields, 14);
        ui.add(cardFields, ui.text("Только название и последние 4 цифры. Не вводите полный номер, срок действия или код.",
                14, PhoneLayout.MUTED, false), 0);
        card = field(cardFields, "Название карты", "Например, основная", TEXT, draft.cardName, s -> draft.cardName = s);
        digits = field(cardFields, "Последние 4 цифры", "0000", NUMBER, draft.last4, s -> draft.last4 = s);

        validation = ui.text("", 15, PhoneLayout.INK, true);
        validation.setVisibility(View.GONE);
        ui.add(ui.body, validation, 12);
        ui.add(ui.body, ui.button("Сохранить", true, this::save), 14);
        ui.add(ui.body, ui.button("Отмена", false, screen::back), 8);
        if (draft.original != null)
            ui.add(ui.body, ui.button("Удалить запись", false, this::deleteDialog), 8);
        ui.add(ui.body, ui.text("Пауза и удаление меняют только календарь. Для отмены подписки обратитесь в сам сервис.",
                14, PhoneLayout.MUTED, false), 12);
    }

    void showMask() { identity.setText(screen.maskLabel(draft.identity)); }

    private void caption(LinearLayout form, String label) {
        ui.add(form, ui.text(label, 14, PhoneLayout.INK, true), 14);
    }

    private EditText field(LinearLayout form, String label, String hint, int type, String initial, Consumer<String> change) {
        EditText view = ui.input(form, label, hint, type);
        view.setText(initial);
        view.setSelection(view.length());
        view.setImeOptions(android.view.inputmethod.EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        view.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) { change.accept(s.toString()); }
        });
        return view;
    }

    private void estimate() {
        LocalDate due = draft.period.next(draft.first, LocalDate.now());
        estimate.setText(!draft.active ? "На паузе · без напоминаний"
                : due == null ? "Дата уже прошла" : "Ближайший платёж · " + Renewal.DATE.format(due));
    }

    private void dateDialog() {
        LocalDate d = draft.first;
        DatePickerDialog dialog = new DatePickerDialog(ui.activity, (picker, year, month, day) -> {
            draft.first = LocalDate.of(year, month + 1, day);
            date.setText(Renewal.DATE.format(draft.first));
            estimate();
        }, d.getYear(), d.getMonthValue() - 1, d.getDayOfMonth());
        ZoneId zone = ZoneId.systemDefault();
        dialog.getDatePicker().setMinDate(LocalDate.of(2000, 1, 1).atStartOfDay(zone).toInstant().toEpochMilli());
        dialog.getDatePicker().setMaxDate(LocalDate.of(2200, 1, 1).atStartOfDay(zone).toInstant().toEpochMilli() - 1);
        dialog.show();
    }

    private void intervalDialog() {
        Renewal.Period[] periods = Renewal.Period.values();
        String[] names = new String[periods.length];
        for (int i = 0; i < names.length; i++) names[i] = periods[i].label;
        new AlertDialog.Builder(ui.activity).setTitle("Как часто повторять?")
                .setSingleChoiceItems(names, draft.period.ordinal(), (dialog, index) -> {
                    draft.period = periods[index];
                    interval.setText(draft.period.label);
                    estimate();
                    dialog.dismiss();
                }).setNegativeButton("Отмена", null).show();
    }

    private void save() {
        if (!Renewal.validName(draft.name.trim())) {
            name.setError("Укажите название до 80 символов без номера карты.");
            name.requestFocus();
        } else if (Renewal.kopecks(draft.amount) < 1) {
            amount.setError("От 0,01 до 9 999 999,99 ₽. Укажите не более двух знаков после запятой.");
            amount.requestFocus();
        } else if (!draft.notice.matches("[0-9]{1,2}") || Integer.parseInt(draft.notice) > 30) {
            lead.setError("От 0 до 30 дней.");
            lead.requestFocus();
        } else if (!Renewal.validCardName(draft.cardName.trim())) {
            card.setError("До 40 символов без номера карты и кода.");
            card.requestFocus();
        } else if (!draft.last4.isEmpty() && !draft.last4.matches("[0-9]{4}")) {
            digits.setError("Оставьте пустым или укажите ровно четыре цифры.");
            digits.requestFocus();
        } else {
            try { screen.save(draft.value(), draft.key); }
            catch (IllegalArgumentException error) {
                validation.setText(error.getMessage());
                validation.setVisibility(View.VISIBLE);
            }
        }
    }

    private void deleteDialog() {
        new AlertDialog.Builder(ui.activity).setTitle("Удалить запись?")
                .setMessage("«" + draft.original.name + "» исчезнет из календаря на всех устройствах. Сам сервис продолжит списывать оплату.")
                .setPositiveButton("Удалить", (d, which) -> screen.remove(draft.original))
                .setNegativeButton("Отмена", null).show();
    }
}
