package ru.ukrytie.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class AppBindingsActivity extends Activity {
    private interface Request { JSONObject run() throws ApiClient.ApiException; }

    private final ExecutorService queue = Executors.newSingleThreadExecutor();
    private PhoneLayout ui;
    private ApiClient api;
    private String cardId, label;
    private boolean pending;
    private JSONArray bound = new JSONArray();

    @Override public void onCreate(Bundle ignored) {
        super.onCreate(null);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        api = FillAccount.current(this);
        cardId = getIntent().getStringExtra("identity_id");
        label = getIntent().getStringExtra("label");
        if (api == null || cardId == null || label == null) { finish(); return; }
        load();
    }

    private void screen() {
        ui = new PhoneLayout(this, this::finish, null);
        ui.heading("Приложения для входа");
        ui.add(ui.body, ui.text(label, 18, PhoneLayout.INK, true), 8);
    }

    private void load() {
        screen();
        execute(() -> api.autofillBindings(cardId), result -> {
            bound = result.optJSONArray("items");
            display("");
        });
    }

    private void display(String error) {
        screen();
        ui.add(ui.body, ui.text("Выберите приложения, в которых Android может предложить логин и пароль этой карточки.",
                15, PhoneLayout.MUTED, false), 6);
        ui.add(ui.body, ui.button("Добавить приложение", true, this::choose), 16);
        if (bound != null) for (int i = 0; i < bound.length(); i++) {
            JSONObject item = bound.optJSONObject(i);
            if (item == null) continue;
            String pkg = item.optString("package_name"), digest = item.optString("cert_sha256");
            LinearLayout panel = ui.panel();
            String name = applicationLabel(pkg);
            ui.add(panel, ui.text(name, 16, PhoneLayout.INK, true), 0);
            if (!name.equals(pkg)) ui.add(panel, ui.text(pkg, 14, PhoneLayout.MUTED, false), 3);
            ui.add(panel, ui.text("Подпись " + fingerprintLabel(digest), 13, PhoneLayout.MUTED, false), 3);
            String installed = FillTarget.signer(this, pkg);
            if (installed == null || !installed.equals(digest)) {
                ui.add(panel, ui.text("На телефоне нет приложения с этой подписью.", 14, PhoneLayout.MUTED, false), 4);
            }
            ui.add(panel, ui.button("Убрать привязку", false, () -> confirm(pkg, digest, false)), 8);
        }
        if (!error.isEmpty()) {
            ui.error(error);
            ui.add(ui.body, ui.button("Обновить список", false, this::load), 8);
        }
    }

    private void execute(Request request, java.util.function.Consumer<JSONObject> success) {
        if (pending || isFinishing()) return;
        if (FillAccount.current(this) != api) { finish(); return; }
        pending = true;
        ui.progress.setVisibility(View.VISIBLE);
        queue.execute(() -> {
            try {
                JSONObject result = request.run();
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    pending = false;
                    if (FillAccount.current(this) != api) { finish(); return; }
                    success.accept(result);
                });
            } catch (ApiClient.ApiException e) {
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    pending = false;
                    if (FillAccount.current(this) != api) {
                        Toast.makeText(this, "Войдите в Укрытие ещё раз.", Toast.LENGTH_SHORT).show();
                        finish();
                    } else if ("STEP_UP_REQUIRED".equals(e.code) || "BAD_CREDENTIALS".equals(e.code)
                            || "MFA_REQUIRED".equals(e.code) || "INVALID_MFA".equals(e.code)) {
                        screen();
                        ui.error(e.getMessage());
                        FillUnlockForm.show(ui, (password, code) -> execute(() -> api.stepUp(password, code), ok -> load()));
                    } else display(e.getMessage());
                });
            }
        });
    }

    private String applicationLabel(String pkg) {
        try {
            String raw = getPackageManager().getApplicationLabel(getPackageManager().getApplicationInfo(pkg, 0)).toString();
            String text = raw.replaceAll("[\\p{Cntrl}\\p{Cf}]", "").trim();
            return text.isEmpty() ? pkg : text.substring(0, Math.min(64, text.length()));
        } catch (android.content.pm.PackageManager.NameNotFoundException missing) { return pkg; }
    }

    private static String fingerprintLabel(String digest) {
        return digest.length() == 64 ? digest.substring(0, 12) + "…" + digest.substring(52) : digest;
    }

    private void choose() {
        if (pending) return;
        Intent launchers = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        Set<String> seen = new HashSet<>();
        List<String> packages = new ArrayList<>();
        for (ResolveInfo resolved : getPackageManager().queryIntentActivities(launchers, 0)) {
            String pkg = resolved.activityInfo.packageName;
            if (!pkg.equals(getPackageName()) && !pkg.equals(FillTarget.CHROME) && !pkg.equals(FillTarget.FIREFOX)
                    && seen.add(pkg)) packages.add(pkg);
        }
        android.util.ArrayMap<String, String> labels = new android.util.ArrayMap<>();
        for (String pkg : packages) labels.put(pkg, applicationLabel(pkg));
        Collections.sort(packages, (a, b) -> {
            int order = labels.get(a).compareToIgnoreCase(labels.get(b));
            return order == 0 ? a.compareTo(b) : order;
        });
        if (packages.isEmpty()) { ui.error("Android не нашёл доступных приложений."); return; }
        String[] rows = new String[packages.size()];
        for (int i = 0; i < rows.length; i++) rows[i] = labels.get(packages.get(i)) + "\n" + packages.get(i);
        new AlertDialog.Builder(this).setTitle("Выберите приложение").setItems(rows, (dialog, index) -> {
            String pkg = packages.get(index);
            String cert = FillTarget.signer(this, pkg);
            if (cert == null) { ui.error("Не удалось проверить подпись приложения."); return; }
            confirm(pkg, cert, true);
        }).setNegativeButton("Отмена", null).show();
    }

    private void confirm(String pkg, String cert, boolean bind) {
        if (pending) return;
        String message = bind ? "Разрешить приложению получать логин и пароль после вашего выбора карточки?"
                : "Убрать эту карточку из предложений для приложения?";
        new AlertDialog.Builder(this).setTitle(applicationLabel(pkg))
                .setMessage(message + "\n\n" + pkg + "\nSHA-256: " + cert)
                .setNegativeButton("Отмена", null).setPositiveButton(bind ? "Привязать" : "Убрать", (dialog, which) -> {
                    if (bind && !TextUtils.equals(cert, FillTarget.signer(this, pkg))) {
                        ui.error("Подпись изменилась. Выберите приложение ещё раз.");
                        return;
                    }
                    JSONObject target = FillTarget.nativeTarget(pkg, cert);
                    execute(() -> api.changeAppBinding(target, cardId, bind), ok -> load());
                }).show();
    }

    @Override protected void onDestroy() {
        queue.shutdownNow();
        super.onDestroy();
    }
}
