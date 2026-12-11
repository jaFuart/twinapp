(() => {
  "use strict";
  const context = globalThis.ukrytieRegistrationContext;
  if (!context || window !== window.top) return;
  const { documentKey, extensionWorker, localForm, visible, editedVersion } = context;
  const nativeSet = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  const email = /e[\s_-]?mail|inbox|почт|письм/i;
  const confirmation = /verif|confirm|activation|activat[ei]|registration|sign[\s_-]?up|sent|код|отправ|высл|подтвер|регистрац|активац|code/i;
  const codeField = /one[\s_-]?time[\s_-]?code|\botp\b|\bpin\b|code|digit|код|цифр/i;
const excluded = /log[\s_-]?in|sign[\s_-]?in|two[\s_-]?(?:step|factor)|second[\s_-]?factor|multi[\s_-]?factor|authenticat(?:or|ion)|\b(?:mfa|2fa|2sv|sms|cvv|cvc|3ds)\b|passw(?:or)?d|recover|reset|forgot|payment|credit[\s_-]?card|checkout|transaction|transfer|banking|promo|coupon|discount|phone|passkey|вход(?!ящ)|войти|авторизац|двухфактор|второй фактор|двухэтап|смс|мобильн|телефон|парол|сброс|восстанов|плат[её]ж|оплат|банк|перевод|скидк|промокод/i;
  const settings = /(?:chang(?:e|ing)|updat(?:e|ing)|new)[\s_-]+(?:(?:your|of)[\s_-]+)?e[\s_-]?mail|e[\s_-]?mail[\s_-]+change|delete[\s_-]+(?:your[\s_-]+)?account|(?:смен|измен|нов[ыо]|удален).{0,30}(?:почт|аккаунт|e[\s_-]?mail)/i;
  const changed = "Страница подтверждения изменилась. Откройте расширение ещё раз.";
  const occupied = "В поле уже введён код. Очистите его, чтобы подставить код из письма.";

  function markers(input) {
    return [input.id, input.name, input.autocomplete, input.placeholder, input.getAttribute("aria-label"),
      ...Array.from(input.labels || [], label => label.textContent)].join(" ");
  }

  function self(target) {
    return !target || target.toLowerCase() === "_self";
  }

  function inspect(form) {
    if (form.method !== "post" || !localForm(form) ||
        !self(form.getAttribute("target") ?? document.querySelector("base[target]")?.target)) return null;
    const buttons = Array.from(document.querySelectorAll("button,input[type=submit i],input[type=image i]"))
      .filter(el => el.form === form && ["submit", "image"].includes(el.type));
    if (buttons.some(el => !self(el.getAttribute("formtarget")) ||
        (el.hasAttribute("formmethod") && el.formMethod !== "post"))) return null;
    const controls = Array.from(form.elements);
    if (controls.some(el => el instanceof HTMLInputElement && el.type === "password")) return null;
    const editable = controls.filter(el => (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) &&
      !["hidden", "submit", "image", "button", "reset", "checkbox", "radio"].includes(el.type));
    const fields = editable.filter(el => ["text", "tel", "number"].includes(el.type) && !el.readOnly);
    if (!fields.length || fields.some(el => !visible(el) || el.matches(":disabled"))) return null;
    if (editable.some(el => !fields.includes(el) && visible(el))) return null;
    const segmented = fields.length >= 4 && fields.length <= 8 && fields.every(el => el.maxLength === 1);
    if (!segmented && (fields.length !== 1 || fields[0].maxLength === 1 ||
        !(codeField.test(markers(fields[0])) || (fields[0].inputMode === "numeric" && fields[0].maxLength >= 4 &&
          fields[0].maxLength <= 8)))) return null;

    const action = new URL(form.getAttribute("action") || location.href, document.baseURI);
    const descriptions = [...form.querySelectorAll("p,legend,h1,h2"), ...document.querySelectorAll("h1"),
      ...form.parentElement.querySelectorAll(":scope > p,:scope > h2")];
    for (const element of [form, ...fields]) {
      for (const attribute of ["aria-labelledby", "aria-describedby"]) {
        const ids = element.getAttribute(attribute)?.trim().split(/\s+/) || [];
        for (const id of ids) {
          const label = document.getElementById(id);
          if (label) descriptions.push(label);
        }
      }
    }
    const hints = [location.pathname, action.pathname, form.id, form.name, form.getAttribute("aria-label"), document.title,
      ...fields.map(markers), ...descriptions.filter(visible).map(el => el.textContent.slice(0, 400)),
      ...buttons.map(el => el instanceof HTMLButtonElement ? el.textContent : el.type === "submit" ? el.value : el.alt)];
    for (const button of buttons) if (button.hasAttribute("formaction")) hints.push(new URL(button.formAction).pathname);
    const text = hints.join(" ").replaceAll("_", " ");
    if (excluded.test(text) || settings.test(text) || !email.test(text) || !confirmation.test(text)) return null;
    return { form, fields, buttons, action: action.href,
      destinations: buttons.map(el => el.hasAttribute("formaction") ? el.formAction : action.href) };
  }

  function current() {
    if (document.visibilityState !== "visible") return null;
    const forms = Array.from(document.forms, inspect).filter(Boolean);
    return forms.length === 1 ? forms[0] : null;
  }

  function accepts(input, value) {
    if (value.length < input.minLength || (input.maxLength >= 0 && value.length > input.maxLength)) return false;
    const check = document.createElement("input");
    check.type = input.type;
    for (const attr of ["pattern", "min", "max", "step"]) {
      if (input.hasAttribute(attr)) check.setAttribute(attr, input.getAttribute(attr));
    }
    check.value = value;
    return check.value === value && check.validity.valid;
  }

  function unchanged(saved, expected, values) {
    if (saved.url !== location.href || performance.now() > saved.expires) return false;
    const target = current();
    return target?.form === saved.form && target.action === saved.action &&
      target.buttons.length === saved.buttons.length &&
      target.buttons.every((el, i) => el === saved.buttons[i] && target.destinations[i] === saved.destinations[i]) &&
      target.fields.length === saved.fields.length && target.fields.every((el, i) => el === saved.fields[i] &&
        editedVersion(el) === saved.edits[i] && el.value === expected[i] && accepts(el, values[i]));
  }

  function fill(saved, code) {
    if (typeof code !== "string" || !/^[0-9]{4,8}$/.test(code)) return false;
    const values = saved.fields.length === 1 ? [code] : Array.from(code);
    const expected = saved.fields.map(() => "");
    if (values.length !== expected.length || !unchanged(saved, expected, values)) return false;
    let written = 0, complete = false;
    try {
      for (const [i, field] of saved.fields.entries()) {
        nativeSet.call(field, values[i]);
        expected[i] = values[i];
        written++;
        for (const event of ["input", "change"]) {
          field.dispatchEvent(new Event(event, { bubbles: true, composed: true }));
          if (!unchanged(saved, expected, values)) return false;
        }
      }
      complete = saved.fields.every(el => el.validity.valid);
      return complete;
    } finally {
      if (!complete) for (let i = 0; i < written; i++) {
        const field = saved.fields[i];
        if (field.value === values[i] && editedVersion(field) === saved.edits[i]) nativeSet.call(field, "");
      }
    }
  }

  const validTarget = message => message?.origin === location.origin && message.documentKey === documentKey;
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message?.action === "registration-code-probe" && extensionWorker(sender)) {
      respond({ available: validTarget(message) && Boolean(current()) });
    }
  });
  chrome.runtime.onConnect.addListener(port => {
    if (port.name !== "ukrytie-registration-code-v1" || !extensionWorker(port.sender)) return;
    let prepared = null, finished = false;
    port.onMessage.addListener(message => {
      let result = { state: "unavailable", message: changed };
      try {
        if (!finished && validTarget(message)) {
          if (message.action === "prepare" && !prepared) {
            const target = current();
            if (target && target.fields.every(el => el.value === "")) {
              prepared = { ...target, url: location.href, edits: target.fields.map(editedVersion),
                expires: performance.now() + 30000 };
              port.postMessage({ state: "ready" });
              return;
            }
            if (target) result.message = occupied;
          } else if (message.action === "fill" && prepared && fill(prepared, message.code)) {
            result = { state: "filled" };
          }
        }
      } catch { /* A site may replace the form synchronously during an input event. */ }
      finished = true;
      prepared = null;
      port.postMessage(result);
    });
    port.onDisconnect.addListener(() => { prepared = null; });
  });
})();
