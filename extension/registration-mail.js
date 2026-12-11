import { exchange } from "./login-form-port.js";

const prefix = "signup-mail:";
export const signupMailPrefix = accountId => prefix + accountId + ":";
const sessionKey = (accountId, tabId) => signupMailPrefix(accountId) + tabId;

chrome.tabs.onRemoved.addListener(tabId => {
  const store = chrome.storage.session;
  void (async () => {
    const keys = await store.getKeys?.() || Object.keys(await store.get(null));
    const closed = keys.filter(key => key.startsWith(prefix) && key.endsWith(":" + tabId));
    if (closed.length) await store.remove(closed);
  })().catch(() => {});
});

export async function beginSignupMail(target, accountId, saved, call, accountWrite) {
  const key = sessionKey(accountId, target.tabId);
  const attempt = crypto.randomUUID();
  await accountWrite(() => chrome.storage.session.set({ [key]: { attempt } }));
  const reply = await call("/credentials/registration-code/start", { identity_id: saved.id });
  if (typeof reply.ticket !== "string" || !reply.ticket || reply.address !== saved.address ||
      !Number.isSafeInteger(reply.expires_at) || reply.expires_at * 1000 <= Date.now()) {
    throw new Error("Не удалось подготовить подтверждение почты.");
  }
  const session = { ticket: reply.ticket, address: saved.address, origin: target.origin, expiresAt: reply.expires_at * 1000 };
  // Keep the ticket only after the registration form acknowledges the address and password.
  return () => accountWrite(async () => {
    if ((await chrome.storage.session.get(key))[key]?.attempt !== attempt) throw new Error("Регистрация изменилась.");
    await chrome.storage.session.set({ [key]: session });
  });
}

export async function signupMailStep(target, accountId) {
  const key = sessionKey(accountId, target.tabId);
  const session = (await chrome.storage.session.get(key))[key];
  if (!session || session.origin !== target.origin) return null;
  const result = await chrome.tabs.sendMessage(target.tabId, {
    action: "registration-code-probe", origin: target.origin, documentKey: target.documentKey
  }, { frameId: 0 }).catch(() => null);
  return result?.available ? { key, ...session } : null;
}

export async function fillSignupMail(target, session, call, current) {
  const expired = { state: "expired", message: "Время подтверждения через расширение истекло. Повторите регистрацию из карточки и запросите новое письмо." };
  if (Date.now() >= session.expiresAt) return expired;
  const checkSession = async () => {
    const active = (await chrome.storage.session.get(session.key))[session.key];
    if (active?.ticket !== session.ticket) throw new Error("Регистрация изменилась. Откройте расширение ещё раз.");
    await current();
  };
  const port = chrome.tabs.connect(target.tabId, { name: "ukrytie-registration-code-v1", frameId: 0 });
  const destination = { origin: target.origin, documentKey: target.documentKey };
  try {
    await exchange(port, { action: "prepare", ...destination }, "ready");
    await checkSession();
    const result = await call("/credentials/registration-code", { ticket: session.ticket });
    await checkSession();
    if (Date.now() >= session.expiresAt) return expired;
    if (result.state === "waiting") return { state: "waiting", address: session.address };
    if (result.state !== "ready" || typeof result.code !== "string" || !/^[0-9]{4,8}$/.test(result.code)) {
      return { state: "unavailable", message: "Не удалось однозначно определить код. Запросите новое письмо на сайте и повторите проверку." };
    }
    await exchange(port, { action: "fill", ...destination, code: result.code }, "filled");
    return { state: "filled", address: session.address };
  } catch (error) {
    if (error.code === "REGISTRATION_CODE_EXPIRED") return expired;
    if (error.code === "REGISTRATION_CODE_UNAVAILABLE") return { state: "unavailable", message: "Адрес больше не привязан к этой регистрации." };
    throw error;
  } finally {
    port.disconnect();
  }
}
