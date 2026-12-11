(() => {
  "use strict";
  const { serviceOrigin, demoOrigin } = UKRYTIE_CONFIG;
  if (window !== window.top || location.origin === serviceOrigin ||
      (location.protocol !== "https:" && location.origin !== demoOrigin) ||
      typeof globalThis.ukrytieSignInPair !== "function") return;

  const style = new CSSStyleSheet();
  style.replaceSync(`
    :host { all:initial!important; color-scheme:light; }
    :host([data-ukrytie-save="consent"]) { display:block!important; width:fit-content!important; margin:5px 0!important; }
    button { font:600 13px/1.35 system-ui,sans-serif; cursor:pointer; padding:6px 10px; border:1px solid #d5caed;
      border-radius:7px; color:#563888; background:#f7f3ff; }
    button:focus-visible { outline:2px solid #7354bb; outline-offset:2px; }
    button[aria-pressed=true], .primary { color:white; background:#64429f; border-color:#64429f; }
    :host([data-ukrytie-save="offer"]) { display:block!important; position:fixed!important; z-index:2147483647!important;
      right:12px!important; bottom:12px!important; width:min(340px,calc(100vw - 24px))!important; }
    aside { font:14px/1.45 system-ui,sans-serif; color:#302840; background:white; padding:15px; border:1px solid #d5caed;
      border-radius:12px; box-shadow:0 6px 24px #25163429; overflow-wrap:anywhere; }
    strong { display:block; font-size:15px; }
    small { display:block; margin:3px 0 11px; color:#5d506f; }
    .actions { display:flex; flex-wrap:wrap; gap:7px; }
  `);

  let choice, offer, offerId, enabled, gesture, attempt, challenge;
  let probing = false;
  let checkedArrival = false;
  let scanTimer, arrivalTimer, offerTimer;

  function send(message) {
    try { return chrome.runtime.sendMessage(message).catch(() => undefined); }
    catch { return Promise.resolve(); }
  }

  function visible(element) {
    return element.getClientRects().length > 0 && !element.closest('[hidden],[inert],[aria-hidden="true"]') &&
      (typeof element.checkVisibility !== "function" || element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }));
  }

  function additionalStep() {
    const fields = document.querySelectorAll('input:not([type="hidden" i])');
    return Array.from(fields).some(input =>
      (input.autocomplete.toLowerCase().split(/\s+/).includes("one-time-code") ||
       /(?:^|[^a-z])(?:otp|totp|mfa|2fa)(?:[^a-z]|$)|verification[_-]?code/i.test(input.name + " " + input.id)) && visible(input));
  }

  function passwordFormPresent() {
    return Array.from(document.querySelectorAll('input[type="password" i]')).some(visible);
  }

  function sameTarget(target) {
    return !target || target.toLowerCase() === "_self";
  }

  function pairForSave() {
    const pair = globalThis.ukrytieSignInPair();
    if (!pair || !sameTarget(pair.form.getAttribute("target") ?? document.querySelector("base[target]")?.target) ||
        additionalStep()) return null;
    for (const element of document.querySelectorAll("button[formtarget],input[formtarget]")) {
      if (element.form === pair.form && !sameTarget(element.getAttribute("formtarget"))) return null;
    }
    return pair;
  }

  function matchesChoice(pair) {
    return choice && pair?.form === choice.form && pair.username === choice.username && pair.password === choice.password &&
      pair.form.action === choice.action && location.href === choice.url && choice.host.isConnected;
  }

  function hostFor(kind) {
    const host = document.createElement("span");
    host.dataset.ukrytieSave = kind;
    const root = host.attachShadow({ mode: "closed" });
    root.adoptedStyleSheets = [style];
    return { host, root };
  }

  function button(label) {
    const control = document.createElement("button");
    control.type = "button";
    control.textContent = label;
    return control;
  }

  function consentLabel() {
    if (!choice) return;
    choice.control.setAttribute("aria-pressed", String(choice.armed));
    choice.control.textContent = choice.armed ? "Этот вход отмечен ✓" : "Запомнить этот вход";
  }

  function showChoice(pair) {
    if (matchesChoice(pair)) return;
    choice?.host.remove();
    choice = null;
    if (!pair || !enabled) return;
    const { host, root } = hostFor("consent");
    const control = button("");
    control.title = "После входа Укрытие предложит сохранить введённые логин и пароль. Вы сможете подтвердить или отменить сохранение.";
    root.append(control);
    (pair.password.closest("label") || pair.password).after(host);
    choice = { ...pair, action: pair.form.action, url: location.href, host, control, armed: false };
    control.addEventListener("click", event => {
      if (!event.isTrusted || !matchesChoice(pairForSave())) return;
      event.preventDefault();
      event.stopPropagation();
      choice.armed = !choice.armed;
      consentLabel();
    });
    consentLabel();
  }

  function removeOffer() {
    clearTimeout(offerTimer);
    offer?.remove();
    offer = null;
    offerId = null;
  }

  function showOffer(expiresAt, id) {
    if (offer?.isConnected) return;
    const { host, root } = hostFor("offer");
    offer = host;
    offerId = id;
    const card = document.createElement("aside");
    card.setAttribute("aria-label", "Укрытие");
    const title = document.createElement("strong");
    title.textContent = "Сохранить вход в Укрытии?";
    const site = document.createElement("small");
    site.textContent = location.host;
    const actions = document.createElement("div");
    actions.className = "actions";
    const open = button("Открыть расширение");
    open.className = "primary";
    const dismiss = button("Позже");
    open.addEventListener("click", async event => {
      if (!event.isTrusted || !host.isConnected) return;
      event.stopPropagation();
      const result = await send({ type: "save-open" });
      if (result?.opened) removeOffer();
      else site.textContent = "Нажмите значок Укрытия на панели браузера.";
    });
    dismiss.addEventListener("click", event => {
      if (!event.isTrusted) return;
      event.stopPropagation();
      removeOffer();
      void send({ type: "save-dismiss" });
    });
    actions.append(open, dismiss);
    card.append(title, site, actions);
    root.append(card);
    document.documentElement.append(host);
    const lifetime = Number.isFinite(expiresAt) ? expiresAt - Date.now() : 120000;
    offerTimer = setTimeout(removeOffer, Math.max(0, Math.min(120000, lifetime)));
  }

  function failedSignIn() {
    if (performance.getEntriesByType("navigation")[0]?.responseStatus >= 400) return true;
    const alerts = document.querySelectorAll('[role="alert"], [aria-invalid="true"], .error, .error-message');
    if (Array.from(alerts).some(el => visible(el) && (el.getAttribute("aria-invalid") === "true" || el.textContent.trim()))) return true;
    const heading = document.querySelector("h1");
    const title = [document.title, heading?.textContent?.slice(0, 180)].join(" ");
    return /(?:ошибк|отказ|неверн|не удалось|неправильн|прерван|error|failed|denied|invalid|incorrect|unsuccessful)/i.test(title);
  }

  function successPage() {
    if (document.readyState !== "complete" || document.hidden || !document.body?.childElementCount ||
        passwordFormPresent() || additionalStep() || failedSignIn()) return false;
    // Wait out intermediate challenges and loading screens, including sites using an SPA route.
    if (document.querySelector('[aria-busy="true"],input[autocomplete*="webauthn" i]')) return false;
    const headings = [...document.querySelectorAll("h1,h2,[role=heading],[role=status]")]
      .filter(visible).slice(0, 8).map(el => el.textContent.trim().slice(0, 200)).join(" ");
    if (/(?:verify your|verification code|two.factor|enter.{0,12}code|введите код|двухфактор|подтвердите вход|загрузка|loading)/i.test(headings)) return false;
    // A same-document form may briefly disappear without changing routes. Require a positive
    // destination signal there, rather than treating a re-render as a completed sign-in.
    const signInRoute = /(?:^|\/)(?:log[-_]?in|sign[-_]?in|auth|challenge|verify)(?:\/|$)/i.test(location.pathname);
    if ((challenge || attempt)?.url === location.href || signInRoute) {
      const signOut = document.querySelector('a[href*="logout" i],a[href*="signout" i],a[href*="sign-out" i],form[action*="logout" i]');
      return (signOut && visible(signOut)) ||
        /(?:welcome|signed in|logged in|dashboard|account|добро пожаловать|успешн|вы вошли|кабинет|форма заполнена)/i.test(headings);
    }
    return true;
  }

  async function checkArrival() {
    arrivalTimer = undefined;
    if (checkedArrival || !successPage()) return;
    checkedArrival = true;
    const currentAttempt = attempt;
    const currentChallenge = challenge;
    await (currentChallenge || currentAttempt)?.sent;
    if (currentAttempt !== attempt || currentChallenge !== challenge || !successPage()) return;
    const result = await send({ type: "save-arrival", sameDocument: Boolean(currentAttempt || currentChallenge) });
    if (result?.offer && attempt === currentAttempt && challenge === currentChallenge && successPage()) {
      showOffer(result.expiresAt, result.offerId);
    }
  }

  function scan() {
    scanTimer = undefined;
    if (document.hidden) return;
    const pair = pairForSave();
    if (pair && enabled === undefined && !probing) {
      probing = true;
      send({ type: "save-enabled" }).then(result => {
        enabled = Boolean(result?.enabled);
        probing = false;
        schedule();
      });
    }
    showChoice(pair);
    if (failedSignIn()) {
      if (!checkedArrival || attempt || challenge || offer) {
        checkedArrival = true;
        attempt = null;
        challenge = null;
        removeOffer();
        void send({ type: "save-dismiss" });
      }
      return;
    }
    if (additionalStep()) {
      removeOffer();
      if (!challenge) {
        checkedArrival = false;
        challenge = { url: location.href, sent: send({ type: "save-challenge" }) };
      }
      return;
    }
    if (offer && passwordFormPresent()) {
      removeOffer();
      void send({ type: "save-dismiss" });
    }
    if (!checkedArrival && !arrivalTimer && successPage()) arrivalTimer = setTimeout(checkArrival, 450);
  }

  function schedule() {
    if (!scanTimer) scanTimer = setTimeout(scan, 60);
  }

  function submitButton(node) {
    const control = node instanceof Element && node.closest("button,input");
    return control?.form && ["submit","image"].includes(control.type) ? control : null;
  }

  // requestSubmit() may itself create a trusted submit event. Tie it to a recent real
  // activation of this specific form's submitter, or the user's Enter key in this form.
  window.addEventListener("click", event => {
    if (!event.isTrusted) return;
    const control = submitButton(event.target);
    gesture = control ? { form: control.form, time: performance.now() } : null;
  }, true);
  window.addEventListener("keydown", event => {
    if (!event.isTrusted || event.key !== "Enter") return;
    const pair = choice;
    if (pair && (event.target === pair.username || event.target === pair.password || submitButton(event.target)?.form === pair.form)) {
      gesture = { form: pair.form, time: performance.now() };
    }
  }, true);
  window.addEventListener("submit", event => {
    if (!event.isTrusted || !gesture || gesture.form !== event.target ||
        performance.now() - gesture.time > 1600 || !enabled) return;
    gesture = null;
    const pair = pairForSave();
    if (!pair || pair.form !== event.target || !matchesChoice(pair)) return;
    const message = { type: "save-attempt" };
    if (choice.armed) {
      choice.armed = false;
      consentLabel();
      const login = pair.username.value;
      const password = pair.password.value;
      if (login && login.length <= 508 && password && password.length <= 2048 &&
          [...login].length <= 254 && [...password].length <= 1024) {
        message.login = login;
        message.password = password;
      }
    }
    removeOffer();
    challenge = null;
    checkedArrival = false;
    attempt = { url: location.href, sent: send(message) };
    schedule();
  }, true);

  const observer = new MutationObserver(schedule);
  chrome.runtime.onMessage.addListener((message, sender) => {
    if (message?.action === "save-finished" && message.offerId && message.offerId === offerId &&
        sender.id === chrome.runtime.id && !sender.tab && (!sender.url || sender.url === chrome.runtime.getURL("background.js"))) removeOffer();
  });
  observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true,
    attributeFilter: ["type","autocomplete","hidden","aria-hidden","aria-invalid","aria-busy","role","style","class","action","target","formaction","formmethod","formtarget","disabled","readonly"] });
  window.addEventListener("load", schedule);
  window.addEventListener("popstate", schedule);
  window.addEventListener("resize", schedule);
  window.addEventListener("scroll", schedule, { passive: true });
  document.addEventListener("visibilitychange", schedule);
  window.addEventListener("focus", () => { if (!enabled) enabled = undefined; schedule(); });
  window.addEventListener("pagehide", () => {
    if (choice) { choice.armed = false; consentLabel(); }
    attempt = null;
    challenge = null;
    gesture = null;
    removeOffer();
  });
  window.addEventListener("pageshow", schedule);
  schedule();
})();
