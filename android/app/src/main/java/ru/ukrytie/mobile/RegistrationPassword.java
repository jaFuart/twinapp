package ru.ukrytie.mobile;

import java.security.SecureRandom;
import java.util.Arrays;

final class RegistrationPassword {
    private static final SecureRandom random = new SecureRandom();
    private static final String[] groups = {"abcdefghijkmnopqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ",
            "23456789", "!#$%&()*+,-.:=?@^_"};

    static String generate(int length, boolean symbols) {
        if (length < 16 || length > 64) throw new IllegalArgumentException("Invalid password length");
        int count = symbols ? groups.length : groups.length - 1;
        StringBuilder alphabet = new StringBuilder();
        char[] result = new char[length];
        for (int i = 0; i < count; i++) {
            String group = groups[i];
            alphabet.append(group);
            result[i] = group.charAt(random.nextInt(group.length()));
        }
        for (int i = count; i < length; i++) result[i] = alphabet.charAt(random.nextInt(alphabet.length()));
        for (int i = length - 1; i > 0; i--) {
            int j = random.nextInt(i + 1);
            char swap = result[i];
            result[i] = result[j];
            result[j] = swap;
        }
        String password = new String(result);
        Arrays.fill(result, '\0');
        return password;
    }

    private RegistrationPassword() {}
}
