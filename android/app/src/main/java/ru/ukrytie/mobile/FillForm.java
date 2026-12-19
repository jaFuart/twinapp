package ru.ukrytie.mobile;

import android.app.assist.AssistStructure;
import android.app.assist.AssistStructure.ViewNode;
import android.content.Context;
import android.os.Build;
import android.text.InputType;
import android.util.Pair;
import android.view.View;
import android.view.ViewStructure;
import android.view.autofill.AutofillId;
import android.view.autofill.AutofillValue;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;

/** Identifies the login form from metadata. Only a system-approved save reads its two input values. */
final class FillForm {
    final FillTarget target;
    final AutofillId login, password, confirmation, webFormId;
    final String webHost, visibleAuthority, activity, actionOrigin;
    final int minimumLength, maximumLength, formMinimum, formMaximum, minAddressLength, maxAddressLength;
    final boolean unsupportedPattern, incompleteSubmission;

    private FillForm(FillTarget target, String activity, Field login, Field password, Field confirmation,
                     AutofillId webFormId, String host, String visible, RegistrationSite submission) {
        this.target = target;
        this.activity = activity;
        this.login = login.id;
        this.password = password.id;
        this.confirmation = confirmation == null ? null : confirmation.id;
        this.webFormId = webFormId;
        webHost = host;
        visibleAuthority = visible;
        actionOrigin = submission == null ? null : submission.actionOrigin;
        incompleteSubmission = submission != null && submission.incomplete;
        formMinimum = confirmation == null ? 0 : Math.max(password.minimum, confirmation.minimum);
        formMaximum = confirmation == null ? 0 : Math.min(password.maximum, confirmation.maximum);
        minimumLength = Math.max(16, formMinimum);
        maximumLength = Math.min(64, formMaximum);
        minAddressLength = confirmation == null ? 0 : login.minimum;
        maxAddressLength = confirmation == null ? 254 : Math.min(254, login.maximum);
        unsupportedPattern = confirmation != null && (password.pattern || confirmation.pattern);
    }

    boolean registration() { return confirmation != null; }

    boolean same(FillForm other) {
        return other != null && target.same(other.target) && activity.equals(other.activity)
                && login.equals(other.login) && password.equals(other.password) && Objects.equals(confirmation, other.confirmation)
                && Objects.equals(webFormId, other.webFormId) && Objects.equals(webHost, other.webHost)
                && Objects.equals(visibleAuthority, other.visibleAuthority) && Objects.equals(actionOrigin, other.actionOrigin)
                && formMinimum == other.formMinimum && formMaximum == other.formMaximum && unsupportedPattern == other.unsupportedPattern
                && incompleteSubmission == other.incompleteSubmission
                && minAddressLength == other.minAddressLength && maxAddressLength == other.maxAddressLength;
    }

    String confirmedOrigin(String entered) {
        String origin = FillTarget.origin(entered);
        if (origin == null || !origin.startsWith("https://") || webHost == null) return null;
        URI uri = URI.create(origin);
        if (!webHost.equalsIgnoreCase(uri.getHost())) return null;
        if (visibleAuthority != null && URI.create(visibleAuthority).getPort() != uri.getPort()) return null;
        if (actionOrigin != null && !actionOrigin.equals(origin)) return null;
        return origin;
    }

    static FillForm from(Context ctx, AssistStructure structure) {
        return parse(ctx, structure, null, null);
    }

    String[] savedValues(Context ctx, AssistStructure structure) {
        String[] result = new String[2];
        return parse(ctx, structure, this, result) == null ? null : result;
    }

    private static String submittedValue(ViewNode field, int limit) {
        AutofillValue value = field.getAutofillValue();
        if (value == null || !value.isText()) return null;
        CharSequence text = value.getTextValue();
        return text != null && text.length() > 0 && text.length() <= limit ? text.toString() : null;
    }

    private static FillForm parse(Context ctx, AssistStructure structure, FillForm expected, String[] values) {
        if (structure == null || structure.getActivityComponent() == null) return null;
        String pkg = structure.getActivityComponent().getPackageName();
        if (pkg.equals(ctx.getPackageName()) || structure.getWindowNodeCount() != 1) return null;
        String signature = FillTarget.signer(ctx, pkg);
        if (signature == null) return null;
        boolean firefox = FillTarget.FIREFOX.equals(pkg), chrome = FillTarget.CHROME.equals(pkg);
        boolean browser = firefox || chrome;
        if (browser && !(firefox ? FillTarget.FIREFOX_SIGNER : FillTarget.CHROME_SIGNER).equals(signature)) return null;
        Scan scan = new Scan(pkg, browser);
        scan.walk(structure.getWindowNodeAt(0).getRootViewNode(), null, null, null, null, false, 0);
        if (scan.failure || browser != scan.web) return null;
        Field user = null, pass = null, again = null;
        for (Field field : scan.fields) {
            if (field.role == Role.LOGIN) {
                if (user != null) return null;
                user = field;
            } else if (pass == null) pass = field;
            else if (again == null) again = field;
            else return null;
        }
        if (user == null || pass == null || user.id.equals(pass.id) || user.group != pass.group) return null;
        if (again == null) {
            if (pass.role != Role.PASSWORD) return null;
        } else {
            if (expected != null || again.group != user.group || again.id.equals(pass.id) || again.id.equals(user.id)) return null;
            if (!user.writable || !pass.writable || !again.writable) return null;
            if (!browser && (user.groupForApp == null || user.groupForApp != pass.groupForApp || user.groupForApp != again.groupForApp)) return null;
            if (!registrationPasswords(pass, again)) return null;
            if (!browser && (RegistrationSite.otherFlow(structure.getActivityComponent().getShortClassName())
                    || RegistrationSite.otherFlow(user.groupForApp.getIdEntry())
                    || RegistrationSite.otherFlow(String.valueOf(structure.getWindowNodeAt(0).getTitle())))) return null;
        }
        String host = null;
        RegistrationSite submission = null;
        AutofillId webFormId = null;
        if (browser) {
            if (user.host == null || !user.host.equals(pass.host) || !"https".equals(user.scheme)
                    || !"https".equals(pass.scheme) || user.group == null) return null;
            if (again != null && (!user.host.equals(again.host) || !"https".equals(again.scheme))) return null;
            host = user.host;
            webFormId = user.group.getAutofillId();
            if (webFormId == null || (scan.address != null && !host.equalsIgnoreCase(URI.create(scan.address).getHost()))) return null;
            if (again != null) {
                if (scan.nestedDocument) return null;
                submission = RegistrationSite.check(user.group.getHtmlInfo(), scan.submitters, host, firefox);
                if (submission == null) return null;
            }
        }
        FillForm form = new FillForm(new FillTarget(pkg, signature), structure.getActivityComponent().getClassName(),
                user, pass, again, webFormId, host, scan.address, submission);
        if (expected != null) {
            if (!expected.same(form)) return null;
            values[0] = submittedValue(user.node, 254);
            values[1] = submittedValue(pass.node, 1024);
            if (values[0] == null || values[0].trim().isEmpty() || values[1] == null) return null;
        }
        return form;
    }

    private static final class Field {
        final AutofillId id;
        final ViewNode node;
        final Role role;
        final String host, scheme;
        final ViewNode group;
        ViewNode groupForApp;
        final int minimum, maximum;
        final boolean pattern, writable;
        Field(ViewNode n, Role role, String host, String scheme, ViewNode group, ViewNode parent) {
            node = n;
            this.id = n.getAutofillId();
            this.role = role;
            this.host = host;
            this.scheme = scheme;
            this.group = group;
            this.groupForApp = parent;
            ViewStructure.HtmlInfo html = n.getHtmlInfo();
            minimum = limit(attr(html, "minlength"), 0);
            int systemMax = Build.VERSION.SDK_INT >= 28 ? n.getMaxTextLength() : -1;
            maximum = Math.min(systemMax < 0 ? Integer.MAX_VALUE : systemMax, limit(attr(html, "maxlength"), Integer.MAX_VALUE));
            pattern = !attr(html, "pattern").isEmpty();
            writable = n.isEnabled() && !hasAttr(html, "readonly") && !hasAttr(html, "disabled")
                    && !(html == null && !n.isFocusable());
        }
        private static int limit(String value, int fallback) {
            if (!value.matches("[0-9]+")) return fallback;
            try { return Integer.parseInt(value); } catch (NumberFormatException large) { return Integer.MAX_VALUE; }
        }
    }

    private static final class Scan {
        final String pkg;
        final boolean browser;
        final List<Field> fields = new ArrayList<>();
        final List<ViewStructure.HtmlInfo> submitters = new ArrayList<>();
        int visited;
        String address, firstHost;
        boolean failure, web, nestedDocument;

        Scan(String pkg, boolean browser) { this.pkg = pkg; this.browser = browser; }

        void walk(ViewNode n, String host, String scheme, ViewNode group, ViewNode parent, boolean inPage, int depth) {
            if (failure) return;
            if (++visited > 2200 || depth > 64) { failure = true; return; }
            ViewStructure.HtmlInfo html = n.getHtmlInfo();
            String tag = html == null || html.getTag() == null ? "" : html.getTag().toLowerCase(Locale.ROOT);
            if ("frame".equals(tag) || "iframe".equals(tag)) nestedDocument = true;
            if (browser && n.isEnabled() && ("button".equals(tag) || "input".equals(tag))) {
                String type = attr(html, "type").toLowerCase(Locale.ROOT);
                if (type.equals("submit") || type.equals("image") || ("button".equals(tag) && !type.equals("button")
                        && !type.equals("reset"))) submitters.add(html);
            }
            if (n.getVisibility() != View.VISIBLE) return;
            String reported = n.getWebDomain();
            inPage |= reported != null || html != null || "android.webkit.WebView".equals(n.getClassName());
            if (inPage) web = true;
            if (reported != null) {
                host = reported.toLowerCase(Locale.ROOT);
                scheme = Build.VERSION.SDK_INT >= 28 ? n.getWebScheme() : null;
                if (firstHost == null) firstHost = host;
                if (!host.equals(firstHost) || !"https".equals(scheme)) { failure = true; return; }
            }
            if (tag.equals("form")) group = n;
            if (browser && !inPage && isAddressBar(n)) {
                String found = address(n);
                if (found != null) {
                    if (address != null && !address.equals(found)) failure = true;
                    address = found;
                } else if (hasText(n.getText()) || hasText(n.getContentDescription())) failure = true;
            }
            int before = fields.size();
            if (n.getAutofillId() != null && n.isEnabled() && (!browser || inPage)
                    && (n.getAutofillType() == View.AUTOFILL_TYPE_TEXT || tag.equals("input"))) {
                Role role = role(n, html);
                if (role != Role.OTHER) {
                    if (browser && reported == null) { failure = true; return; }
                    fields.add(new Field(n, role, host, scheme, group, parent));
                }
            }
            for (int i = 0; i < n.getChildCount() && !failure; i++)
                walk(n.getChildAt(i), host, scheme, group, n, inPage, depth + 1);
            if (!browser && fields.size() == before + 1 && isSingleInputWrapper(n)) {
                Field field = fields.get(before);
                if (field.groupForApp == n) field.groupForApp = parent;
            }
        }

        private boolean isSingleInputWrapper(ViewNode n) {
            String type = n.getClassName();
            return "android.widget.FrameLayout".equals(type) || "androidx.appcompat.widget.ContentFrameLayout".equals(type)
                    || "com.google.android.material.textfield.TextInputLayout".equals(type)
                    || "android.support.design.widget.TextInputLayout".equals(type);
        }

        boolean isAddressBar(ViewNode n) {
            String entry = n.getIdEntry();
            if (entry == null || (n.getIdPackage() != null && !pkg.equals(n.getIdPackage()))) return false;
            if (pkg.equals(FillTarget.CHROME)) return "url_bar".equals(entry);
            return "mozac_browser_toolbar_url_view".equals(entry) || "ADDRESSBAR_URL_BOX".equals(entry);
        }

        static boolean hasText(CharSequence text) { return text != null && text.length() != 0; }

        String address(ViewNode n) {
            CharSequence raw = n.getText();
            if (raw == null || raw.length() == 0) raw = n.getContentDescription();
            if (raw == null || raw.length() > 8192) return null;
            String value = raw.toString().trim();
            // Firefox's address box appends a localized accessibility instruction after the URL.
            int space = value.indexOf(' ');
            if (space >= 0) {
                value = value.substring(0, space);
                if (value.endsWith(".")) value = value.substring(0, value.length() - 1);
            }
            if (value.isEmpty() || value.startsWith("/") || value.startsWith(".")) return null;
            return FillTarget.origin(value.contains("://") ? value : "https://" + value);
        }
    }

    private enum Role { LOGIN, PASSWORD, NEW_PASSWORD, CONFIRM_PASSWORD, OTHER }

    private static boolean registrationPasswords(Field a, Field b) {
        return (a.role == Role.NEW_PASSWORD && (b.role == Role.NEW_PASSWORD || b.role == Role.CONFIRM_PASSWORD))
                || (a.role == Role.CONFIRM_PASSWORD && b.role == Role.NEW_PASSWORD);
    }

    private static String attr(ViewStructure.HtmlInfo html, String name) {
        if (html != null && html.getAttributes() != null)
            for (Pair<String,String> p : html.getAttributes()) if (name.equalsIgnoreCase(p.first)) return p.second == null ? "" : p.second;
        return "";
    }

    private static boolean hasAttr(ViewStructure.HtmlInfo html, String name) {
        if (html != null && html.getAttributes() != null)
            for (Pair<String,String> p : html.getAttributes()) if (name.equalsIgnoreCase(p.first)) return true;
        return false;
    }

    private static Role role(ViewNode node, ViewStructure.HtmlInfo html) {
        StringBuilder semantic = new StringBuilder(" ");
        String[] hints = node.getAutofillHints();
        if (hints != null) for (String hint : hints) semantic.append(hint).append(' ');
        String flags = semantic.append(attr(html, "autocomplete")).append(' ').toString().toLowerCase(Locale.ROOT);
        if (flags.contains("one-time-code") || flags.contains("smsotp") || flags.contains("cc-")) return Role.OTHER;
        if (flags.contains(" current-password ")) return Role.PASSWORD;
        if (flags.contains(" new-password ") || flags.contains(" newpassword ")) return Role.NEW_PASSWORD;
        if (flags.contains(" username ") || flags.contains(" newusername ") || flags.contains(" emailaddress ") || flags.contains(" email ")) return Role.LOGIN;
        String type = attr(html, "type").toLowerCase(Locale.ROOT);
        if (type.equals("email")) return Role.LOGIN;
        int input = node.getInputType();
        boolean masked = type.equals("password") || flags.contains(" password ");
        if ((input & InputType.TYPE_MASK_CLASS) == InputType.TYPE_CLASS_TEXT) {
            int variant = input & InputType.TYPE_MASK_VARIATION;
            masked |= variant == InputType.TYPE_TEXT_VARIATION_PASSWORD || variant == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                    || variant == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD;
            if (variant == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS || variant == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS) return Role.LOGIN;
        }
        String name = ((node.getIdEntry() == null ? "" : node.getIdEntry()) + " " + attr(html, "name")
                + " " + attr(html, "id")).toLowerCase(Locale.ROOT);
        if (masked) {
            String marker = name + " " + attr(html, "placeholder") + " " + attr(html, "aria-label") + " " + node.getHint();
            marker = marker.toLowerCase(Locale.ROOT);
            if (marker.matches(".*(confirm|repeat|retype|повтор|подтвер).*")) return Role.CONFIRM_PASSWORD;
            if (marker.matches(".*(new[-_ ]?pass(word)?|новый пароль).*")) return Role.NEW_PASSWORD;
            return Role.PASSWORD;
        }
        for (String word : name.split("[^a-z0-9]+")) {
            if (word.equals("username") || word.equals("login") || word.equals("email")) return Role.LOGIN;
        }
        return Role.OTHER;
    }
}
