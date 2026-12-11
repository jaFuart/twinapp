package ru.ukrytie.mobile;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;

import org.json.JSONException;
import org.json.JSONObject;
import java.net.URI;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;

final class FillTarget {
    static final String FIREFOX = "org.mozilla.firefox";
    static final String CHROME = "com.android.chrome";
    static final String FIREFOX_SIGNER = "a78b62a5165b4494b2fead9e76a280d22d937fee6251aece599446b2ea319b04";
    // Release signing certificates in Google's published list of privileged browsers.
    static final String CHROME_SIGNER = "f0fd6c5b410f25cb25c3b53346c8972fae30f8ee7411df910480ad6b2d60db83";
    final String packageName, fingerprint;

    FillTarget(String pkg, String fingerprint) {
        this.packageName = pkg;
        this.fingerprint = fingerprint;
    }

    String applicationLabel(Context context) {
        try {
            PackageManager pm = context.getPackageManager();
            String label = pm.getApplicationLabel(pm.getApplicationInfo(packageName, 0))
                    .toString().replaceAll("[\\p{Cntrl}\\p{Cf}]", "").trim();
            return label.isEmpty() ? null : label.substring(0, Math.min(80, label.length()));
        } catch (PackageManager.NameNotFoundException missing) { return null; }
    }

    static String signer(Context ctx, String pkg) {
        try {
            PackageManager pm = ctx.getPackageManager();
            Signature[] signatures;
            if (Build.VERSION.SDK_INT >= 28) {
                PackageInfo info = pm.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES);
                signatures = info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners();
            } else {
                signatures = pm.getPackageInfo(pkg, PackageManager.GET_SIGNATURES).signatures;
            }
            if (signatures == null || signatures.length != 1) return null;
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(signatures[0].toByteArray());
            StringBuilder result = new StringBuilder(64);
            for (byte b : digest) {
                result.append(Character.forDigit((b & 255) >>> 4, 16));
                result.append(Character.forDigit(b & 15, 16));
            }
            return result.toString();
        } catch (PackageManager.NameNotFoundException | NoSuchAlgorithmException | SecurityException unavailable) {
            return null;
        }
    }

    static JSONObject nativeTarget(String pkg, String fingerprint) {
        try { return new JSONObject().put("package_name", pkg).put("cert_sha256", fingerprint); }
        catch (JSONException impossible) { throw new IllegalStateException(impossible); }
    }

    static String origin(String address) {
        if (address == null || address.length() > 8192) return null;
        try {
            URI u = URI.create(address);
            String host = u.getHost();
            if (!"https".equalsIgnoreCase(u.getScheme()) || host == null || u.getRawUserInfo() != null
                    || u.getRawAuthority().endsWith(":") || u.getPort() > 65535 || u.getPort() == 0) return null;
            int port = u.getPort();
            boolean standard = port < 0 || port == 443;
            return "https://" + host.toLowerCase(Locale.ROOT) + (standard ? "" : ":" + port);
        } catch (IllegalArgumentException invalid) { return null; }
    }

    boolean same(FillTarget other) {
        return other != null && packageName.equals(other.packageName) && fingerprint.equals(other.fingerprint);
    }
}
