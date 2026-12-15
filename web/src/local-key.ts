import { unwrapVaultKey, wrapVaultKey } from "../../extension/master-key.js";
import { importVaultKey } from "../../extension/vault-crypto.js";

const prefix = "ukrytie:local-key:v1:";
const context = "web:" + location.origin;
export type UnlockMode = "key" | "master" | "set" | "remove";

export function storageKey(id: string) {
  return prefix + id;
}

export function savedKey(id: string | null) {
  if (!id) return null;
  try {
    return localStorage.getItem(storageKey(id));
  } catch {
    // Browsing policies can disable storage. Manual unlocking still works.
    return null;
  }
}

export async function prepareUnlock(
  mode: UnlockMode,
  keyId: string | null,
  record: string | null,
  input: string,
  master: string,
  confirmation: string,
) {
  if (mode === "master") {
    let parsed;
    try {
      parsed = JSON.parse(record || "");
    } catch {
      throw new Error("Локальная копия повреждена. Введите ключ хранилища.");
    }
    if (!keyId || parsed?.keyId !== keyId)
      throw new Error("Локальная копия не подходит. Введите ключ хранилища.");
    return { vault: await unwrapVaultKey(parsed, master, context) };
  }
  const vault = await importVaultKey(input);
  if (keyId && keyId !== vault.keyId)
    throw new Error("Этот ключ не подходит к вашему хранилищу.");
  if (mode === "key") return { vault };
  if (mode === "set" && master !== confirmation)
    throw new Error("Мастер-пароли не совпадают. Повторите ввод.");
  const wrapped =
    mode === "set" ? await wrapVaultKey(input, master, context) : null;
  // Persist only after the server has confirmed the active fingerprint.
  function commit() {
    const name = storageKey(vault.keyId);
    if (savedKey(vault.keyId) !== record)
      return "Мастер-пароль изменился в другой вкладке. Повторите настройку.";
    try {
      if (wrapped) localStorage.setItem(name, JSON.stringify(wrapped));
      else localStorage.removeItem(name);
      return "";
    } catch {
      return "Браузер запретил изменение локальной копии. Настройка мастер-пароля осталась прежней.";
    }
  }
  return { vault, commit };
}
