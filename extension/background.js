import "./config.js";
import { fillLoginForm, loginDocument } from "./login-form-port.js";
import { forgetSaveOffers, runSaveAction, saveContent, saveTarget } from "./save-offers.js";
import { probeRegistration, registrationFlow } from "./registration-flow.js";
import { beginSignupMail, signupMailPrefix, signupMailStep, fillSignupMail } from "./registration-mail.js";

const { serviceOrigin, demoOrigin } = UKRYTIE_CONFIG;
const apiRoot = serviceOrigin + "/api/v1/extension";
const popupUrl = chrome.runtime.getURL("popup.html");
const storageReady = Promise.all([
  chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" }),
  chrome.storage.session.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" })
]);
const sessionKey = "linkedAccount";
const pendingKey = "pendingAuthorization";
let pairingTask;
let credentialChange = Promise.resolve();

function credentialWrite(action) {
  const operation = credentialChange.then(action);
  credentialChange = operation.catch(() => {});
  return operation;
}

function safeOrigin(url) {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.username || parsed.password || parsed.origin === serviceOrigin) return null;
    if (parsed.protocol === "https:" || (demoOrigin && parsed.origin === demoOrigin)) return parsed.origin;
  } catch { /* Restricted browser tabs lack a normal web origin. */ }
  return null;
}

function trustedContentOrigin(sender) {
  if (sender.frameId !== 0 || !sender.tab || !sender.documentId || !sender.url) return null;
  const origin = safeOrigin(sender.url);
  if (!origin || origin !== sender.origin) return null;
  if (sender.tab.url && safeOrigin(sender.tab.url) !== origin) return null;
  return origin;
}

class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request(path, body, token) {
  let response;
  try {
    response = await fetch(apiRoot + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token && { Authorization: "Bearer " + token }) },
      body: JSON.stringify(body), mode: "cors", credentials: "omit", redirect: "error",
      referrerPolicy: "no-referrer", cache: "no-store", signal: AbortSignal.timeout(12000)
    });
  } catch {
    throw new Error("Сервер Укрытия недоступен. Проверьте соединение и повторите.");
  }
  let result;
  try { result = await response.json(); } catch { throw new Error("Сервер вернул неполный ответ."); }
  if (!response.ok) {
    const detail = result.error || result.detail || {};
    throw new ApiError(response.status, detail.code, typeof detail.message === "string" ? detail.message : "Запрос не выполнен. Попробуйте ещё раз.");
  }
  return result;
}

async function linked() {
  const result = await chrome.storage.local.get(sessionKey);
  return result[sessionKey];
}

async function pending() {
  const result = await chrome.storage.session.get(pendingKey);
  return result[pendingKey];
}

function knownKey(account, origin) {
  return "site:" + account.id + ":" + origin;
}

async function forget(expectedId) {
  return credentialWrite(async () => {
    const account = await linked();
    if (!account || account.id !== expectedId) return;
    const keys = await chrome.storage.local.getKeys?.() || Object.keys(await chrome.storage.local.get(null));
    await chrome.storage.local.remove([sessionKey, ...keys.filter(key => key.startsWith("site:" + account.id + ":"))]);
    const sessions = Object.keys(await chrome.storage.session.get(null));
    await chrome.storage.session.remove(sessions.filter(key =>
      key.startsWith("login:" + account.id + ":") || key.startsWith(signupMailPrefix(account.id))));
    await forgetSaveOffers(account.id);
  });
}

async function exchange() {
  let pair = await pending();
  if (!pair) return;
  if (pair.expiresAt <= Date.now()) {
    await chrome.storage.session.remove(pendingKey);
    return;
  }
  if (pair.nextPoll > Date.now()) return;
  if (!pairingTask) {
    pairingTask = credentialWrite(async () => {
      pair = await pending();
      if (!pair || pair.nextPoll > Date.now()) return;
      await chrome.storage.session.set({ [pendingKey]: { ...pair, nextPoll: Date.now() + pair.interval } });
      try {
        const response = await request("/pair/exchange", { device_secret: pair.secret });
        if (response.status !== "linked") return;
        if (typeof response.token !== "string" || !response.token) throw new Error("Не удалось получить разрешение.");
        await chrome.storage.local.set({ [sessionKey]: { token: response.token, id: crypto.randomUUID() } });
        await chrome.storage.session.remove(pendingKey);
      } catch (error) {
        if (error.status === 410 || error.status === 404) await chrome.storage.session.remove(pendingKey);
        else throw error;
      }
    }).finally(() => { pairingTask = null; });
  }
  await pairingTask;
}

function approvalUrl(pair) {
  const url = new URL("/", serviceOrigin);
  url.searchParams.set("extension", "connect");
  url.hash = "code=" + encodeURIComponent(pair.code);
  return url.href;
}

async function beginPairing() {
  return credentialWrite(async () => {
    if (await linked()) return { state: "linked" };
    let pair = await pending();
    if (!pair || pair.expiresAt <= Date.now()) {
      const result = await request("/pair/start", {});
      if (!result.user_code || !result.device_secret) throw new Error("Не удалось начать подключение.");
      pair = {
        code: result.user_code, secret: result.device_secret,
        expiresAt: Date.now() + Math.min(Number(result.expires_in) || 300, 600) * 1000,
        interval: Math.max(Number(result.interval) || 2, 2) * 1000, nextPoll: 0
      };
      await chrome.storage.session.set({ [pendingKey]: pair });
    }
    await chrome.tabs.create({ url: approvalUrl(pair) });
    return { state: "pending", code: pair.code };
  });
}

async function pairStatus() {
  await exchange();
  if (await linked()) return { state: "linked" };
  const pair = await pending();
  return pair ? { state: "pending", code: pair.code } : { state: "unlinked" };
}

async function siteAction(origin, action) {
  if (!origin) throw new Error("Откройте страницу регистрации или входа на защищённом сайте.");
  const status = await pairStatus();
  if (status.state !== "linked") return { state: status.state };
  const account = await linked();
  if (!account) return { state: "unlinked" };
  const siteKey = knownKey(account, origin);
  // Automatic lookups only concern origins previously chosen by this account in this browser.
  if (action === "automatic" && !(await chrome.storage.local.get(siteKey))[siteKey]) return { state: "unseen" };
  let result;
  try {
    result = await request(action === "create" ? "/site/create" : "/site/lookup", { origin }, account.token);
  } catch (error) {
    if (error.status === 401) {
      await forget(account.id);
      return { state: "unlinked" };
    }
    throw error;
  }
  if ((await linked())?.id !== account.id) return { state: "unlinked" };
  if (result.site_host !== new URL(origin).hostname) throw new Error("Сервер вернул контакт другого сайта.");
  if (result.state === "active") {
    if (typeof result.address !== "string" || !/^[^\s@]+@[^\s@]+$/.test(result.address)) throw new Error("Адрес временно недоступен.");
    await chrome.storage.local.set({ [siteKey]: true });
    return { state: "active", address: result.address };
  }
  return { state: ["disabled", "deleted", "ambiguous", "absent"].includes(result.state) ? result.state : "unavailable" };
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return tab;
}

async function checkLoginTarget(target) {
  const tab = await activeTab();
  if (!tab?.active || tab.id !== target.tabId || tab.pendingUrl || safeOrigin(tab.url) !== target.origin ||
      typeof target.documentKey !== "string" || !target.documentKey ||
      await loginDocument(tab.id, target.origin) !== target.documentKey) {
    throw new Error("Вкладка или страница изменилась. Откройте расширение снова.");
  }
}

async function credentialAction(message) {
  const account = await linked();
  if (!account) return { state: "unlinked" };
  const { origin } = message;
  if (!origin || safeOrigin(origin) !== origin) throw new Error("Откройте форму входа на сайте.");
  const key = "login:" + account.id + ":" + origin;
  const sessionStore = chrome.storage.session;

  async function currentGrant() {
    const saved = (await sessionStore.get(key))[key];
    return saved?.expires_at * 1000 > Date.now() ? saved : null;
  }
  async function clearGrant(expected) {
    await credentialWrite(async () => {
      if (!expected || (await sessionStore.get(key))[key]?.grant === expected) await sessionStore.remove(key);
    });
  }

  if (message.action === "login-lock") {
    await clearGrant();
    return { state: "locked" };
  }
  await checkLoginTarget(message);
  const mailAction = message.action.startsWith("registration-code-");
  const mail = mailAction ? await signupMailStep(message, account.id) : null;
  if (mailAction && !mail) return { state: "unavailable" };
  if (mail && mail.expiresAt <= Date.now()) return { state: "expired", address: mail.address };
  const registering = !mailAction && message.action.startsWith("registration-");
  const form = registering ? await probeRegistration(message) : null;
  if (registering && !form) return { state: "unavailable" };
  let access;
  try {
    if (["login-unlock", "registration-unlock", "registration-code-unlock"].includes(message.action)) {
      access = await credentialWrite(async () => {
        const unlocked = await request("/credentials/unlock", {
          origin, password: message.password, code: message.code || null
        }, account.token);
        if (typeof unlocked.grant !== "string" || !Number.isFinite(unlocked.expires_at) ||
            (await linked())?.id !== account.id) throw new Error("Подключите расширение заново.");
        await checkLoginTarget(message);
        const saved = { grant: unlocked.grant, expires_at: unlocked.expires_at };
        await sessionStore.set({ [key]: saved });
        return saved;
      });
    } else access = await currentGrant();
    if (!access) return mail ? { state: "locked", address: mail.address } : { ...form, state: "locked" };

    async function checkCurrent() {
      await checkLoginTarget(message);
      if ((await linked())?.id !== account.id || (await currentGrant())?.grant !== access.grant)
        throw new Error("Доступ к карточкам заблокирован. Разблокируйте его ещё раз.");
    }
    const call = (path, data) => request(path, { origin, grant: access.grant, ...data }, account.token);
    if (mail) {
      if (message.action === "registration-code-fill") return await fillSignupMail(message, mail, call, checkCurrent);
      return { state: "ready", address: mail.address };
    }
    if (registering) {
      const accountWrite = task => credentialWrite(async () => {
        if ((await linked())?.id !== account.id) throw new Error("Подключение к аккаунту изменилось.");
        return task();
      });
      return await registrationFlow(message, form, {
        call,
        current: checkCurrent,
        remember: () => accountWrite(() => chrome.storage.local.set({ [knownKey(account, origin)]: true })),
        beginMail: saved => beginSignupMail(message, account.id, saved, call, accountWrite)
      });
    }
    if (message.action === "login-fill") {
      if (typeof message.identityId !== "string" || !message.identityId)
        throw new Error("Выберите карточку для входа.");
      await fillLoginForm(message, async () => {
        await checkCurrent();
        const selected = await request("/credentials/fill", { origin, grant: access.grant, identity_id: message.identityId }, account.token);
        await checkCurrent();
        return selected;
      });
      return { state: "filled" };
    }
    const result = await request("/credentials/list", { origin, grant: access.grant }, account.token);
    await checkCurrent();
    return { state: "ready", expiresAt: access.expires_at * 1000,
      items: result.items.map(({ id, label, login, address }) => ({ id, label, login, address })) };
  } catch (error) {
    if (error.code === "GRANT_REQUIRED") {
      await clearGrant(access?.grant);
      return mail ? { state: "locked", address: mail.address } : { ...form, state: "locked" };
    }
    if (error.status === 401) {
      await forget(account.id);
      return { state: "unlinked" };
    }
    throw error;
  }
}

async function onMessage(message, sender) {
  await storageReady;
  if (sender.id !== chrome.runtime.id || !message) throw new Error("Запрос недоступен.");
  const sourceTabId = message.sourceTabId;
  const separateEditor = Number.isInteger(sourceTabId) && sourceTabId >= 0 &&
    Number.isInteger(sender.tab?.id) && sender.url === popupUrl + "?tabId=" + sourceTabId;
  if (sender.url !== popupUrl && !separateEditor) {
    const origin = trustedContentOrigin(sender);
    if (origin && ["save-enabled", "save-attempt", "save-challenge", "save-arrival", "save-open", "save-dismiss"].includes(message.type)) {
      return saveContent(message, sender, origin, await linked());
    }
    if (!origin || !["automatic", "create", "lookup", "connect"].includes(message.action)) throw new Error("Страница недоступна.");
    if (message.action === "connect") {
      const status = await pairStatus();
      if (status.state === "linked") return siteAction(origin, "lookup");
      return beginPairing();
    }
    return siteAction(origin, message.action);
  }

  if (separateEditor && message.action !== "status" && !message.action?.startsWith("popup-save-")) {
    throw new Error("Откройте расширение на панели браузера.");
  }
  const sourceTab = () => separateEditor ? chrome.tabs.get(sourceTabId) : activeTab();
  const editorId = separateEditor ? sender.tab.id : null;
  if (message.action === "connect") return beginPairing();
  if (message.action === "status") {
    const status = await pairStatus();
    const tab = await sourceTab();
    const offer = await saveTarget(tab?.id, editorId, await linked(), tab);
    if (offer) return { ...status, origin: offer.origin, tabId: tab.id, documentKey: offer.documentKey };
    if (separateEditor) return { ...status, origin: null };
    const origin = safeOrigin(tab?.url);
    return { ...status, origin, tabId: tab?.id, documentKey: await loginDocument(tab?.id, origin) };
  }
  if (message.action?.startsWith("popup-save-")) {
    const account = await linked();
    if (!account) return { offer: false, state: "unlinked" };
    const tabId = (await sourceTab())?.id;
    const getTarget = async () => {
      const current = await sourceTab();
      if (!current || current.id !== tabId || (await linked())?.id !== account.id) return null;
      return saveTarget(tabId, editorId, account, current);
    };
    const setGrant = (key, unlocked) => credentialWrite(async () => {
      if (typeof unlocked.grant !== "string" || !Number.isFinite(unlocked.expires_at) || !await getTarget()) {
        throw new Error("Откройте предложение ещё раз.");
      }
      await chrome.storage.session.set({ [key]: { grant: unlocked.grant, expires_at: unlocked.expires_at } });
    });
    return runSaveAction(message, tabId, getTarget, { request, account, clearAccount: forget, setGrant });
  }
  if (["login-state", "login-unlock", "login-fill", "login-lock", "registration-state", "registration-unlock",
       "registration-apply", "registration-reuse", "registration-code-state", "registration-code-unlock",
       "registration-code-fill"].includes(message.action)) return credentialAction(message);
  if (message.action === "inbox") {
    await chrome.tabs.create({ url: serviceOrigin + "/#/inbox" });
    return {};
  }
  if (message.action === "disconnect") {
    const account = await linked();
    if (account) {
      try { await request("/disconnect", {}, account.token); }
      catch (error) { if (error.status !== 401) throw error; }
      await forget(account.id);
    }
    await chrome.storage.session.remove(pendingKey);
    return {};
  }
  if (["popup-create", "popup-lookup", "popup-vault"].includes(message.action)) {
    const tab = await activeTab();
    const origin = safeOrigin(tab?.url);
    if (!tab?.id || !origin || message.origin !== origin) throw new Error("Вкладка изменилась. Откройте расширение ещё раз.");
    const result = await siteAction(origin, message.action === "popup-create" ? "create" : "lookup");
    if (message.action === "popup-vault") {
      if (result.state !== "active") throw new Error("Сначала выберите действующий адрес для этого сайта.");
      const target = new URL(serviceOrigin);
      target.searchParams.set("contact", "login");
      target.hash = new URLSearchParams({ alias: result.address }).toString();
      await chrome.tabs.create({ url: target.href });
      return {};
    }
    if (result.state === "active" && message.action === "popup-create") {
      try { await chrome.tabs.sendMessage(tab.id, { action: "manual-fill", origin, address: result.address }, { frameId: 0 }); } catch { /* Copy remains available on unsupported forms. */ }
    }
    return result;
  }
  throw new Error("Неизвестное действие.");
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  onMessage(message, sender).then(result => respond({ ok: true, ...result }), error => respond({
    ok: false, code: error.code, message: error.message || "Не удалось выполнить действие."
  }));
  return true;
});
