package ru.ukrytie.mobile;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.net.URL;
import java.net.URLDecoder;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** Immutable server address and trust policy for a single API client. */
final class ServerConnection {
    static final String USB_ORIGIN = "http://localhost:8080";
    static final String PUBLIC_ORIGIN = "https://twinapp.ru";
    private static final Pattern WIFI = Pattern.compile(
            "https://([0-9]{1,3}(?:\\.[0-9]{1,3}){3})(?::([1-9][0-9]{0,4}))?#([0-9a-f]{64})", Pattern.CASE_INSENSITIVE);
    final String origin;
    private final String ip;
    private final String fingerprint;
    private SSLSocketFactory sockets;

    private ServerConnection(String origin, String ip, String fingerprint) {
        this.origin = origin;
        this.ip = ip;
        this.fingerprint = fingerprint;
    }

    static ServerConnection usb() {
        return new ServerConnection(USB_ORIGIN, null, null);
    }

    static ServerConnection publicServer() {
        return new ServerConnection(PUBLIC_ORIGIN, null, null);
    }

    static ServerConnection savedHttps(String value) {
        return PUBLIC_ORIGIN.equals(value) ? publicServer() : wifi(value);
    }

    static ServerConnection wifi(String value) {
        if (value == null || value.length() > 512) throw invalidLink();
        Matcher m = WIFI.matcher(value.trim());
        if (!m.matches()) throw invalidLink();
        String ip = m.group(1);
        String[] parts = ip.split("\\.");
        int[] octets = new int[4];
        for (int i = 0; i < parts.length; i++) {
            octets[i] = Integer.parseInt(parts[i]);
            if (octets[i] > 255 || !Integer.toString(octets[i]).equals(parts[i])) throw invalidLink();
        }
        boolean local = octets[0] == 10 || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31)
                || (octets[0] == 192 && octets[1] == 168);
        int port = m.group(2) == null ? 443 : Integer.parseInt(m.group(2));
        if (!local || port > 65535) throw invalidLink();
        return new ServerConnection("https://" + ip + (port == 443 ? "" : ":" + port), ip, m.group(3).toLowerCase(Locale.ROOT));
    }

    static ServerConnection fromLink(String value) {
        if (value == null || value.length() > 512) throw invalidLink();
        if (!value.trim().startsWith("ukrytie:") && !value.trim().startsWith("twinapp:")) return wifi(value);
        try {
            URI uri = URI.create(value.trim());
            String query = uri.getRawQuery();
            if (!"connect".equals(uri.getRawAuthority()) || !"".equals(uri.getRawPath()) || uri.getRawFragment() != null
                    || query == null || !query.startsWith("url=") || query.contains("&")) throw invalidLink();
            return wifi(URLDecoder.decode(query.substring(4), "UTF-8"));
        } catch (IllegalArgumentException | IOException error) {
            throw invalidLink();
        }
    }

    private static IllegalArgumentException invalidLink() {
        return new IllegalArgumentException("Скопируйте полную строку подключения с компьютера. Она содержит локальный адрес и отпечаток сертификата.");
    }

    String savedValue() {
        return ip == null ? origin : origin + "#" + fingerprint;
    }

    HttpURLConnection open(String path) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(origin + "/api/v1" + path).openConnection(Proxy.NO_PROXY);
        connection.setInstanceFollowRedirects(false);
        if (ip != null) ((HttpsURLConnection) connection).setSSLSocketFactory(pinnedSockets());
        return connection;
    }

    private synchronized SSLSocketFactory pinnedSockets() throws IOException {
        if (sockets != null) return sockets;
        byte[] expected = new byte[32];
        for (int i = 0; i < expected.length; i++) {
            expected[i] = (byte) Integer.parseInt(fingerprint.substring(2 * i, 2 * i + 2), 16);
        }
        X509TrustManager trust = new X509TrustManager() {
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            @Override public void checkClientTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                throw new CertificateException("Client certificates are not used");
            }
            @Override public void checkServerTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                if (chain == null || chain.length == 0) throw new CertificateException("Missing server certificate");
                X509Certificate leaf = chain[0];
                leaf.checkValidity();
                try {
                    if (!MessageDigest.isEqual(expected, MessageDigest.getInstance("SHA-256").digest(leaf.getEncoded()))) {
                        throw new CertificateException("Server certificate differs from the paired certificate");
                    }
                } catch (java.security.NoSuchAlgorithmException error) {
                    throw new CertificateException(error);
                }
                Collection<List<?>> names = leaf.getSubjectAlternativeNames();
                if (names != null) for (List<?> name : names) {
                    if (name.size() >= 2 && Integer.valueOf(7).equals(name.get(0)) && ip.equals(name.get(1))) return;
                }
                throw new CertificateException("Server IP not present in the certificate");
            }
        };
        try {
            SSLContext tls = SSLContext.getInstance("TLS");
            tls.init(null, new TrustManager[]{trust}, null);
            sockets = tls.getSocketFactory();
            return sockets;
        } catch (GeneralSecurityException error) {
            throw new IOException("TLS unavailable", error);
        }
    }
}
