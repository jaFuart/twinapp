const el = id => document.getElementById(id);
let currentOrigin = null;
let loginTab = null;
let poll = null;
let lockTimer = null;
let busy = false;
const sourceParam = new URLSearchParams(location.search).get("tabId");
const sourceTabId = sourceParam && /^\d+$/.test(sourceParam) ? Number(sourceParam) : null;
if (sourceParam !== null) document.body.classList.add("save-window");
let saveOffer = null;
let saveChoices = new Map();
let saveTimer = null;
let submittingSave = false;
const loginVault = vaultPrompt("login");
const saveVault = vaultPrompt("save");
const registrationVault = vaultPrompt("registration");
const registration = registrationPanel(loginRequest, act, () => showConnection({ state: "unlinked" }), loadSite, registrationVault);
const mailCode = registrationCodePanel(loginRequest, act, () => showConnection({ state: "unlinked" }));

function configureVault(enabled, notice = "") {
  for (const prompt of [loginVault, saveVault, registrationVault]) prompt.configure(enabled);
  el("vault-notice").hidden = !notice;
  el("vault-notice").textContent = notice;
}

async function send(action, extras = {}) {
  if (sourceParam !== null && !Number.isSafeInteger(sourceTabId)) throw new Error("Ссылка на вкладку устарела.");
  const result = await chrome.runtime.sendMessage({
    action, ...extras, ...(sourceTabId !== null && { sourceTabId })
  });
  if (!result?.ok) {
    const error = new Error(result?.message || "Не удалось связаться с расширением.");
    error.code = result?.code;
    throw error;
  }
  if (action === "status") configureVault(result.hasMaster === true);
  if (["set", "forget"].includes(extras.vaultMode) &&
      (["ready", "new", "empty", "saved"].includes(result.state) || result.available)) {
    const saved = extras.vaultMode === "set";
    configureVault(saved, saved ? "Мастер-пароль настроен в этом расширении." : "Локальная копия ключа удалена.");
  }
  return result;
}

async function act(button, task, feedback = el("message")) {
  if (busy) return;
  busy = true;
  button.disabled = true;
  try { await task(); } catch (error) { feedback.textContent = error.message; }
  finally { busy = false; button.disabled = false; }
}

function showSite(result) {
  el("vault").hidden = result.state !== "active";
  el("address-line").hidden = result.state !== "active";
  el("address").value = result.state === "active" ? result.address : "";
  el("create").hidden = !["active", "absent", "unseen"].includes(result.state);
  el("create").textContent = result.state === "active" ? "Подставить адрес в форму" : "Создать адрес";
  el("info").textContent = ({
    active: "Этот адрес закреплён за сайтом.",
    absent: "Создайте отдельный адрес для регистрации.",
    unseen: "Создайте отдельный адрес для регистрации.",
    unsupported: "Откройте страницу входа или регистрации на сайте.",
    disabled: "Приём писем на этот адрес отключён. Измените настройки контакта в кабинете.",
    deleted: "Закреплённый за сайтом адрес удалён.",
    ambiguous: "У сайта несколько контактов. Выберите сохранённую карточку в разделе «Вход на сайт».",
    unavailable: "Сейчас получить адрес не удалось."
  })[result.state] || "Обновите подключение в кабинете.";
}

async function loadSite() {
  const site = await send("popup-lookup", { origin: currentOrigin });
  if (site.state === "unlinked") showConnection(site);
  else showSite(site);
  return site;
}

function showLogin(view, feedback = "") {
  clearTimeout(lockTimer);
  el("login-panel").hidden = view === "hidden";
  el("login-locked").hidden = view !== "locked";
  el("login-auth").hidden = view !== "auth";
  el("login-ready").hidden = view !== "ready";
  el("login-feedback").textContent = feedback;
  if (view !== "auth") el("login-auth").reset();
  if (view !== "ready") el("login-card").replaceChildren();
}

function showConnection(result) {
  const connected = result.state === "linked";
  el("linked").hidden = !connected;
  el("pairing").hidden = connected;
  el("code-line").hidden = result.state !== "pending";
  el("code").textContent = result.code || "";
  el("connect").textContent = result.state === "pending" ? "Открыть подтверждение" : "Подключить Укрытие";
  if (!connected) {
    mailCode.clear();
    registration.clear();
    loginTab = null;
    currentOrigin = null;
    showLogin("hidden");
    showSite({ state: "unsupported" });
  }
}

function showCards(result) {
  if (result.state === "unlinked") {
    showConnection(result);
    el("message").textContent = "Подключите расширение к аккаунту ещё раз.";
    return;
  }
  if (result.state === "locked") {
    showLogin("locked");
    return;
  }
  if (result.state !== "ready" || !Array.isArray(result.items)) {
    throw new Error("Не удалось получить карточки для входа.");
  }
  const select = el("login-card");
  select.replaceChildren();
  if (result.items.length > 1) {
    const choose = new Option("Выберите карточку", "", true, true);
    choose.disabled = true;
    select.add(choose);
  }
  for (const card of result.items) {
    select.add(new Option([card.label, card.login].filter(Boolean).join(" · "), card.id));
  }
  el("login-picker").hidden = result.items.length === 0;
  el("login-empty").hidden = result.items.length > 0;
  el("login-fill").disabled = !select.value;
  showLogin("ready");
  if (Number.isFinite(result.expiresAt)) {
    lockTimer = setTimeout(() => showLogin("locked", "Время доступа истекло."), Math.max(0, result.expiresAt - Date.now()));
  }
}

function loginRequest(action, data = {}) {
  if (!loginTab) throw new Error("Откройте расширение на странице входа ещё раз.");
  return send(action, { ...loginTab, ...data });
}

function showSaveStep(step) {
  for (const id of ["save-auth", "save-login-form", "save-confirm", "save-result"]) {
    el(id).hidden = id !== step;
  }
  el("save-dismiss").hidden = step === "save-result";
  el("save-feedback").textContent = "";
  el("save-auth").reset();
  el("save-password").value = "";
}

function clearSave() {
  clearTimeout(saveTimer);
  saveOffer = null;
  saveChoices.clear();
  el("save-choice").replaceChildren();
  el("save-login-form").reset();
  el("save-username").textContent = "";
  showSaveStep("");
}

function finishSave(message, heading = "Сохранение входа") {
  clearSave();
  el("pairing").hidden = el("linked").hidden = true;
  el("save-panel").hidden = false;
  el("message").textContent = "";
  el("save-heading").textContent = heading;
  showSaveStep("save-result");
  el("save-outcome").textContent = message;
  el("save-done").focus();
}

function expireSave() {
  if (!submittingSave) finishSave("Предложение истекло. Повторите вход на сайте.");
}

function showSave(state) {
  if (!state.offerId || state.origin !== loginTab.origin) throw new Error("Предложение для этой страницы устарело.");
  el("linked").hidden = true;
  el("save-panel").hidden = false;
  el("save-heading").textContent = "Сохранить вход?";
  el("save-origin").textContent = state.origin;
  saveOffer = { id: state.offerId, captured: state.captured === true, expiresAt: state.expiresAt };
  el("save-login").value = saveOffer.captured ? state.login : "";
  el("save-login").readOnly = saveOffer.captured;
  el("save-captured").hidden = !saveOffer.captured;
  const locked = state.locked !== false && state.state !== "ready";
  showSaveStep(locked ? "save-auth" : "save-login-form");
  (locked ? el("save-unlock-password") : saveOffer.captured ? el("save-options") : el("save-login")).focus();
  if (Number.isFinite(state.expiresAt)) saveTimer = setTimeout(expireSave, Math.max(0, state.expiresAt - Date.now()));
}

async function saveRequest(action, fields = {}) {
  const offer = saveOffer;
  if (!offer) return null;
  try {
    const result = await loginRequest(action, { offerId: offer.id, captured: offer.captured, ...fields });
    if (offer !== saveOffer) return null;
    if (result.state === "unlinked") {
      finishSave("Подключите расширение к аккаунту заново.");
      return null;
    }
    if (result.state === "locked") {
      showSaveStep("save-auth");
      el("save-feedback").textContent = "Время доступа истекло. Разблокируйте карточки ещё раз.";
      el("save-unlock-password").focus();
      return null;
    }
    return result;
  } catch (error) {
    if (offer !== saveOffer) return null;
    if (["CREDENTIAL_EXISTS", "VERSION_CONFLICT", "QUOTA_EXCEEDED", "CREDENTIAL_UNAVAILABLE"].includes(error.code)) {
      showSaveStep("save-login-form");
      el("save-options").focus();
    } else if (error.code === "GRANT_REQUIRED") {
      showSaveStep("save-auth");
      el("save-unlock-password").focus();
    } else if (error.code === "SAVE_OFFER_EXPIRED" || offer.expiresAt <= Date.now()) {
      finishSave("Предложение истекло. Повторите вход на сайте.");
      return null;
    }
    throw error;
  }
}

function showSaveChoice() {
  const choice = el("save-choice").value;
  const creating = choice === "create";
  const selected = creating || saveChoices.has(choice);
  el("save-effect").textContent = creating ? "Новая карточка получит почтовый адрес и займёт одно место по тарифу."
    : selected ? "Новый пароль сохранится в выбранной карточке." : "";
  el("save-manual").hidden = !selected || saveOffer.captured;
  el("save-password").required = !el("save-manual").hidden;
  el("save-commit").disabled = !selected;
  el("save-commit").textContent = creating ? "Создать карточку" : selected ? "Обновить пароль" : "Сохранить";
}

function showSaveOptions(result, login) {
  const select = el("save-choice");
  if (!Array.isArray(result.items) || typeof result.can_create !== "boolean")
    throw new Error("Не удалось получить варианты сохранения. Повторите поиск.");
  saveChoices = new Map(result.items.map(item => [item.id, item]));
  select.replaceChildren();
  for (const item of result.items) select.add(new Option(item.label, item.id));
  if (result.can_create) select.add(new Option("Новая карточка", "create"));
  const count = select.options.length;
  if (count > 1) {
    const ask = new Option("Выберите карточку", "", true, true);
    ask.disabled = true;
    select.add(ask, 0);
    select.value = "";
  }
  showSaveStep("save-confirm");
  el("save-username").textContent = login;
  el("save-choices").hidden = count === 0;
  el("save-commit").hidden = count === 0;
  showSaveChoice();
  if (!count) el("save-feedback").textContent = "Для этого логина нет подходящей карточки. По тарифу закончились свободные места.";
  (count > 1 ? select : count === 0 ? el("save-back") : saveOffer.captured ? el("save-commit") : el("save-password")).focus();
}

async function refresh() {
  clearTimeout(poll);
  mailCode.clear();
  registration.clear();
  clearSave();
  el("save-panel").hidden = true;
  el("save-origin").textContent = "";
  loginTab = null;
  showLogin("hidden");
  const result = await send("status");
  showConnection(result);
  el("message").textContent = "";
  if (sourceParam !== null && result.state !== "linked") {
    finishSave("Подключение к аккаунту истекло. Откройте расширение со страницы сайта.");
    return;
  }
  if (result.state === "pending") {
    poll = setTimeout(() => refresh().catch(showError), 2300);
  }
  if (result.state !== "linked") return;
  currentOrigin = result.origin;
  el("site-title").textContent = currentOrigin ? new URL(currentOrigin).host : "Входящие Укрытия";
  if (currentOrigin && result.documentKey && Number.isInteger(result.tabId)) {
    loginTab = { origin: currentOrigin, tabId: result.tabId, documentKey: result.documentKey };
    try {
      const state = await loginRequest("popup-save-state");
      if (state.offer) { showSave(state); return; }
    } catch (error) {
      if (sourceParam !== null) { finishSave(error.message); return; }
      showError(error);
    }
  }
  if (sourceParam !== null) { finishSave("Предложение больше не действует. Вернитесь на сайт."); return; }
  if (!currentOrigin) { showSite({ state: "unsupported" }); return; }
  if (loginTab) {
    try {
      if (mailCode.open(await loginRequest("registration-code-state"))) return;
    } catch (error) { showError(error); }
    try {
      if (registration.render(await loginRequest("registration-state"))) return;
    } catch (error) { showError(error); }
  }
  try {
    if ((await loadSite()).state === "unlinked") return;
  } catch (error) {
    showSite({ state: "unavailable" });
    showError(error);
  }
  if (!loginTab) {
    showLogin("unavailable", "Обновите страницу сайта и откройте расширение ещё раз.");
    return;
  }
  try {
    showCards(await loginRequest("login-state"));
  } catch (error) {
    showLogin("locked", error.message);
  }
}

function showError(error) {
  const message = error.message || "Не удалось выполнить действие.";
  if (sourceParam !== null && !saveOffer) finishSave(message);
  else el("message").textContent = message;
}

el("save-auth").addEventListener("submit", event => {
  event.preventDefault();
  act(el("save-unlock"), async () => {
    el("save-feedback").textContent = "Проверяю доступ…";
    const result = await saveRequest("popup-save-unlock", saveVault.take());
    if (!result) return;
    if (result.state !== "ready") throw new Error("Не удалось разблокировать карточки.");
    showSaveStep("save-login-form");
    (saveOffer.captured ? el("save-options") : el("save-login")).focus();
  }, el("save-feedback"));
});
el("save-login-form").addEventListener("submit", event => {
  event.preventDefault();
  act(el("save-options"), async () => {
    const login = el("save-login").value;
    if (!login || [...login].length > 254 || login.includes("\0"))
      throw new Error("Введите логин длиной от 1 до 254 символов.");
    el("save-feedback").textContent = "Ищу карточки для этого логина…";
    const result = await saveRequest("popup-save-options", { login });
    if (result) showSaveOptions(result, login);
  }, el("save-feedback"));
});
el("save-choice").addEventListener("change", showSaveChoice);
el("save-back").addEventListener("click", () => {
  if (busy) return;
  showSaveStep("save-login-form");
  (saveOffer.captured ? el("save-options") : el("save-login")).focus();
});
el("save-confirm").addEventListener("submit", event => {
  event.preventDefault();
  act(el("save-commit"), async () => {
    const select = el("save-choice");
    const creating = select.value === "create";
    const card = saveChoices.get(select.value);
    if (!creating && !card) throw new Error("Выберите карточку.");
    const fields = { login: el("save-username").textContent, mode: creating ? "create" : "update" };
    if (card) { fields.identity_id = card.id; fields.version = card.version; }
    if (!saveOffer.captured) {
      const password = el("save-password").value;
      if (!password || [...password].length > 1024 || password.includes("\0"))
        throw new Error("Введите пароль длиной от 1 до 1024 символов.");
      fields.password = password;
    }
    el("save-password").value = "";
    el("save-feedback").textContent = "Сохраняю пароль…";
    submittingSave = true;
    select.disabled = true;
    try {
      const result = await saveRequest("popup-save-commit", fields);
      if (!result) return;
      const text = {
        created: "Карточка создана.", updated: "Пароль в карточке обновлён.", unchanged: "Этот пароль уже сохранён."
      }[result.status];
      if (!text) throw new Error("Не удалось подтвердить результат. Проверьте карточку.");
      finishSave(text);
    } finally {
      submittingSave = false;
      select.disabled = false;
      if (saveOffer?.expiresAt <= Date.now()) expireSave();
    }
  }, el("save-feedback"));
});
el("save-dismiss").addEventListener("click", e => act(e.currentTarget, async () => {
  const result = await saveRequest("popup-save-dismiss");
  if (result) finishSave("Сохранение отменено.");
}, el("save-feedback")));
el("save-done").addEventListener("click", () => {
  if (sourceParam !== null) window.close();
  else refresh().catch(showError);
});
window.addEventListener("pagehide", clearSave);
window.addEventListener("pagehide", () => el("login-auth").reset());
window.addEventListener("pagehide", registration.clear);
window.addEventListener("pagehide", mailCode.clear);
window.addEventListener("pageshow", event => { if (event.persisted) refresh().catch(showError); });

el("login-open").addEventListener("click", () => {
  showLogin("auth");
  el("login-password").focus();
});
el("login-cancel").addEventListener("click", () => {
  if (busy) return;
  showLogin("locked");
  el("login-open").focus();
});
el("login-auth").addEventListener("submit", event => {
  event.preventDefault();
  act(el("login-unlock"), async () => {
    el("login-feedback").textContent = "Проверяю доступ…";
    const result = await loginRequest("login-unlock", loginVault.take());
    showCards(result);
    if (result.state === "ready") {
      (result.items.length ? el("login-card") : el("login-lock")).focus();
    }
  }, el("login-feedback"));
});
el("login-card").addEventListener("change", () => {
  el("login-fill").disabled = !el("login-card").value;
  el("login-feedback").textContent = "";
});
el("login-fill").addEventListener("click", event => act(event.currentTarget, async () => {
  const identityId = el("login-card").value;
  if (!identityId) return;
  el("login-feedback").textContent = "Заполняю форму…";
  const result = await loginRequest("login-fill", { identityId });
  if (result.state === "filled") {
    el("login-feedback").textContent = "Форма заполнена. Продолжите вход на сайте.";
  } else {
    showCards(result);
    if (result.state === "locked") {
      el("login-feedback").textContent = "Время доступа истекло. Разблокируйте карточки ещё раз.";
      el("login-open").focus();
    }
  }
}, el("login-feedback")));
el("login-lock").addEventListener("click", event => act(event.currentTarget, async () => {
  const result = await loginRequest("login-lock");
  showCards(result);
  if (result.state === "locked") el("login-open").focus();
}, el("login-feedback")));
el("connect").addEventListener("click", e => act(e.currentTarget, async () => {
  await send("connect");
  await refresh();
}));
el("create").addEventListener("click", e => act(e.currentTarget, async () => {
  const result = await send("popup-create", { origin: currentOrigin });
  if (result.state === "unlinked") { await refresh(); return; }
  showSite(result);
}));
el("copy").addEventListener("click", e => act(e.currentTarget, async () => {
  const input = el("address");
  try { await navigator.clipboard.writeText(input.value); el("message").textContent = "Адрес скопирован."; }
  catch { input.focus(); input.select(); el("message").textContent = "Адрес выделен. Скопируйте его с клавиатуры."; }
}));
el("inbox").addEventListener("click", e => act(e.currentTarget, () => send("inbox")));
el("vault").addEventListener("click", e => act(e.currentTarget, () => send("popup-vault", { origin: currentOrigin })));
el("disconnect").addEventListener("click", e => act(e.currentTarget, async () => {
  await send("disconnect");
  await refresh();
}));
refresh().catch(showError);
