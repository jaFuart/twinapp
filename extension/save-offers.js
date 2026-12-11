import { loginDocument } from "./login-form-port.js";

const prefix = "save-offer:";
const lifetime = 5 * 60 * 1000;
const store = chrome.storage.session;
const queues = new Map();
const stale = () => Object.assign(new Error("Предложение истекло или страница изменилась. Выполните вход ещё раз."),
  { code: "SAVE_OFFER_EXPIRED" });
const validText = (value, limit) => typeof value === "string" && value.length > 0 &&
  [...value].length <= limit && !/[\u0000\uD800-\uDFFF]/u.test(value);

function serial(tabId, task) {
  const next = (queues.get(tabId) || Promise.resolve()).then(task, task);
  queues.set(tabId, next);
  const clear = () => { if (queues.get(tabId) === next) queues.delete(tabId); };
  next.then(clear, clear);
  return next;
}

async function erase(tabId) {
  const key = prefix + tabId;
  const previous = (await store.get(key))[key];
  await store.remove(key);
  await chrome.alarms.clear(prefix + tabId);
  await chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
  if (previous?.arrival) await chrome.tabs.sendMessage(tabId, { action: "save-finished", offerId: previous.offerId },
    { documentId: previous.arrival }).catch(() => {});
}

async function read(tabId, cleanup = false) {
  const key = prefix + tabId;
  const row = (await store.get(key))[key];
  if (!row || row.expiresAt > Date.now()) return row;
  if (cleanup) await erase(tabId);
  return null;
}

const write = (tabId, row) => store.set({ [prefix + tabId]: row });

chrome.tabs.onRemoved.addListener(tabId => {
  void serial(tabId, () => erase(tabId)).catch(() => {});
});
chrome.alarms.onAlarm.addListener(({ name }) => {
  if (!name.startsWith(prefix)) return;
  const tabId = Number(name.slice(prefix.length));
  void serial(tabId, () => read(tabId, true)).catch(() => {});
});
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status !== "loading" && !change.url) return;
  void serial(tabId, async () => {
    const row = await read(tabId, true);
    if (!row) return;
    if ((change.url && new URL(change.url).origin !== row.origin) || (row.documentKey && change.status === "loading")) {
      await erase(tabId);
    } else if (change.status === "loading") {
      if (row.navigating) await erase(tabId);
      else await write(tabId, { ...row, navigating: true });
    }
  }).catch(() => {});
});

export async function forgetSaveOffers(accountId) {
  const keys = await store.getKeys?.() || Object.keys(await store.get(null));
  await Promise.all(keys.filter(key => key.startsWith(prefix)).map(key => {
    const tabId = Number(key.slice(prefix.length));
    return serial(tabId, async () => { if ((await read(tabId, true))?.account === accountId) await erase(tabId); });
  }));
}

export function saveContent(message, sender, origin, account) {
  const tabId = sender.tab.id;
  return serial(tabId, async () => {
    let row = await read(tabId, true);
    if (row && (!account || row.account !== account.id || row.origin !== origin)) {
      await erase(tabId);
      row = null;
    }
    if (message.type === "save-enabled") {
      if (row && row.source !== sender.documentId && !row.documentKey) await erase(tabId);
      return { enabled: Boolean(account) };
    }
    if (!account) return { offer: false };
    if (message.type === "save-attempt") {
      const captured = validText(message.login, 254) && validText(message.password, 1024);
      const expiresAt = Date.now() + lifetime;
      const entry = { account: account.id, origin, source: sender.documentId, offerId: crypto.randomUUID(), expiresAt };
      if (captured) Object.assign(entry, { login: message.login, password: message.password });
      await write(tabId, entry);
      await chrome.alarms.create(prefix + tabId, { when: expiresAt });
      await chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
      return { accepted: true };
    }
    if (!row) return { offer: false };
    if (message.type === "save-challenge" && !row.arrival) {
      if (row.challenge !== sender.documentId) await write(tabId, { ...row, challenge: sender.documentId, navigating: false });
      return { offer: false };
    }
    if (message.type === "save-arrival") {
      if (row.arrival && row.arrival !== sender.documentId) { await erase(tabId); return { offer: false }; }
      if ((row.source === sender.documentId && !message.sameDocument) ||
          (message.sameDocument && row.source !== sender.documentId && row.challenge !== sender.documentId)) return { offer: false };
      const documentKey = await loginDocument(tabId, origin, sender.documentId);
      if (!documentKey || documentKey !== await loginDocument(tabId, origin)) return { offer: false };
      await write(tabId, { ...row, documentKey, arrival: sender.documentId });
      await chrome.action.setBadgeText({ tabId, text: "+" }).catch(() => {});
      return { offer: true, offerId: row.offerId, expiresAt: row.expiresAt };
    }
    if (message.type === "save-dismiss") {
      if (!row.arrival || row.arrival === sender.documentId) await erase(tabId);
      return { offer: false };
    }
    if (message.type === "save-open" && row.arrival === sender.documentId && sender.tab.active) {
      if (await loginDocument(tabId, origin) !== row.documentKey) throw stale();
      try {
        await chrome.action.openPopup({ windowId: sender.tab.windowId });
      } catch {
        // Older Chromium builds open the same trusted extension UI in a bound tab.
        const editor = await chrome.tabs.create({ url: "about:blank", windowId: sender.tab.windowId });
        await write(tabId, { ...row, editor: editor.id });
        await chrome.tabs.update(editor.id, { url: chrome.runtime.getURL("popup.html") + "?tabId=" + tabId });
      }
      return { opened: true };
    }
    return { offer: false };
  });
}

export async function saveTarget(tabId, editorId, account, tab) {
  if (!Number.isInteger(tabId) || !account) return null;
  const row = await read(tabId);
  if (!row?.documentKey || row.account !== account.id || (editorId !== null && row.editor !== editorId)) return null;
  if (tab?.pendingUrl || (tab?.url && new URL(tab.url).origin !== row.origin)) return null;
  if ((await loginDocument(tabId, row.origin)) !== row.documentKey) return null;
  return row;
}

export async function runSaveAction(message, tabId, getTarget, { request, account, clearAccount, setGrant }) {
  const row = await getTarget();
  if (!row) {
    if (message.action === "popup-save-state") return { offer: false };
    throw stale();
  }
  const key = "login:" + account.id + ":" + row.origin;
  const getGrant = async () => {
    const value = (await store.get(key))[key];
    return value?.expires_at * 1000 > Date.now() ? value.grant : null;
  };
  if (message.action === "popup-save-state") return {
    offer: true, offerId: row.offerId, origin: row.origin, captured: typeof row.password === "string",
    login: row.login || "", locked: !await getGrant(), expiresAt: row.expiresAt
  };
  if (row.offerId !== message.offerId || message.tabId !== tabId || message.origin !== row.origin ||
      message.documentKey !== row.documentKey) throw stale();
  const ensureCurrent = async () => {
    if ((await getTarget())?.offerId !== row.offerId) throw stale();
  };
  const discard = () => serial(tabId, async () => {
    if ((await read(tabId))?.offerId === row.offerId) await erase(tabId);
  });
  if (message.action === "popup-save-dismiss") { await discard(); return {}; }
  try {
    if (message.action === "popup-save-unlock") {
      const unlocked = await request("/credentials/unlock", { origin: row.origin, password: message.password, code: message.code || null }, account.token);
      await ensureCurrent();
      await setGrant(key, unlocked);
      return { state: "ready" };
    }
    const grant = await getGrant();
    if (!grant) return { state: "locked" };
    const login = row.login ?? message.login;
    if (!validText(login, 254) || login !== message.login) throw new Error("Проверьте логин для этого сайта.");
    const body = { origin: row.origin, grant, login };
    if (message.action === "popup-save-options") {
      const options = await request("/credentials/save-options", body, account.token);
      await ensureCurrent();
      return { items: options.items, can_create: options.can_create };
    }
    if (message.action !== "popup-save-commit") throw stale();
    const password = row.password ?? message.password;
    if (!validText(password, 1024)) throw new Error("Введите пароль сайта длиной до 1024 символов.");
    if (!["create", "update"].includes(message.mode)) throw new Error("Выберите действие с карточкой.");
    Object.assign(body, { password, action: message.mode });
    if (message.mode === "update") Object.assign(body, { identity_id: message.identity_id, version: message.version });
    await ensureCurrent();
    const result = await request("/credentials/save", body, account.token);
    await discard();
    return { status: result.status, id: result.id };
  } catch (error) {
    if (error.code === "GRANT_REQUIRED") return { state: "locked" };
    if (error.status === 401) { await clearAccount(account.id); return { state: "unlinked" }; }
    throw error;
  }
}
