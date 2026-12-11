"use strict";

function registrationCodePanel(request, run, unlinked) {
  const field = name => document.getElementById("mail-code-" + name);
  const panel = field("panel");
  const auth = field("auth");
  const feedback = field("feedback");
  const fill = field("fill");
  let revision = 0;

  function clear() {
    revision++;
    panel.hidden = true;
    auth.reset();
    field("address").textContent = "";
    feedback.textContent = "";
  }

  function show(result) {
    const state = result.state;
    if (state === "unlinked") { unlinked(); return; }
    if (typeof result.address === "string") field("address").textContent = result.address;
    field("destination").hidden = !field("address").textContent;
    auth.hidden = state !== "locked";
    fill.hidden = !["ready", "waiting", "unavailable"].includes(state);
    fill.textContent = state === "ready" ? "Подставить код из письма" : "Проверить ещё раз";
    field("lock").hidden = !["ready", "waiting", "filled", "unavailable"].includes(state);
    field("note").hidden = !["ready", "waiting"].includes(state);
    feedback.textContent = ({
      ready: "",
      locked: "Разблокируйте Укрытие, чтобы подставить код для этого сайта.",
      waiting: "Подходящее письмо пока не найдено. Проверьте ещё раз, когда оно придёт.",
      filled: "Код подставлен. Подтвердите регистрацию на сайте.",
      expired: "Время подстановки истекло. Вернитесь к форме регистрации, заполните её из карточки и запросите новое письмо.",
      unavailable: result.message || "Проверьте, что открыта форма подтверждения и поле кода пустое."
    })[state] ?? "Состояние регистрации изменилось. Откройте расширение ещё раз.";
  }

  function open(result) {
    if (result.state === "unlinked") { unlinked(); return true; }
    if (!["ready", "locked", "expired"].includes(result.state)) return false;
    panel.hidden = false;
    document.getElementById("email-panel").hidden = true;
    show(result);
    return true;
  }

  async function perform(action, fields, checking) {
    const current = revision;
    feedback.textContent = checking;
    const result = await request(action, fields);
    if (current !== revision) return;
    show(result);
    if (result.state === "locked") field("password").focus();
    if (result.state === "ready") fill.focus();
  }

  auth.addEventListener("submit", event => {
    event.preventDefault();
    run(field("unlock"), () => {
      const proof = { password: field("password").value, code: field("mfa").value.trim() || null };
      auth.reset();
      return perform("registration-code-unlock", proof, "Проверяю доступ…");
    }, feedback);
  });
  fill.addEventListener("click", () => run(fill, () =>
    perform("registration-code-fill", {}, "Ищу письмо с кодом…"), feedback));
  field("lock").addEventListener("click", () => run(field("lock"), () =>
    perform("login-lock", {}, "Блокирую доступ…"), feedback));
  return { clear, open };
}
