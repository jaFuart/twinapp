import { loginDocument } from "./login-form-port.js";
import { checkVault, currentGrant, lockSite, unlockSite } from "./vault-access.js";
import { updatePassword, readLogin, sealField } from "./vault-crypto.js";

const prefix = "save-offer:";
const lifetime = 5 * 60 * 1000;
const store = chrome.storage.session;
const queues = new Map();
// User-approved drafts are transient. After a worker restart, offer manual entry again.
const drafts = new Map();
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
  drafts.delete(tabId);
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
      drafts.delete(tabId);
      await write(tabId, entry);
      await chrome.alarms.create(prefix + tabId, { when: expiresAt });
      if (captured) drafts.set(tabId, { offerId: entry.offerId, login: message.login, password: message.password });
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

export async function runSaveAction(message, tabId, getTarget, { request, account, clearAccount, credentialWrite }) {
  const row = await getTarget();
  if (!row) {
    if (message.action === "popup-save-state") return { offer: false };
    throw stale();
  }
  const key = "login:" + account.id + ":" + row.origin;
  const access = currentGrant(key);
  const draft = drafts.get(tabId);
  const captured = draft?.offerId === row.offerId;
  if (message.action === "popup-save-state") return {
    offer: true, offerId: row.offerId, origin: row.origin, captured,
    login: captured ? draft.login : "", locked: !access, expiresAt: row.expiresAt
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
  if (captured !== message.captured) throw stale();
  try {
    if (message.action === "popup-save-unlock") {
      await credentialWrite(() => unlockSite(key, message, account, request, ensureCurrent));
      return { state: "ready" };
    }
    if (!access) return { state: "locked" };
    const login = captured ? draft.login : message.login;
    if (!validText(login, 254) || login !== message.login) throw new Error("Проверьте логин для этого сайта.");
    const body = { origin: row.origin, grant: access.grant, local_match: true };
    async function readOptions() {
      const options = await request("/credentials/save-options", body, account.token);
      await ensureCurrent();
      checkVault(access.vault, options.key_id);
      if (!options.snapshot) throw new Error("Обновите сервер Твина для сохранения зашифрованных логинов.");
      const items = [];
      for (const card of options.items) {
        if (await readLogin(access.vault, card.id, card) === login) items.push(card);
      }
      return {...options,items,can_create:options.can_create && !items.length};
    }
    if (message.action === "popup-save-options") {
      const options = await readOptions();
      if (currentGrant(key) !== access) return { state: "locked" };
      const items = options.items.map(({ id, label, version }) => ({ id, label, version }));
      return { items, can_create: options.can_create };
    }
    if (message.action !== "popup-save-commit") throw stale();
    const password = captured ? draft.password : message.password;
    if (!validText(password, 1024)) throw new Error("Введите пароль сайта длиной до 1024 символов.");
    if (!["create", "update"].includes(message.mode)) throw new Error("Выберите действие с карточкой.");
    if (message.mode === "update") {
      const options = await readOptions();
      const card = options.items.find(item => item.id === message.identity_id);
      if (!card || card.version !== message.version) {
        throw Object.assign(new Error("Данные карточки изменились. Выберите её заново."), { code: "VERSION_CONFLICT" });
      }
      body.identity_id = card.id;
      body.version = card.version;
      body.box = await updatePassword(access.vault, card.id, card.version, card.box, password);
    } else {
      const options = await readOptions();
      if (!options.can_create) throw new Error("Карточка уже существует или достигнут лимит. Обновите список.");
      body.snapshot = options.snapshot;
      body.box = await updatePassword(access.vault, crypto.randomUUID(), 0, null, password);
      body.login_box = await sealField(access.vault, body.box.id, 1, "login", login);
    }
    body.action = message.mode;
    await ensureCurrent();
    if (currentGrant(key) !== access) return { state: "locked" };
    const result = await request("/credentials/save", body, account.token);
    if (result.id !== body.box.id) throw new Error("Не удалось подтвердить идентификатор карточки.");
    await discard();
    return { status: result.status, id: result.id };
  } catch (error) {
    if (access && ["VAULT_KEY_REQUIRED", "VAULT_KEY_MISMATCH"].includes(error.code)) lockSite(key, access);
    if (error.code === "GRANT_REQUIRED") {
      lockSite(key, access);
      return { state: "locked" };
    }
    if (error.status === 401) { await clearAccount(account.id); return { state: "unlinked" }; }
    throw error;
  }
}
