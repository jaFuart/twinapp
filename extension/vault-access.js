import { decryptHistory, importVaultKey } from "./vault-crypto.js";
import { unwrapVaultKey, wrapVaultKey } from "./master-key.js";

// A site grant and its non-extractable key die together on lock, expiry or worker stop.
const grants = new Map();

export const masterSlot = accountId => "wrappedVault:" + accountId;

async function localRecord(accountId) {
  const slot = masterSlot(accountId);
  return (await chrome.storage.local.get(slot))[slot];
}

export async function hasMaster(accountId) {
  return Boolean(await localRecord(accountId));
}

export function lockSite(site, expected) {
  const entry = grants.get(site);
  if (!entry || (expected && entry !== expected)) return;
  clearTimeout(entry.timer);
  grants.delete(site);
}

export function lockAccount(accountId) {
  for (const site of grants.keys()) {
    if (site.startsWith("login:" + accountId + ":")) lockSite(site);
  }
}

export function currentGrant(site, mailOnly = false) {
  const entry = grants.get(site);
  if (!entry) return null;
  if (entry.expiresAt <= Date.now()) {
    lockSite(site);
    return null;
  }
  return mailOnly || entry.vault ? entry : null;
}

export function checkVault(vault, keyId) {
  if (keyId && vault.keyId === keyId) return;
  const message = keyId ? "Ключ хранилища не подходит для этого аккаунта."
    : "Откройте в кабинете «Настройки» → «Ключ хранилища» и создайте ключ.";
  throw Object.assign(new Error(message), { code: keyId ? "VAULT_KEY_MISMATCH" : "VAULT_KEY_REQUIRED" });
}

async function prepareVault(message, accountId) {
  const { password, code, vaultKey, masterPassword, vaultMode = "key" } = message;
  const context = "extension:" + accountId;
  if (!["key", "master", "set", "forget"].includes(vaultMode))
    throw new Error("Выберите способ разблокировки.");
  if (masterPassword && (masterPassword === password || masterPassword === code))
    throw new Error("Мастер-пароль должен отличаться от пароля аккаунта и кода MFA.");
  if (vaultMode === "master") {
    const record = await localRecord(accountId);
    if (!record) throw new Error("Введите ключ хранилища. В этом расширении нет его локальной копии.");
    return { vault: await unwrapVaultKey(record, masterPassword, context) };
  }
  const vault = await importVaultKey(vaultKey);
  if ([password, code, masterPassword].some(value => value?.trim() === vaultKey.trim()))
    throw new Error("Введите ключ хранилища только в поле «Ключ хранилища».");
  if (vaultMode === "set") {
    const record = await wrapVaultKey(vaultKey, masterPassword, context);
    return { vault, record };
  }
  return { vault, record: vaultMode === "forget" ? null : undefined };
}

export async function unlockSite(site, message, account, request, verify, mailOnly = false) {
  lockSite(site);
  // Check local credentials before sending the independent account proof.
  const { vault, record } = mailOnly ? {} : await prepareVault(message, account.id);
  const result = await request("/credentials/unlock", {
    origin: message.origin, password: message.password, code: message.code || null
  }, account.token);
  if (vault) checkVault(vault, result.key_id);
  if (!result.grant || typeof result.grant !== "string" || !Number.isFinite(result.expires_at))
    throw new Error("Подключите расширение заново.");
  await verify();
  const expiresAt = Math.min(result.expires_at * 1000, Date.now() + 600000);
  if (expiresAt <= Date.now()) throw new Error("Время доступа истекло. Повторите вход.");
  if (record !== undefined) {
    // Serialized with disconnect and other unlocks. A wrong key or stale form
    // cannot replace or delete an existing copy.
    const slot = masterSlot(account.id);
    if (record === null) await chrome.storage.local.remove(slot);
    else await chrome.storage.local.set({ [slot]: record });
    lockAccount(account.id);
  }
  const entry = { grant: result.grant, expiresAt, vault };
  entry.timer = setTimeout(() => lockSite(site, entry), expiresAt - Date.now());
  grants.set(site, entry);
  return entry;
}

export async function currentPassword(vault, id, box) {
  if (!box) throw new Error("В карточке нет пароля.");
  checkVault(vault, box.key_id);
  const history = await decryptHistory(vault, id, box.version, box);
  return history[0].value;
}
