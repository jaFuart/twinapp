// RFC 6238, using Web Crypto for HMAC. The seed belongs to a site, never Twin's account MFA.
export type Totp = {
  key: string;
  algorithm: "sha1" | "sha256" | "sha512";
  digits: 6 | 8;
  period: number;
};
const symbols = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const invalid = () =>
  new Error("Проверьте ключ Base32 или ссылку otpauth://totp, которую выдал сайт.");
function unpack(key: string) {
  const clean = key.replace(/\s+/g, "").toUpperCase();
  if (!/^[A-Z2-7]+={0,6}$/.test(clean)) throw invalid();
  const raw = clean.replace(/=+$/, "");
  if (![0, 2, 4, 5, 7].includes(raw.length % 8) || (clean.includes("=") && clean.length % 8))
    throw invalid();
  let bits = 0,
    value = 0;
  const bytes: number[] = [];
  for (const s of raw) {
    value = (value << 5) | symbols.indexOf(s);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((value >> bits) & 255);
      value &= (1 << bits) - 1;
    }
  }
  if (value || bytes.length < 10 || bytes.length > 128) throw invalid();
  return new Uint8Array(bytes);
}
export function parseTotp(input: string): Totp {
  let key = input.trim(),
    algorithm = "sha1",
    digits = 6,
    period = 30;
  if (key.includes("://")) {
    let uri: URL;
    try {
      uri = new URL(key);
    } catch {
      throw invalid();
    }
    if (
      uri.protocol !== "otpauth:" ||
      uri.host !== "totp" ||
      uri.username ||
      uri.password ||
      uri.hash
    )
      throw invalid();
    const p = uri.searchParams;
    if (p.size > 16 || [...p.keys()].some((k) => p.getAll(k).length !== 1)) throw invalid();
    key = p.get("secret") ?? "";
    algorithm = (p.get("algorithm") ?? "sha1").toLowerCase();
    const d = p.get("digits") ?? "6",
      t = p.get("period") ?? "30";
    if (!/^[68]$/.test(d) || !/^\d{1,3}$/.test(t)) throw invalid();
    digits = Number(d);
    period = Number(t);
  }
  const settings = {
    key: key.replace(/\s+/g, "").toUpperCase(),
    algorithm,
    digits,
    period,
  } as Totp;
  validateSettings(settings);
  return settings;
}
export function validateSettings(s: Totp) {
  if (
    typeof s.key !== "string" ||
    !["sha1", "sha256", "sha512"].includes(s.algorithm) ||
    ![6, 8].includes(s.digits) ||
    !Number.isInteger(s.period) ||
    s.period < 1 ||
    s.period > 300
  )
    throw invalid();
  unpack(s.key).fill(0);
}
export async function siteTotp(s: Totp, stamp = Date.now()) {
  validateSettings(s);
  const bytes = unpack(s.key);
  try {
    const hash = { sha1: "SHA-1", sha256: "SHA-256", sha512: "SHA-512" }[s.algorithm];
    const key = await crypto.subtle.importKey("raw", bytes, { name: "HMAC", hash }, false, [
      "sign",
    ]);
    const data = new DataView(new ArrayBuffer(8)),
      duration = s.period * 1000;
    data.setBigUint64(0, BigInt(Math.floor(stamp / duration)), false);
    const mac = new DataView(await crypto.subtle.sign("HMAC", key, data));
    const offset = mac.getUint8(mac.byteLength - 1) & 15;
    const value = (mac.getUint32(offset, false) & 0x7fffffff) % 10 ** s.digits;
    return {
      code: String(value).padStart(s.digits, "0"),
      valid_for_ms: duration - (stamp % duration),
    };
  } finally {
    bytes.fill(0);
  }
}
