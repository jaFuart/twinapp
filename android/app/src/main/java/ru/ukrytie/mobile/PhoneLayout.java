package ru.ukrytie.mobile;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

/** Native controls shared by the phone's screens. All dimensions below are in dp. */
final class PhoneLayout {
    static final int PAPER = 0xfff7f7fa, INK = 0xff292633, MUTED = 0xff655f72;
    static final int LINE = 0xffdfdce7, PURPLE = 0xff6549c5, TINT = 0xffefeafa, WHITE = Color.WHITE;
    static final int WIDE = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    final Activity activity;
    final LinearLayout body;
    final ScrollView scroll;
    final ProgressBar progress;
    final TextView notice;

    PhoneLayout(Activity activity, Runnable back, Runnable logout) {
        this.activity = activity;
        LinearLayout outer = column();
        outer.setFitsSystemWindows(true);
        outer.setSaveFromParentEnabled(false);
        outer.setBackgroundColor(PAPER);
        outer.setFocusableInTouchMode(true);
        LinearLayout bar = row();
        bar.setPadding(dp(10), 0, dp(10), 0);
        bar.setBackgroundColor(WHITE);
        if (back != null) {
            Button backButton = button("‹", false, back);
            backButton.setTextSize(32);
            backButton.setContentDescription("Назад");
            backButton.setMinWidth(0);
            backButton.setMinimumWidth(0);
            backButton.setPadding(0, 0, 0, dp(3));
            backButton.setBackground(pressed(shape(WHITE, 12, 0)));
            bar.addView(backButton, dp(48), dp(48));
        }
        ImageView mark = new ImageView(activity);
        mark.setImageDrawable(activity.getApplicationInfo().loadIcon(activity.getPackageManager()));
        mark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams logoParams = new LinearLayout.LayoutParams(dp(34), dp(34));
        logoParams.setMarginStart(dp(back == null ? 8 : 2));
        bar.addView(mark, logoParams);
        TextView wordmark = text("Твин", 19, INK, true);
        wordmark.setPadding(dp(9), 0, 0, 0);
        bar.addView(wordmark, new LinearLayout.LayoutParams(0, WRAP, 1));
        if (logout != null) {
            Button exit = button("Выйти", false, logout);
            exit.setBackground(pressed(shape(WHITE, 12, 0)));
            bar.addView(exit);
        }
        outer.addView(bar, WIDE, dp(64));
        View divider = new View(activity);
        divider.setBackgroundColor(LINE);
        outer.addView(divider, WIDE, dp(1));
        progress = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true);
        progress.setIndeterminateTintList(ColorStateList.valueOf(PURPLE));
        progress.setVisibility(View.INVISIBLE);
        outer.addView(progress, WIDE, dp(3));

        scroll = new ScrollView(activity);
        scroll.setFillViewport(true);
        body = column();
        int width = activity.getResources().getDisplayMetrics().widthPixels;
        int sides = Math.max(dp(20), (width - dp(560)) / 2);
        body.setPadding(sides, dp(22), sides, dp(32));
        scroll.addView(body, new FrameLayout.LayoutParams(WIDE, WRAP));
        outer.addView(scroll, WIDE, WIDE);
        notice = text("", 15, 0xff8a303b, false);
        notice.setPadding(dp(12), dp(10), dp(12), dp(10));
        notice.setBackground(shape(0xffffecec, 12, 0));
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        notice.setVisibility(View.GONE);
        activity.setContentView(outer);
    }

    int dp(int value) {
        return Math.round(value * activity.getResources().getDisplayMetrics().density);
    }
    LinearLayout column() {
        LinearLayout v = new LinearLayout(activity);
        v.setOrientation(LinearLayout.VERTICAL);
        return v;
    }
    LinearLayout row() {
        LinearLayout v = new LinearLayout(activity);
        v.setOrientation(LinearLayout.HORIZONTAL);
        v.setGravity(Gravity.CENTER_VERTICAL);
        return v;
    }
    GradientDrawable shape(int fill, int radius, int stroke) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(fill);
        bg.setCornerRadius(dp(radius));
        if (stroke != 0) bg.setStroke(dp(1), stroke);
        return bg;
    }
    RippleDrawable pressed(GradientDrawable bg) {
        return new RippleDrawable(ColorStateList.valueOf(0x246549c5), bg, null);
    }
    TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(activity);
        view.setText(value);
        view.setTextColor(color);
        view.setTextSize(size);
        view.setTypeface(Typeface.create(bold ? "sans-serif-medium" : "sans-serif", Typeface.NORMAL));
        if (android.os.Build.VERSION.SDK_INT >= 29)
            view.setBreakStrategy(android.graphics.text.LineBreaker.BREAK_STRATEGY_SIMPLE);
        return view;
    }
    void add(LinearLayout container, View view, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(WIDE, WRAP);
        params.topMargin = dp(gap);
        container.addView(view, params);
    }
    void heading(String title) {
        heading(title, null);
    }
    void heading(String title, View action) {
        TextView h = text(title, 30, INK, true);
        if (android.os.Build.VERSION.SDK_INT >= 28) h.setAccessibilityHeading(true);
        if (action == null) add(body, h, 0);
        else {
            LinearLayout header = row();
            header.addView(h, new LinearLayout.LayoutParams(0, WRAP, 1));
            header.addView(action, dp(48), dp(48));
            add(body, header, 0);
        }
        add(body, notice, 10);
    }
    void pairedButtons(Button first, Button second, int gap, float ratio) {
        android.content.res.Configuration config = activity.getResources().getConfiguration();
        if (config.screenWidthDp < 350 || config.fontScale > 1.2f) {
            add(body, first, gap);
            add(body, second, 8);
            return;
        }
        LinearLayout row = row();
        row.addView(first, new LinearLayout.LayoutParams(0, WIDE, ratio));
        LinearLayout.LayoutParams right = new LinearLayout.LayoutParams(0, WIDE, 1);
        right.setMarginStart(dp(8));
        row.addView(second, right);
        add(body, row, gap);
    }
    LinearLayout panel() {
        LinearLayout card = column();
        card.setPadding(dp(16), dp(16), dp(16), dp(16));
        card.setBackground(shape(WHITE, 16, LINE));
        add(body, card, 14);
        return card;
    }
    Button button(String label, boolean primary, Runnable click) {
        Button btn = new Button(activity);
        btn.setText(label);
        btn.setTextSize(15);
        btn.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        btn.setAllCaps(false);
        btn.setLetterSpacing(0);
        btn.setTextColor(primary ? WHITE : PURPLE);
        btn.setPadding(dp(14), dp(8), dp(14), dp(8));
        btn.setMinHeight(dp(48));
        btn.setMinimumHeight(dp(48));
        btn.setStateListAnimator(null);
        btn.setBackground(pressed(shape(primary ? PURPLE : TINT, 12, 0)));
        btn.setFilterTouchesWhenObscured(true);
        btn.setOnClickListener(v -> click.run());
        return btn;
    }
    EditText input(LinearLayout group, String label, String hint, int type) {
        TextView caption = text(label, 14, INK, true);
        add(group, caption, group.getChildCount() == 0 ? 0 : 14);
        EditText field = new EditText(activity);
        field.setId(View.generateViewId());
        caption.setLabelFor(field.getId());
        field.setSingleLine(true);
        field.setInputType(type);
        field.setTextSize(16);
        field.setTextColor(INK);
        field.setHintTextColor(MUTED);
        field.setHint(hint);
        field.setMinHeight(dp(50));
        field.setPadding(dp(12), dp(8), dp(12), dp(8));
        GradientDrawable focused = shape(WHITE, 10, PURPLE);
        android.graphics.drawable.StateListDrawable bg = new android.graphics.drawable.StateListDrawable();
        bg.addState(new int[]{android.R.attr.state_focused}, focused);
        bg.addState(new int[]{}, shape(WHITE, 10, LINE));
        field.setBackground(bg);
        field.setSaveEnabled(false);
        add(group, field, 6);
        return field;
    }
    void item(String title, String detail, String meta, boolean highlighted, Runnable open) {
        item(body, title, detail, meta, highlighted, open);
    }
    void item(LinearLayout container, String title, String detail, String meta, boolean highlighted, Runnable open) {
        LinearLayout cell = column();
        cell.setPadding(dp(16), dp(14), dp(16), dp(14));
        cell.setBackground(pressed(shape(WHITE, 14, LINE)));
        LinearLayout top = row();
        TextView name = text(title, 17, INK, highlighted);
        name.setMaxLines(2);
        name.setEllipsize(TextUtils.TruncateAt.END);
        top.addView(name, new LinearLayout.LayoutParams(0, WRAP, 1));
        TextView arrow = text("›", 24, MUTED, false);
        arrow.setPadding(dp(8), 0, 0, 0);
        arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        top.addView(arrow);
        add(cell, top, 0);
        if (!detail.isEmpty()) add(cell, text(detail, 14, MUTED, false), 2);
        if (!meta.isEmpty()) add(cell, text(meta, 13, PURPLE, false), 5);
        cell.setContentDescription(title + (detail.isEmpty() ? "" : ". " + detail) + (meta.isEmpty() ? "" : ". " + meta));
        cell.setFocusable(true);
        cell.setOnClickListener(v -> open.run());
        add(container, cell, 9);
    }
    void error(String message) {
        notice.setText(message);
        notice.setVisibility(message.isEmpty() ? View.GONE : View.VISIBLE);
    }
}
