(() => {
  "use strict";
  const { serviceOrigin, demoOrigin } = UKRYTIE_CONFIG;
  if (window !== window.top || location.origin === serviceOrigin ||
      (location.protocol !== "https:" && location.origin !== demoOrigin)) return;

  const fields = new Map();
  const edited = new WeakSet();
  const editVersions = new WeakMap();
  const insertedIdentifiers = new WeakMap();
  const loginDocumentKey = crypto.randomUUID();
  const emailSelector = 'input[type="email" i], input[type="text" i], input:not([type])';
  const registration = /(?:regist(?:er|r)|sign[\s_-]?up|create[\s_-]?account|зарегистр|регистрац|создать аккаунт)/i;
  const login = /(?:log[\s_-]?in|sign[\s_-]?in|auth|войти|вход|авторизац)/i;
  const unrelated = /(?:newsletter|subscribe|mailing|рассылк|подписаться|поиск)/i;
  const states = {
    checking: "Проверяем адрес…",
    unlinked: "Подключить Укрытие", pending: "Проверить подключение", active: "Подставить адрес",
    disabled: "Адрес отключён", deleted: "Адрес удалён", ambiguous: "Выберите контакт в кабинете",
    absent: "Создать адрес", unseen: "Создать адрес", unavailable: "Проверить адрес"
  };
  let lookupPromise;
  let pendingPoll;
  let formChanged = false;
  let currentLocation = location.href;

  function visible(input) {
    return input.isConnected && !input.disabled && !input.readOnly &&
      !input.closest('[hidden], [inert], [aria-hidden="true"]') &&
      input.getClientRects().length > 0 &&
      (typeof input.checkVisibility === "function" ? input.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) : getComputedStyle(input).visibility === "visible");
  }

  function isEmail(input) {
    const hints = (input.autocomplete || "").toLowerCase().split(/\s+/);
    if (!input.matches(emailSelector) || !visible(input) ||
        ["tel", "numeric", "decimal"].includes(input.inputMode) ||
        hints.some(hint => ["one-time-code", "current-password", "new-password"].includes(hint))) return false;
    return explicitEmail(input) || hints.includes("username");
  }

  function explicitEmail(input) {
    if (input.type === "email" || input.autocomplete.toLowerCase().split(/\s+/).includes("email")) return true;
    const hint = [input.name, input.id, input.placeholder, input.getAttribute("aria-label")].join(" ");
    return /(?:e[-_ ]?mail|электронн[а-яё]*\s+почт)/i.test(hint);
  }

  function localForm(form) {
    if (!form) return true;
    try {
      const localAction = value => {
        const target = new URL(value || location.href, document.baseURI);
        return target.protocol === location.protocol && target.origin === location.origin && !target.username && !target.password;
      };
      if (!localAction(form.getAttribute("action"))) return false;
      // An external button with form="..." may override the form destination.
      for (const submitter of document.querySelectorAll("button[formaction],input[formaction]")) {
        if (submitter.form === form && !localAction(submitter.getAttribute("formaction"))) return false;
      }
    } catch { return false; }
    return true;
  }

  function purpose(input) {
    if (!isEmail(input) || !localForm(input.form)) return null;
    const form = input.form || input.closest('[role="form"]');
    const scope = form || input.parentElement;
    if (!scope) return null;
    const namedButton = scope.querySelector('button[type="submit"],input[type="submit"],button:not([type])');
    const submitLabel = namedButton instanceof HTMLInputElement ? namedButton.getAttribute("value") : namedButton?.textContent?.slice(0, 100);
    const markers = [form?.id, form?.className, form?.getAttribute("name"), form?.getAttribute("aria-label"), form?.getAttribute("action")?.split(/[?#]/)[0], submitLabel, input.name].join(" ");
    if (unrelated.test(markers)) return null;
    // Inspect field types and autocomplete hints only. Password values stay inside the page.
    const passwords = Array.from(scope.querySelectorAll('input[type="password" i]')).filter(visible);
    const explicit = explicitEmail(input);
    if (!explicit && [...scope.querySelectorAll(emailSelector)].some(el => explicitEmail(el) && visible(el))) return null;
    if (passwords.some(el => el.autocomplete.split(/\s+/).includes("new-password")) || registration.test(markers)) return explicit ? "register" : null;
    if (passwords.some(el => el.autocomplete.split(/\s+/).includes("current-password")) || login.test(markers)) return "login";
    if (registration.test(location.pathname)) return explicit ? "register" : null;
    if (login.test(location.pathname) || passwords.length === 1) return "login";
    return passwords.length > 1 && explicit ? "register" : null;
  }

  async function send(action) {
    const response = await chrome.runtime.sendMessage({ action });
    if (!response?.ok) throw new Error(response?.message || "Расширение недоступно. Обновите страницу.");
    return response;
  }

  function updateField(input, value, explicit = false) {
    if (input.value !== "" || (!explicit && edited.has(input)) || !visible(input) || !localForm(input.form) || !isEmail(input)) return false;
    insertedIdentifiers.set(input, value);
    writeValue(input, value);
    return true;
  }

  function writeValue(input, value) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    if (input.isConnected) input.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
  }

  for (const event of ["beforeinput", "input"]) {
    document.addEventListener(event, e => {
      if (e.isTrusted && e.target instanceof HTMLInputElement) {
        edited.add(e.target);
        editVersions.set(e.target, (editVersions.get(e.target) || 0) + 1);
        insertedIdentifiers.delete(e.target);
      }
    }, true);
  }

  function extensionWorker(sender) {
    return sender?.id === chrome.runtime.id && !sender.tab &&
      (!sender.url || sender.url === chrome.runtime.getURL("background.js"));
  }

  function writableLoginField(input) {
    if (!visible(input) || input.matches(":disabled")) return false;
    const rect = input.getBoundingClientRect();
    return rect.width >= 4 && rect.height >= 4 && rect.bottom > 0 && rect.right > 0 &&
      rect.top < window.innerHeight && rect.left < window.innerWidth;
  }

  function accountIdentifier(input) {
    if (!input.matches(emailSelector) || !writableLoginField(input)) return false;
    const hints = input.autocomplete.toLowerCase().split(/\s+/);
    if (hints.includes("one-time-code") || ["tel", "numeric", "decimal"].includes(input.inputMode)) return false;
    const labels = Array.from(input.labels || [], label => label.textContent);
    const marker = [input.name, input.id, input.placeholder, input.getAttribute("aria-label"), ...labels].join(" ");
    return explicitEmail(input) || hints.includes("username") ||
      /(?:user[ _-]?(?:name|id)|\buser\b|\blogin\b|identifier|account[ _-]?(?:name|id)|логин|имя пользователя|электронн[а-яё]*\s+почт)/i.test(marker);
  }

  function loginPair(form) {
    if (form.method !== "post" || !localForm(form)) return null;
    for (const button of document.querySelectorAll("button[formmethod],input[formmethod]")) {
      if (button.form === form && button.formMethod !== "post") return null;
    }
    const controls = Array.from(form.elements);
    const inputs = controls.filter(el => el instanceof HTMLInputElement);
    const passwords = inputs.filter(el => el.type === "password");
    if (passwords.length !== 1 || !writableLoginField(passwords[0])) return null;
    const password = passwords[0];
    const pwdHints = password.autocomplete.toLowerCase().split(/\s+/);
    if (pwdHints.includes("one-time-code") || pwdHints.includes("new-password")) return null;
    const buttons = controls.filter(el => el.type === "submit" || el.type === "image");
    const hints = [location.pathname, form.id, form.className, form.getAttribute("aria-label"),
      form.getAttribute("name"), form.getAttribute("action"), password.name, password.id,
      password.autocomplete, ...buttons.map(el => el instanceof HTMLButtonElement ? el.textContent : el.getAttribute("value"))
    ].join(" ");
    if (!(login.test(hints) || pwdHints.includes("current-password")) || registration.test(hints) || unrelated.test(hints) ||
        /(?:new[ _-]?password|confirm[ _-]?pass|reset|recover|chang(?:e|ing)[\s_-]*(?:my[\s_-]*)?(?:pass|pwd)|forgot|восстанов|сброс|смен[аи][\s_-]*парол|новый\s+пароль)/i.test(hints)) return null;
    const identifiers = inputs.filter(accountIdentifier);
    if (identifiers.length !== 1) return null;
    const username = identifiers[0];
    return { form, username, password, usernameEdit: editVersions.get(username), passwordEdit: editVersions.get(password) };
  }

  function availablePair() {
    if (document.visibilityState !== "visible") return null;
    const matches = Array.from(document.forms, loginPair).filter(Boolean);
    if (matches.length !== 1) return null;
    return matches[0];
  }

  // The save and fill scripts run in the same extension-isolated world.
  Object.defineProperty(globalThis, "ukrytieSignInPair", { value: availablePair });

  function unchangedPair(pair, url) {
    if (location.href !== url) return false;
    const current = availablePair();
    return current?.form === pair.form && current.username === pair.username && current.password === pair.password &&
      current.usernameEdit === pair.usernameEdit && current.passwordEdit === pair.passwordEdit;
  }

  function usableEmail(value) {
    if (!value) return false;
    const check = document.createElement("input");
    check.type = "email";
    check.value = value;
    return check.value === value && !check.validity.typeMismatch;
  }

  function fillPair(pair, url, credentials) {
    if (!unchangedPair(pair, url)) return false;
    const { username, password } = pair;
    const { login: selectedLogin, address, password: secret } = credentials;
    if (typeof secret !== "string" || !secret || typeof selectedLogin !== "string" ||
        typeof address !== "string" || /[\r\n]/.test(secret + selectedLogin + address)) return false;
    const emailOnly = username.type === "email" ||
      (!username.autocomplete.toLowerCase().split(/\s+/).includes("username") && explicitEmail(username));
    const chosen = emailOnly && !usableEmail(selectedLogin) ? address : selectedLogin;
    if (!chosen || (emailOnly && !usableEmail(chosen)) ||
        (username.maxLength >= 0 && chosen.length > username.maxLength) ||
        (password.maxLength >= 0 && secret.length > password.maxLength)) return false;
    const emptyPassword = () => password.value.length === 0;
    if (!emptyPassword()) return false;
    if (username.value !== chosen) {
      if (username.value && username.value !== insertedIdentifiers.get(username)) return false;
      insertedIdentifiers.set(username, chosen);
      writeValue(username, chosen);
    }
    // Login input handlers may replace the password field or change the submit destination.
    if (!unchangedPair(pair, url) || username.value !== chosen || !emptyPassword()) return false;
    writeValue(password, secret);
    return unchangedPair(pair, url) && username.value === chosen && password.value.length > 0;
  }

  chrome.runtime.onConnect.addListener(port => {
    if (port.name !== "ukrytie-login-fill-v1" || !extensionWorker(port.sender)) return;
    let prepared = null;
    let phase = "prepare";
    port.onMessage.addListener(message => {
      const unavailable = { state: "unavailable", message: "Подстановка недоступна. Проверьте форму входа и уже заполненные поля." };
      try {
        if (message?.action !== phase || message.origin !== location.origin || message.documentKey !== loginDocumentKey) {
          phase = "finished";
          prepared = null;
          port.postMessage(unavailable);
          return;
        }
        if (phase === "prepare") {
          const pair = availablePair();
          if (pair && pair.password.value.length === 0) {
            prepared = { pair, url: location.href, deadline: performance.now() + 15000 };
            phase = "fill";
            port.postMessage({ state: "ready" });
            return;
          }
        } else if (phase === "fill" && prepared && performance.now() <= prepared.deadline) {
          phase = "finished";
          const target = prepared;
          prepared = null;
          port.postMessage(fillPair(target.pair, target.url, message) ? { state: "filled" } : unavailable);
          return;
        }
        phase = "finished";
        prepared = null;
        port.postMessage(unavailable);
      } catch {
        phase = "finished";
        prepared = null;
        port.postMessage(unavailable);
      }
    });
  });

  function display(entry, state, feedback = "") {
    entry.state = state;
    entry.host.dataset.ukrytieState = state;
    entry.host.dataset.ukrytieForm = entry.kind;
    entry.host.hidden = entry.kind === "login" && ["checking", "unseen", "unlinked", "absent", "pending"].includes(state);
    entry.button.textContent = state === "ambiguous" && entry.kind === "login"
      ? "Выберите карточку в расширении"
      : states[state] || "Проверить адрес";
    entry.button.setAttribute("aria-label", entry.button.textContent);
    entry.button.disabled = ["checking", "disabled", "deleted", "ambiguous"].includes(state);
    entry.status.textContent = feedback;
    if (state === "pending" && !document.hidden && !pendingPoll) {
      pendingPoll = setTimeout(() => {
        pendingPoll = null;
        if (document.hidden) return;
        lookupPromise = null;
        for (const [input, item] of fields) {
          if (item.state === "pending" && !item.busy) refresh(input, item);
        }
      }, 2300);
    }
  }

  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
    :host { all: initial !important; display:block !important; width:fit-content !important; max-width:100% !important; margin:4px 0 7px !important; }
    :host([hidden]) { display:none !important; }
    .line{display:flex;align-items:center;gap:7px;flex-wrap:wrap;font:13px/1.35 system-ui,sans-serif}
    button{display:inline-flex;align-items:center;gap:6px;min-height:26px;padding:3px 8px;border:1px solid #d5caed;border-radius:6px;background:#f7f3ff;color:#583b90;font:600 12px/1.4 system-ui,sans-serif;cursor:pointer}
    button:before{content:'@';font-weight:750;color:#7955bc}button:hover{background:#eee5fc}button:focus-visible{outline:2px solid #7354bb;outline-offset:2px}button:disabled{opacity:.7;cursor:default}
    small{color:#5d506f;background:#fbf8ff;border-radius:3px;font:12px/1.4 system-ui,sans-serif}
  `);

  async function clickField(input, entry, event) {
    if (!event.isTrusted || !purpose(input) || entry.busy) return;
    event.preventDefault();
    event.stopPropagation();
    entry.version++;
    entry.busy = true;
    entry.button.disabled = true;
    try {
      let result;
      if (entry.state === "unlinked" || entry.state === "pending") {
        result = await send("connect");
        if (result.state === "pending") { display(entry, "pending", "Подтвердите подключение в кабинете."); return; }
        if (result.state === "linked") result = await send("lookup");
        if (result.state !== "active") { display(entry, result.state); return; }
      } else {
        result = await send(entry.state === "active" ? "lookup" : "create");
      }
      if (!input.isConnected || fields.get(input) !== entry || !purpose(input)) return;
      if (result.state === "active") {
        const filled = updateField(input, result.address, true);
        display(entry, "active", filled ? "Адрес подставлен" : "Адрес готов, его можно скопировать в расширении.");
      } else display(entry, result.state);
    } catch (error) {
      display(entry, entry.state, error.message);
    } finally { entry.busy = false; }
  }

  function add(input, kind) {
    const host = document.createElement("span");
    const root = host.attachShadow({ mode: "open" });
    root.adoptedStyleSheets = [sheet];
    const line = document.createElement("span");
    line.className = "line";
    const button = document.createElement("button");
    button.type = "button";
    button.title = "Укрытие — отдельный почтовый адрес для этого сайта";
    const status = document.createElement("small");
    status.setAttribute("role", "status");
    line.append(button, status);
    root.append(line);
    const entry = { host, button, status, kind, busy: false, state: "unseen", version: 0 };
    fields.set(input, entry);
    button.addEventListener("click", e => clickField(input, entry, e));
    input.after(host);
    display(entry, "checking");
    refresh(input, entry);
  }

  async function refresh(input, entry) {
    const version = ++entry.version;
    try {
      if (!lookupPromise) {
        const request = send("automatic");
        lookupPromise = request;
        const clear = () => { if (lookupPromise === request) lookupPromise = null; };
        request.then(clear, clear);
      }
      const result = await lookupPromise;
      if (version !== entry.version || fields.get(input) !== entry || entry.busy) return;
      display(entry, result.state);
      if (result.state === "active" && purpose(input) === "login" && document.visibilityState === "visible") {
        if (updateField(input, result.address)) entry.status.textContent = "Адрес подставлен";
      }
    } catch {
      if (version === entry.version && !entry.busy) display(entry, "unavailable");
    }
  }

  function scan() {
    formChanged = false;
    const navigated = currentLocation !== location.href;
    if (navigated) { currentLocation = location.href; lookupPromise = null; }
    for (const [input, entry] of fields) {
      if (!input.isConnected || !entry.host.isConnected || !purpose(input)) {
        entry.host.remove();
        fields.delete(input);
      }
    }
    for (const input of document.querySelectorAll(emailSelector)) {
      const kind = purpose(input);
      if (!kind) continue;
      const entry = fields.get(input);
      if (!entry) add(input, kind);
      else if (navigated || kind !== entry.kind) {
        entry.kind = kind;
        lookupPromise = null;
        refresh(input, entry);
      }
    }
  }

  function scheduleScan() {
    if (formChanged) return;
    formChanged = true;
    requestAnimationFrame(scan);
  }

  function revisit() {
    lookupPromise = null;
    for (const [input, entry] of fields) refresh(input, entry);
    scheduleScan();
  }

  new MutationObserver(scheduleScan).observe(document.documentElement, {
    childList: true, subtree: true, attributes: true,
    attributeFilter: ["type", "autocomplete", "disabled", "readonly", "hidden", "class", "style", "action", "formaction", "name", "id"]
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) revisit(); });
  window.addEventListener("focus", revisit);
  window.addEventListener("pageshow", revisit);
  window.addEventListener("popstate", revisit);
  document.addEventListener("focusin", scheduleScan);
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message.action === "login-document" && extensionWorker(sender) && message.origin === location.origin) {
      respond({ documentKey: loginDocumentKey });
      return;
    }
    if (sender.id !== chrome.runtime.id || message.action !== "manual-fill" || message.origin !== location.origin) return;
    const candidates = Array.from(document.querySelectorAll(emailSelector)).filter(el =>
      isEmail(el) && localForm(el.form) && (explicitEmail(el) || purpose(el) === "login"));
    const target = candidates.find(el => el === document.activeElement) ||
      candidates.find(el => purpose(el)) || (candidates.length === 1 ? candidates[0] : null);
    respond({ filled: !!target && updateField(target, message.address, true) });
  });
  // Both scripts run in the extension's isolated world for this document.
  Object.defineProperty(globalThis, "ukrytieRegistrationContext", { value: Object.freeze({
    documentKey: loginDocumentKey, extensionWorker, localForm, visible, explicitEmail,
    editedVersion: input => editVersions.get(input), insertedIdentifiers, registration, unrelated
  }) });
  scan();
})();
