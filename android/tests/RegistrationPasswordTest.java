package ru.ukrytie.mobile;

/** Covers the generator's length limits and the character groups offered in the Android UI. */
public final class RegistrationPasswordTest {
    public static void main(String[] args) {
        for (int length = 16; length <= 64; length++) {
            for (boolean symbols : new boolean[] {false, true}) {
                for (int sample = 0; sample < 20; sample++) {
                    String password = RegistrationPassword.generate(length, symbols);
                    if (password.length() != length || !password.chars().anyMatch(Character::isUpperCase)
                            || !password.chars().anyMatch(Character::isLowerCase)
                            || !password.chars().anyMatch(Character::isDigit)
                            || password.chars().anyMatch(c -> !Character.isLetterOrDigit(c)) != symbols) {
                        throw new AssertionError("Password does not match the selected settings");
                    }
                }
            }
        }
        for (int length : new int[] {15, 65}) {
            try {
                RegistrationPassword.generate(length, true);
                throw new AssertionError("Out-of-range password length was accepted");
            } catch (IllegalArgumentException expected) { }
        }
        System.out.println("Password settings verified for every length from 16 to 64.");
    }
}
