"use strict";

function registrationPassword(length, includeSymbols) {
  if (!Number.isInteger(length) || length < 16 || length > 64) throw new RangeError("Недопустимая длина пароля.");
  const alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" + (includeSymbols ? "!@#$%&*+-=?_" : "");
  const limit = 256 - (256 % alphabet.length);
  const bytes = new Uint8Array(length * 2);
  for (;;) {
    let value = "";
    while (value.length < length) {
      crypto.getRandomValues(bytes);
      for (const byte of bytes) {
        if (byte < limit) value += alphabet[byte % alphabet.length];
        if (value.length === length) break;
      }
    }
    // Conditioning a uniform candidate on the requested groups leaves their positions random.
    if (/[a-z]/.test(value) && /[A-Z]/.test(value) && /[0-9]/.test(value) &&
        (!includeSymbols || /[^a-zA-Z0-9]/.test(value))) return value;
  }
}

function registrationPanel(request, run, unlinked, openEmail) {
  const field = name => document.getElementById("registration-" + name);
  const panel = field("panel");
  const feedback = field("feedback");
  const password = field("password");
  const length = field("length");
  let state = null;
  let cardId = null;
  let revision = 0;

  function mask(hidden) {
    password.type = hidden ? "password" : "text";
    field("reveal").textContent = hidden ? "Показать" : "Скрыть";
    field("reveal").setAttribute("aria-pressed", String(!hidden));
  }

  function clear() {
    revision++;
    state = null;
    cardId = null;
    password.value = "";
    mask(true);
    field("generator").reset();
    field("auth").reset();
    field("auth").hidden = field("generator").hidden = true;
    field("reuse").hidden = field("refresh").hidden = true;
    field("lock").hidden = true;
    field("main").hidden = false;
    field("email").textContent = "Только почтовый адрес";
    field("email").setAttribute("aria-expanded", "false");
    field("address").textContent = field("note").textContent = feedback.textContent = "";
    panel.hidden = true;
    document.getElementById("email-panel").hidden = false;
  }

  function generate() {
    const valid = length.checkValidity();
    password.value = valid ? registrationPassword(length.valueAsNumber, field("symbols").checked) : "";
    field("apply").disabled = !valid;
    feedback.textContent = valid ? "" : `Выберите длину от ${length.min} до ${length.max} символов.`;
  }

  function render(result) {
    clear();
    state = result.state;
    cardId = result.id || null;
    if (state === "unlinked") { unlinked(); return true; }
    if (state === "unavailable" && !result.available && !result.reason) return false;
    if (!["locked", "new", "empty", "saved", "saved-only", "filled", "unavailable"].includes(state)) return false;
    panel.hidden = false;
    document.getElementById("email-panel").hidden = true;
    field("address").textContent = result.address || "";
    field("lock").hidden = !["new", "empty", "saved", "saved-only", "filled"].includes(state);
    const note = field("note");
    if (state === "unavailable") {
      note.textContent = result.reason || result.message || "Обновите форму, чтобы проверить возможность регистрации.";
      field("refresh").hidden = false;
    } else if (state === "locked") {
      note.textContent = "Разблокируйте Укрытие, чтобы сохранить адрес и пароль для этого сайта.";
      field("auth").hidden = false;
    } else if (state === "filled") {
      note.textContent = "Адрес и пароль сохранены в одной карточке.";
      feedback.textContent = "Поля заполнены. Завершите регистрацию на сайте.";
      if (result.mailCodeAvailable === true) {
        feedback.textContent = "Поля заполнены. Отправьте форму и откройте Укрытие на шаге подтверждения почты.";
      } else if (result.mailCodeAvailable === false) {
        feedback.textContent = "Поля заполнены. Подстановка кода пока недоступна. До отправки формы можно снова открыть расширение и нажать «Заполнить из карточки».";
      }
    } else if (state === "saved" || state === "saved-only") {
      note.textContent = "У этого адреса уже есть пароль. Его можно подставить в оба поля регистрации.";
      feedback.textContent = result.message || "";
      field("reuse").hidden = !cardId;
      field("refresh").hidden = Boolean(cardId);
    } else {
      const minimum = Math.max(16, Number.isInteger(result.minLength) ? result.minLength : 0);
      const maximum = Math.min(64, Number.isInteger(result.maxLength) && result.maxLength >= 0 ? result.maxLength : 64);
      if (minimum > maximum) {
        note.textContent = "Требования к длине на сайте несовместимы с диапазоном генератора от 16 до 64 символов.";
        field("refresh").hidden = false;
      } else {
        note.textContent = state === "new" ? "Укрытие создаст адрес и сохранит пароль в той же карточке. Она займёт одно место по тарифу."
          : "Укрытие сохранит пароль в карточке этого адреса.";
        field("generator").hidden = false;
        length.min = String(minimum);
        length.max = String(maximum);
        length.value = String(Math.max(minimum, Math.min(24, maximum)));
        generate();
      }
    }
    return true;
  }

  async function reload(preserveDraft = false) {
    const current = revision;
    const draft = preserveDraft && !field("generator").hidden ? password.value : "";
    const symbols = field("symbols").checked;
    const result = await request("registration-state");
    if (current !== revision) return;
    if (!render(result)) render({ state: "unavailable", reason: "Форма регистрации больше недоступна на этой странице." });
    if (draft && !field("generator").hidden && draft.length >= Number(length.min) && draft.length <= Number(length.max)) {
      length.value = String(draft.length);
      field("symbols").checked = symbols;
      password.value = draft;
    }
  }

  field("auth").addEventListener("submit", event => {
    event.preventDefault();
    run(field("unlock"), async () => {
      const current = revision;
      const pending = request("registration-unlock", {
        password: field("unlock-password").value, code: field("unlock-code").value.trim() || null
      });
      field("auth").reset();
      const result = await pending;
      if (current !== revision) return;
      if (!render(result)) render({ state: "unavailable", reason: "Форма регистрации изменилась." });
      if (!field("generator").hidden) length.focus();
      if (!field("reuse").hidden) field("reuse").focus();
    }, feedback);
  });
  length.addEventListener("input", generate);
  field("symbols").addEventListener("change", generate);
  field("reveal").addEventListener("click", () => mask(password.type !== "password"));
  field("regenerate").addEventListener("click", generate);
  field("refresh").addEventListener("click", () => run(field("refresh"), reload, feedback));
  field("lock").addEventListener("click", () => run(field("lock"), async () => {
    const result = await request("login-lock");
    render(result);
    if (result.state === "locked") field("unlock-password").focus();
  }, feedback));
  field("email").addEventListener("click", () => run(field("email"), async () => {
    const email = document.getElementById("email-panel");
    if (email.hidden) {
      const current = revision;
      await openEmail();
      if (current !== revision) return;
      mask(true);
      field("auth").reset();
      field("main").hidden = field("lock").hidden = true;
      field("email").textContent = "Вернуться к генератору";
      feedback.textContent = "";
      email.hidden = false;
      field("email").setAttribute("aria-expanded", "true");
    } else await reload(true);
  }, feedback));

  async function fill(reuse) {
    const current = revision;
    const extra = { expectedId: cardId };
    if (!reuse) {
      if (!length.checkValidity() || password.value.length !== length.valueAsNumber) throw new Error("Проверьте длину пароля.");
      extra.password = password.value;
    }
    mask(true);
    field("controls").disabled = true;
    feedback.textContent = reuse ? "Заполняю поля…" : "Сохраняю карточку и заполняю поля…";
    try {
      const result = await request(reuse ? "registration-reuse" : "registration-apply", extra);
      if (current !== revision) return;
      if (result.state === "stale") {
        await reload();
        feedback.textContent = result.message || "Карточка изменилась. Проверьте адрес и подтвердите действие ещё раз.";
      } else if (result.state === "unavailable") {
        feedback.textContent = result.message || result.reason || "Проверьте форму и требования сайта к паролю.";
        field("refresh").hidden = false;
      } else if (!render(result)) {
        throw new Error("Не удалось подтвердить результат. Проверьте карточку ещё раз.");
      }
    } catch (error) {
      field("refresh").hidden = false;
      throw error;
    } finally { field("controls").disabled = false; }
  }
  field("generator").addEventListener("submit", event => {
    event.preventDefault();
    run(field("apply"), () => fill(false), feedback);
  });
  field("reuse").addEventListener("click", () => run(field("reuse"), () => fill(true), feedback));
  return { render, clear };
}
