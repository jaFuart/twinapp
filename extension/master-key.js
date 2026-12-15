import { decode, encode, importVaultBytes } from "./vault-crypto.js";

const utf8 = new TextEncoder();
// v1 pins the KDF and cost. Untrusted storage cannot lower or inflate the cost.
const iterations = 1_000_000;

function assertPassword(password) {
  if (
    typeof password !== "string" ||
    password.length > 512 ||
    [...password].length < 12 ||
    [...password].length > 256 ||
    !password.trim() ||
    /[\ud800-\udfff]/u.test(password)
  )
    throw new Error("Используйте мастер-пароль длиной от 12 до 256 символов.");
}

async function derive(password, salt) {
  const bytes = utf8.encode(password);
  try {
    const base = await crypto.subtle.importKey("raw", bytes, "PBKDF2", false, [
      "deriveKey",
    ]);
    return await crypto.subtle.deriveKey(
      { name: "PBKDF2", hash: "SHA-256", iterations, salt },
      base,
      { name: "AES-GCM", length: 256 },
      false,
      ["encrypt", "decrypt"],
    );
  } finally {
    bytes.fill(0);
  }
}

function parameters(context, keyId, iv) {
  if (typeof context !== "string" || !context || context.length > 512)
    throw new Error("Не удалось определить профиль хранилища.");
  return {
    name: "AES-GCM",
    iv,
    tagLength: 128,
    additionalData: utf8.encode(
      JSON.stringify(["ukrytie:local-key", 1, context, keyId]),
    ),
  };
}

export async function wrapVaultKey(rawKey, password, context) {
  assertPassword(password);
  if (password.trim() === rawKey.trim())
    throw new Error("Придумайте мастер-пароль, отличный от ключа хранилища.");
  const raw = decode(rawKey.trim());
  try {
    if (raw.length !== 32) throw new Error("Проверьте ключ хранилища.");
    const keyId = encode(
      new Uint8Array(await crypto.subtle.digest("SHA-256", raw)),
    );
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const wrapped = await crypto.subtle.encrypt(
      parameters(context, keyId, iv),
      await derive(password, salt),
      raw,
    );
    return {
      v: 1,
      keyId,
      salt: encode(salt),
      nonce: encode(iv),
      ciphertext: encode(new Uint8Array(wrapped)),
    };
  } finally {
    raw.fill(0);
  }
}

export async function unwrapVaultKey(record, password, context) {
  assertPassword(password);
  try {
    if (
      record?.v !== 1 ||
      record.keyId?.length !== 43 ||
      record.salt?.length !== 22 ||
      record.nonce?.length !== 16 ||
      record.ciphertext?.length !== 64 ||
      decode(record.keyId).length !== 32
    )
      throw new Error();
    const raw = await crypto.subtle.decrypt(
      parameters(context, record.keyId, decode(record.nonce)),
      await derive(password, decode(record.salt)),
      decode(record.ciphertext),
    );
    const result = await importVaultBytes(new Uint8Array(raw));
    if (result.keyId !== record.keyId) throw new Error();
    return result;
  } catch {
    throw new Error(
      "Мастер-пароль не подошёл или локальная копия повреждена. Попробуйте ещё раз или введите ключ хранилища.",
    );
  }
}
