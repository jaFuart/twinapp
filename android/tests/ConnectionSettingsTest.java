package ru.ukrytie.mobile;

import java.net.URLEncoder;
import java.util.Arrays;

/** Run with the JDK, alongside ServerConnection.java. */
public final class ConnectionSettingsTest {
    public static void main(String[] args) throws Exception {
        char[] chars = new char[64];
        Arrays.fill(chars, 'A');
        String pin = new String(chars);
        for (String host : new String[] {"192.168.10.1", "10.0.2.2", "172.16.0.1", "172.31.255.254"}) {
            String origin = "https://" + host + ":8443";
            String value = origin + "#" + pin;
            ServerConnection direct = ServerConnection.wifi(" " + value + " ");
            String link = "ukrytie://connect?url=" + URLEncoder.encode(value, "UTF-8");
            ServerConnection linked = ServerConnection.fromLink(link);
            if (!linked.savedValue().equals(ServerConnection.fromLink(link.replace("ukrytie:", "twinapp:")).savedValue())) {
                throw new AssertionError("Inconsistent pairing links");
            }
            if (!origin.equals(direct.origin) || !direct.savedValue().equals(linked.savedValue())
                    || !linked.savedValue().equals(origin + "#" + pin.toLowerCase(java.util.Locale.ROOT))) {
                throw new AssertionError("Invalid pairing round trip");
            }
        }
        String standardOrigin = "https://192.168.10.1";
        for (String suffix : new String[] {"", ":443"}) {
            String value = standardOrigin + suffix + "#" + pin;
            ServerConnection target = ServerConnection.fromLink("ukrytie://connect?url=" + URLEncoder.encode(value, "UTF-8"));
            if (!target.origin.equals(standardOrigin) || !target.savedValue().equals(standardOrigin + "#" + pin.toLowerCase(java.util.Locale.ROOT))) {
                throw new AssertionError("Default HTTPS port should be omitted in Origin and preferences");
            }
        }
        for (String host : new String[] {"example.org", "localhost", "127.0.0.1", "[::1]", "1.1.1.1",
                "172.15.255.255", "172.32.0.1", "192.169.1.1", "10.2.3.400", "010.0.0.1",
                "10.2.3", "anything@10.0.0.1", "10.0.0.1/elsewhere"}) {
            reject("https://" + host + ":8443#" + pin);
        }
        for (String value : new String[] {"http://192.168.1.2:8443#" + pin, "https://192.168.1.2:8443",
                "https://192.168.1.2:8443#" + pin.substring(1), "https://192.168.1.2:8443/path#" + pin,
                "https://192.168.1.2:0#" + pin, "https://192.168.1.2:65536#" + pin,
                "ukrytie://connect?url=broken", "ukrytie://other?url=broken", "ukrytie://connect?url=broken&url=other"}) {
            reject(value);
        }
        if (!"http://localhost:8080".equals(ServerConnection.usb().savedValue())) throw new AssertionError();
        ServerConnection internet = ServerConnection.savedHttps(ServerConnection.publicServer().savedValue());
        if (!internet.origin.equals("https://twinapp.ru") || !internet.savedValue().equals(internet.origin)
                || internet.open("/health/ready").getInstanceFollowRedirects()) throw new AssertionError("Invalid public origin");
        reject(internet.origin);
        reject("twinapp://connect?url=" + URLEncoder.encode(internet.origin, "UTF-8"));
        for (String value : new String[] {"http://twinapp.ru", "https://twinapp.ru.evil.test", "https://twinapp.ru#" + pin,
                "https://twinapp.ru@evil.test", "https://twinapp.ru/", ServerConnection.USB_ORIGIN}) {
            try {
                ServerConnection.savedHttps(value);
                throw new AssertionError("Unexpected server accepted");
            } catch (IllegalArgumentException expected) { }
        }
        System.out.println("PASS public HTTPS, private IPv4 boundaries, Wi-Fi, USB and QR links");
    }

    private static void reject(String value) {
        try {
            ServerConnection.fromLink(value);
            throw new AssertionError("Unexpectedly accepted a malformed pairing link");
        } catch (IllegalArgumentException expected) { }
    }
}
