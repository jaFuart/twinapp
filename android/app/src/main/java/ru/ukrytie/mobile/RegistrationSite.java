package ru.ukrytie.mobile;

import android.util.Pair;
import android.view.ViewStructure.HtmlInfo;

import java.net.URI;
import java.util.List;
import java.util.regex.Pattern;

/** Checks the submission metadata the browser actually supplies. It never submits a form. */
final class RegistrationSite {
    private static final Pattern OTHER_FLOW = Pattern.compile(
            "reset|recover|forgot|chang(?:e|ing)[\\s_./-]*(?:my[\\s_./-]*)?(?:pass|pin)|"
            + "(?:pass(?:word)?|pin)[\\s_./-]*change|сброс|восстанов|смен[а-яё]*[\\s_./-]*парол",
            Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    String actionOrigin;
    boolean incomplete;

    static boolean otherFlow(String metadata) { return metadata != null && OTHER_FLOW.matcher(metadata).find(); }

    static RegistrationSite check(HtmlInfo form, List<HtmlInfo> submitters, String host, boolean firefox) {
        RegistrationSite result = new RegistrationSite();
        String method = attribute(form, "method");
        if (method == null) {
            // GeckoView includes the form's author-provided attributes (except value). Omission means GET.
            if (firefox || (form.getAttributes() != null && !form.getAttributes().isEmpty())) return null;
            result.incomplete = true;
        } else if (!method.equalsIgnoreCase("post")) return null;
        if (otherFlow(attribute(form, "id")) || otherFlow(attribute(form, "name")) || otherFlow(attribute(form, "class"))
                || otherFlow(attribute(form, "aria-label"))) return null;
        if (!result.accepts(host, attribute(form, "action"), attribute(form, "target"))) return null;
        if (submitters.isEmpty()) result.incomplete = true;
        for (HtmlInfo submit : submitters) {
            String override = attribute(submit, "formmethod");
            if (override != null && !"post".equalsIgnoreCase(override)) return null;
            if (!result.accepts(host, attribute(submit, "formaction"), attribute(submit, "formtarget"))) return null;
        }
        return result;
    }

    private boolean accepts(String host, String action, String target) {
        if (target != null && !target.isEmpty() && !"_self".equalsIgnoreCase(target)) return false;
        if (action == null || action.trim().isEmpty()) return true;
        String value = action.trim();
        if (value.indexOf('\\') >= 0 || value.startsWith("///")) return false;
        try {
            URI uri = URI.create(value);
            if (otherFlow(uri.getPath())) return false;
            if (!uri.isAbsolute() && uri.getRawAuthority() == null) return true;
            String origin = FillTarget.origin(uri.isAbsolute() ? value : "https:" + value);
            if (origin == null || !host.equalsIgnoreCase(URI.create(origin).getHost())
                    || (actionOrigin != null && !actionOrigin.equals(origin))) return false;
            actionOrigin = origin;
            return true;
        } catch (IllegalArgumentException invalid) { return false; }
    }

    private static String attribute(HtmlInfo html, String name) {
        if (html != null && html.getAttributes() != null) {
            for (Pair<String, String> pair : html.getAttributes())
                if (name.equalsIgnoreCase(pair.first)) return pair.second == null ? "" : pair.second.trim();
        }
        return null;
    }
}
