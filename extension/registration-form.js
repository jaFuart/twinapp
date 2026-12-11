(() => {
  "use strict";
  const context = globalThis.ukrytieRegistrationContext;
  if (!context || window !== window.top) return;
  const { documentKey, extensionWorker, localForm, visible, explicitEmail, editedVersion,
    insertedIdentifiers, registration, unrelated } = context;
  const insertedPasswords = new WeakMap();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  const loginOrReset = /(?:log[\s_-]?in|sign[\s_-]?in|войти|вход|авторизаци|recover|reset|forgot|old[\s_-]*(?:pass|pwd)|current[\s_-]*pass|chang(?:e|ing)[\s_-]*(?:my[\s_-]*)?(?:pass|pwd)|сброс|восстанов|смен[аи][\s_-]*парол|текущ[а-яё]*\s+парол)/i;
  const confirmation = /(?:confirm|repeat|again|retype|verify|pass(?:word)?[_-]?2\b|повтор|подтвер|подтвержд|ещ[её]\s+раз)/i;
  const formError = "Форма регистрации изменилась или недоступна. Проверьте поля и откройте расширение ещё раз.";
  const occupiedError = "В форме уже введены данные. Очистите поля, которые хотите заполнить.";
  const policyError = "Сгенерированный пароль не соответствует требованиям сайта.";

  function writable(input) {
    if (!visible(input) || input.matches(":disabled")) return false;
    const box = input.getBoundingClientRect();
    return box.width >= 4 && box.height >= 4;
  }

  function fieldLabel(input) {
    return [input.name, input.id, input.placeholder, input.getAttribute("aria-label"),
      ...Array.from(input.labels || [], label => label.textContent)].join(" ");
  }

  function ownWindow(target) {
    return !target || target.toLowerCase() === "_self";
  }

  function formAction(form) {
    return new URL(form.getAttribute("action") || location.href, document.baseURI).href;
  }

  function controlsFor(form) {
    if (form.method !== "post" || !localForm(form) ||
        !ownWindow(form.getAttribute("target") ?? document.querySelector("base[target]")?.target)) return null;
    const controls = Array.from(form.elements);
    // input[type=image] is omitted from HTMLFormElement.elements, including external submitters.
    const buttons = Array.from(document.querySelectorAll("button,input[type=image i],input[type=submit i]"))
      .filter(el => el.form === form && ["submit", "image"].includes(el.type));
    if (buttons.some(el => (el.hasAttribute("formmethod") && el.formMethod !== "post") ||
        !ownWindow(el.getAttribute("formtarget")))) return null;
    const inputs = controls.filter(el => el instanceof HTMLInputElement);
    const passwords = inputs.filter(el => el.type === "password");
    if (passwords.length !== 2 || !passwords.every(writable)) return null;
    const emails = inputs.filter(el => ["email", "text"].includes(el.type) && writable(el) &&
      (explicitEmail(el) || /(?:e[-_ ]?mail|электронн[а-яё]*\s+почт)/i.test(fieldLabel(el))));
    if (emails.length !== 1) return null;
    const hints = [location.pathname, form.id, form.className, form.name, form.getAttribute("aria-label"),
      new URL(formAction(form)).pathname, form.querySelector("legend,h1,h2")?.textContent,
      ...buttons.map(el => el instanceof HTMLButtonElement ? el.textContent : el.value)].join(" ");
    const hintsByField = passwords.map(fieldLabel);
    if (loginOrReset.test([hints, ...hintsByField].join(" ")) || unrelated.test(hints)) return null;
    const autocomplete = passwords.map(el => el.autocomplete.toLowerCase().split(/\s+/));
    if (autocomplete.some(h => h.includes("current-password") || h.includes("one-time-code"))) return null;
    // A signup marker also covers sites that omit autocomplete. Otherwise require
    // new-password hints and a labelled confirmation; a change-password page can look similar.
    if (!registration.test(hints)) {
      const heading = document.querySelector("h1")?.textContent || "";
      if (loginOrReset.test(heading) || !(registration.test(heading) ||
          (autocomplete.every(h => h.includes("new-password")) && hintsByField.some(h => confirmation.test(h))))) return null;
    }
    return { form, fields: [emails[0], ...passwords], buttons };
  }

  function currentForm() {
    if (document.visibilityState !== "visible") return null;
    const matches = Array.from(document.forms, controlsFor).filter(Boolean);
    return matches.length === 1 ? matches[0] : null;
  }

  function limits([, ...passwords]) {
    const maxima = passwords.map(el => el.maxLength).filter(n => n >= 0);
    return { minLength: Math.max(0, ...passwords.map(el => el.minLength)),
      maxLength: maxima.length ? Math.min(...maxima) : null };
  }

  function owned(input) {
    if (input.type !== "password") return input.value === insertedIdentifiers.get(input);
    const entry = insertedPasswords.get(input);
    return !!entry && entry.edit === editedVersion(input) && entry.value === input.value;
  }

  function accepts(input, value) {
    if (typeof value !== "string" || !value || /[\u0000\r\n]/.test(value) ||
        value.length < input.minLength || (input.maxLength >= 0 && value.length > input.maxLength)) return false;
    const check = document.createElement("input");
    check.type = input.type === "password" ? "password" : "email";
    if (input.hasAttribute("pattern")) check.pattern = input.pattern;
    check.value = value;
    return check.value === value && check.validity.valid;
  }

  function impediment(target, address, password) {
    if (!target) return { state: "unavailable", reason: "form", message: formError };
    const [email, ...passwords] = target.fields;
    if ((email.value && (!address || (email.value !== address && !owned(email)))) ||
        passwords.some(input => input.value && !owned(input)))
      return { state: "unavailable", reason: "occupied", message: occupiedError };
    if (!passwords.every(input => accepts(input, password)))
      return { state: "unavailable", reason: "policy", message: policyError };
    if (address != null && !accepts(email, address))
      return { state: "unavailable", reason: "address", message: "Поле почты не принимает адрес Укрытия." };
    return null;
  }

  function capture(target, address, password) {
    const { form, fields, buttons } = target;
    const action = formAction(form);
    return { form, fields, url: location.href, action,
      destinations: buttons.map(b => b.hasAttribute("formaction") ? b.formAction : action),
      edits: fields.map(editedVersion), before: fields.map(el => el.value),
      address, password, expires: performance.now() + 30000 };
  }

  function sameTarget(saved, expected, values) {
    if (location.href !== saved.url || performance.now() > saved.expires) return false;
    const current = currentForm();
    return current?.form === saved.form && formAction(current.form) === saved.action &&
      current.buttons.length === saved.destinations.length &&
      current.buttons.every((button, i) => (button.hasAttribute("formaction") ? button.formAction : saved.action) === saved.destinations[i]) &&
      current.fields.every((input, i) => input === saved.fields[i] &&
        editedVersion(input) === saved.edits[i] && input.value === expected[i] && accepts(input, values[i]));
  }

  function put(saved, address, password) {
    const expected = [...saved.before];
    const values = [address, password, password];
    if (password !== saved.password || !address || (saved.address != null && address !== saved.address) ||
        !sameTarget(saved, expected, values)) return false;
    const changed = [];
    let completed = false;
    try {
      for (const [i, input] of saved.fields.entries()) {
        if (input.value === values[i]) continue;
        changed.push(i);
        expected[i] = values[i];
        setter.call(input, values[i]);
        for (const event of ["input", "change"]) {
          input.dispatchEvent(new Event(event, { bubbles: true, composed: true }));
          if (!sameTarget(saved, expected, values)) return false;
        }
      }
      completed = saved.fields.every((input, i) => accepts(input, values[i]) && input.validity.valid);
      if (completed) {
        for (const i of changed) {
          const input = saved.fields[i];
          if (i === 0) insertedIdentifiers.set(input, values[i]);
          else insertedPasswords.set(input, { value: values[i], edit: editedVersion(input) });
        }
      }
      return completed;
    } finally {
      // Only undo our own writes on the original controls when a page handler changed the form.
      if (!completed) for (const i of changed) {
        const input = saved.fields[i];
        if (input.value === values[i] && editedVersion(input) === saved.edits[i]) setter.call(input, saved.before[i]);
      }
    }
  }

  function validMessage(message) {
    return message?.origin === location.origin && message.documentKey === documentKey;
  }

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message?.action !== "registration-probe" || !extensionWorker(sender)) return;
    const target = validMessage(message) && currentForm();
    respond(target ? { available: true, ...limits(target.fields),
      occupied: target.fields.some(input => input.value && !owned(input)) } : { available: false });
  });

  chrome.runtime.onConnect.addListener(port => {
    if (port.name !== "ukrytie-registration-v1" || !extensionWorker(port.sender)) return;
    let phase = "prepare", saved = null;
    port.onMessage.addListener(message => {
      let result = { state: "unavailable", reason: "form", message: formError };
      try {
        if (message?.action === phase && validMessage(message)) {
          if (phase === "prepare") {
            const target = currentForm();
            const error = impediment(target, message.address, message.password);
            if (!error) {
              saved = capture(target, message.address, message.password);
              phase = "fill";
              port.postMessage({ state: "ready" });
              return;
            }
            result = error;
          } else if (phase === "fill" && saved && put(saved, message.address, message.password)) {
            result = { state: "filled" };
          }
        }
      } catch { /* A site may replace the form synchronously during an event. */ }
      saved = null;
      phase = "finished";
      port.postMessage(result);
    });
    port.onDisconnect.addListener(() => { saved = null; });
  });
})();
