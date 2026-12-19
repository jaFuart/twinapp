// Shared by the cabinet and extension. Only the fingerprint travels with a box.
const utf8 = new TextEncoder();

export function encode(bytes) {
  return btoa(String.fromCharCode(...bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
}

export function decode(text) {
  if (
    typeof text !== "string" ||
    !/^[A-Za-z0-9_-]+$/.test(text) ||
    text.length > 49152
  )
    throw new Error("Некорректная запись хранилища.");
  const raw = atob(text.replaceAll("-", "+").replaceAll("_", "/"));
  const bytes = Uint8Array.from(raw, (c) => c.charCodeAt(0));
  if (encode(bytes) !== text) throw new Error("Некорректное кодирование.");
  return bytes;
}

export function generateVaultKey() {
  return encode(crypto.getRandomValues(new Uint8Array(32)));
}

export async function importVaultKey(text) {
  if (!globalThis.crypto?.subtle)
    throw new Error(
      "Для доступа к паролям откройте кабинет через HTTPS или localhost.",
    );
  let raw;
  try {
    raw = decode(text.trim());
    if (raw.length !== 32) throw new Error();
  } catch {
    throw new Error("Проверьте ключ хранилища. В нём должно быть 43 символа.");
  }
  return importVaultBytes(raw);
}

// Takes ownership of the temporary array and wipes it after importing it.
export async function importVaultBytes(raw) {
  try {
    if (raw.length !== 32) throw new Error("Некорректный ключ хранилища.");
    const keyId = encode(
      new Uint8Array(await crypto.subtle.digest("SHA-256", raw)),
    );
    const key = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, [
      "encrypt",
      "decrypt",
    ]);
    return { key, keyId };
  } finally {
    raw.fill(0);
  }
}

function params({ key_id, id, version, count, nonce }) {
  const iv = decode(nonce);
  if (
    iv.length !== 12 ||
    !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id) ||
    !Number.isSafeInteger(version) ||
    version < 1 ||
    !Number.isInteger(count) ||
    count < 1 ||
    count > 5
  )
    throw new Error("Проверьте версию и формат карточки.");
  const additionalData = utf8.encode(
    ["ukrytie", "v2", key_id, id, version, count].join(":"),
  );
  return { name: "AES-GCM", iv, additionalData, tagLength: 128 };
}

function validate(history) {
  if (
    !Array.isArray(history) ||
    !history.every(
      (item) =>
        typeof item?.value === "string" &&
        item.value.length &&
        [...item.value].length <= 1024 &&
        !/[\ud800-\udfff]/u.test(item.value) &&
        Number.isSafeInteger(item.set_at) &&
        item.set_at >= 0,
    )
  )
    throw new Error("Некорректные данные истории паролей.");
}

export async function encryptHistory(vault, id, version, history) {
  validate(history);
  const header = {
    key_id: vault.keyId,
    id,
    version,
    count: history.length,
    nonce: encode(crypto.getRandomValues(new Uint8Array(12))),
  };
  const bytes = utf8.encode(JSON.stringify(history));
  try {
    const encrypted = await crypto.subtle.encrypt(
      params(header),
      vault.key,
      bytes,
    );
    return { ...header, ciphertext: encode(new Uint8Array(encrypted)) };
  } finally {
    bytes.fill(0);
  }
}

export async function decryptHistory(vault, id, version, box) {
  if (box === null) return [];
  if (
    !box ||
    box.id !== id ||
    box.key_id !== vault.keyId ||
    box.version !== version
  )
    throw new Error("Ключ, карточка или версия хранилища не совпадают.");
  let bytes;
  try {
    bytes = new Uint8Array(
      await crypto.subtle.decrypt(
        params(box),
        vault.key,
        decode(box.ciphertext),
      ),
    );
    const history = JSON.parse(
      new TextDecoder("utf-8", { fatal: true }).decode(bytes),
    );
    validate(history);
    if (history.length !== box.count) throw new Error();
    return history;
  } catch {
    throw new Error(
      "Не удалось проверить подлинность данных. Обновите карточку и проверьте ключ.",
    );
  } finally {
    bytes?.fill(0);
  }
}

export async function updatePassword(vault, id, currentVersion, box, password) {
  if (password.includes("\0")) throw new Error("Недопустимый символ в пароле.");
  const old = await decryptHistory(vault, id, currentVersion, box);
  if (old.length && old[0].value === password) return box;
  const entry = { value: password, set_at: Math.floor(Date.now() / 1000) };
  return encryptHistory(vault, id, currentVersion + 1, [
    entry,
    ...old.slice(0, 4),
  ]);
}

// Separate authenticated domains keep the login available to the password
// picker without including private notes or the authenticator in its response.
function privateParams(kind, { key_id, id, version, nonce }) {
  if (!["login", "fields"].includes(kind) || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id)
      || !Number.isSafeInteger(version) || version < 1 || nonce.length !== 16)
    throw new Error("Проверьте версию и формат карточки.");
  return { name:"AES-GCM", iv: decode(nonce), tagLength:128,
    additionalData:utf8.encode(["twin","v3",kind,key_id,id,version].join(":")) };
}

export async function sealField(vault, id, version, kind, value) {
  const header = { key_id:vault.keyId, id, version, nonce:encode(crypto.getRandomValues(new Uint8Array(12))) };
  if (typeof value !== "string" || !value || /[\u0000\ud800-\udfff]/u.test(value))
    throw new Error("Некорректное значение в карточке.");
  const bytes = utf8.encode(value);
  try {
    if (bytes.length > 36848) throw new Error("Сократите текст в карточке.");
    const data = await crypto.subtle.encrypt(privateParams(kind, header), vault.key, bytes);
    return {...header,ciphertext:encode(new Uint8Array(data))};
  } finally {bytes.fill(0);}
}

export async function openField(vault, id, kind, box) {
  if (!box || box.id!==id || box.key_id!==vault.keyId)
    throw new Error("Не совпадают ключ и карточка.");
  let bytes;
  try {
    bytes=new Uint8Array(await crypto.subtle.decrypt(privateParams(kind,box), vault.key, decode(box.ciphertext)));
    return new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  } catch {
    throw new Error("Не удалось проверить подлинность полей карточки.");
  } finally {bytes?.fill(0);}
}

export async function readLogin(vault, id, row) {
  const login = row.login_box ? await openField(vault, id, "login", row.login_box) : row.login;
  if (typeof login!=="string" || !login || [...login].length>254 || login.includes("\0"))
    throw new Error("Проверьте логин в карточке.");
  return login;
}
