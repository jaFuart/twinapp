package ru.ukrytie.mobile;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.IntentSender;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.SystemClock;
import android.service.autofill.AutofillService;
import android.service.autofill.Dataset;
import android.service.autofill.FillCallback;
import android.service.autofill.FillContext;
import android.service.autofill.FillRequest;
import android.service.autofill.FillResponse;
import android.service.autofill.SaveCallback;
import android.service.autofill.SaveInfo;
import android.service.autofill.SaveRequest;
import android.view.autofill.AutofillId;
import android.widget.RemoteViews;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.UUID;

public final class UkrytieAutofillService extends AutofillService {
    private static final long LIFETIME_MS = 5 * 60 * 1000L;
    private static final LinkedHashMap<String, Ticket> tickets = new LinkedHashMap<>();

    static final class Ticket {
        final FillForm form;
        final long accountEpoch;
        final String pairing;
        final long expires = SystemClock.elapsedRealtime() + LIFETIME_MS;
        Ticket(Context context, FillForm form) {
            this.form = form;
            accountEpoch = FillAccount.epoch();
            pairing = context.getSharedPreferences("server", Context.MODE_PRIVATE).getString("connection", "");
        }
        boolean valid() { return SystemClock.elapsedRealtime() < expires; }
        boolean valid(Context context) {
            return valid() && (!form.registration() || (FillAccount.epoch() == accountEpoch
                    && SaveDraft.enabled(context) && !pairing.isEmpty() && pairing.equals(context
                    .getSharedPreferences("server", Context.MODE_PRIVATE).getString("connection", ""))));
        }
    }

    private static synchronized String remember(Context context, FillForm form) {
        tickets.values().removeIf(t -> !t.valid());
        while (tickets.size() >= 12) tickets.remove(tickets.keySet().iterator().next());
        String key = UUID.randomUUID().toString();
        tickets.put(key, new Ticket(context, form));
        return key;
    }

    static synchronized Ticket take(String key) {
        Ticket result = tickets.remove(key);
        return result != null && result.valid() ? result : null;
    }

    static RemoteViews label(Context ctx, String text) {
        RemoteViews row = new RemoteViews(ctx.getPackageName(), android.R.layout.simple_list_item_1);
        row.setTextViewText(android.R.id.text1, text);
        return row;
    }

    @Override public void onFillRequest(FillRequest request, CancellationSignal cancellation, FillCallback callback) {
        if (cancellation.isCanceled()) return;
        List<FillContext> history = request.getFillContexts();
        if (history.isEmpty()) { callback.onSuccess(null); return; }
        try {
            FillForm form = FillForm.from(this, history.get(history.size() - 1).getStructure());
            if (form == null) { callback.onSuccess(null); return; }
            boolean registration = form.registration();
            if (registration && (FillAccount.paired(this) == null || !SaveDraft.enabled(this))) { callback.onSuccess(null); return; }
            String key = remember(this, form);
            Intent unlock = new Intent(this, registration ? RegistrationActivity.class : FillPickerActivity.class)
                    .setAction(registration ? "ru.ukrytie.mobile.REGISTER" : "ru.ukrytie.mobile.PICK_LOGIN")
                    .setData(new Uri.Builder().scheme("ukrytie-fill").authority(registration ? "register" : "login").appendPath(key).build());
            // Android adds its AssistStructure when starting the private Activity. Component, action
            // and one-use URI are fixed; the authoritative target and field IDs stay in this process.
            int flags = PendingIntent.FLAG_ONE_SHOT;
            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
            PendingIntent sender = PendingIntent.getActivity(this, 0, unlock, flags);
            Dataset.Builder suggestion = new Dataset.Builder(label(this, registration ? "Создать адрес и пароль" : "Выбрать карточку Укрытия"))
                    .setValue(form.login, null).setValue(form.password, null);
            if (registration) suggestion.setValue(form.confirmation, null);
            Dataset locked = suggestion.setAuthentication(sender.getIntentSender()).build();
            FillResponse.Builder response = new FillResponse.Builder().addDataset(locked);
            if (!registration && SaveDraft.register(this, key, form)) {
                Bundle state = new Bundle();
                state.putString("save_form", key);
                SaveInfo save = new SaveInfo.Builder(SaveInfo.SAVE_DATA_TYPE_USERNAME | SaveInfo.SAVE_DATA_TYPE_PASSWORD,
                        new AutofillId[] {form.login, form.password})
                        .setFlags(SaveInfo.FLAG_SAVE_ON_ALL_VIEWS_INVISIBLE).build();
                response.setClientState(state).setSaveInfo(save);
            }
            if (cancellation.isCanceled()) { take(key); SaveDraft.discard(key); return; }
            callback.onSuccess(response.build());
        } catch (RuntimeException invalidStructure) { callback.onSuccess(null); }
    }

    @Override public void onSaveRequest(SaveRequest request, SaveCallback callback) {
        Bundle state = request.getClientState();
        String key = state == null ? null : state.getString("save_form");
        List<FillContext> history = request.getFillContexts();
        IntentSender continuation = null;
        try {
            if (key != null && !history.isEmpty()
                    && SaveDraft.accept(this, key, history.get(history.size() - 1).getStructure())) {
                Intent review = new Intent(this, SaveLoginActivity.class)
                        .setData(new Uri.Builder().scheme("ukrytie-save").authority("login").appendPath(key).build())
                        .addFlags(Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS);
                if (Build.VERSION.SDK_INT >= 28) {
                    continuation = PendingIntent.getActivity(this, 0, review,
                            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT).getIntentSender();
                } else {
                    startActivity(review.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                }
            }
        } catch (RuntimeException invalid) {
            SaveDraft.discard(key);
            callback.onFailure("Не удалось открыть сохранение.");
            return;
        }
        if (Build.VERSION.SDK_INT >= 28 && continuation != null) callback.onSuccess(continuation);
        else callback.onSuccess();
    }
}
