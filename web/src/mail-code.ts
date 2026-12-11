// Only lift a numeric code when the sender labelled it as a verification code.
export function verificationCode(subject: string, body: string): string | null {
  const marker =
    /(?:одноразовый\s+(?:код|пароль)|код\s+(?:для\s+входа|подтверждения|проверки|входа)|(?:verification|confirmation|security|login)\s+code|one[- ]time\s+(?:code|password))\s*(?:(?:is|это)\s+)?[:–—-]?\s*(\d{4,8})(?![\p{L}\d_]|[.,-]\d)/giu;
  const found = new Set<string>();
  for (const part of [subject, body]) {
    for (const match of part.matchAll(marker)) found.add(match[1]);
  }
  return found.size === 1 ? [...found][0] : null;
}
