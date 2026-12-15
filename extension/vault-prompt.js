"use strict";

// This template lives only in the browser's extension UI, never in a site.
function vaultPrompt(prefix) {
  const field = name => document.getElementById(prefix + "-" + name);
  const form = field("auth");
  const submit = field("unlock");
  const submitLabel = submit.textContent;
  const prompt = document.getElementById("vault-prompt").content.cloneNode(true);
  for (const item of prompt.querySelectorAll("[data-field]")) {
    item.id = prefix + "-" + item.dataset.field;
    if (item.matches("input, select")) item.setAttribute("aria-describedby", prefix + "-vault-help");
  }
  submit.before(prompt);
  const mode = field("vault-mode");
  const key = field("vault-key");
  const master = field("master-password");
  const confirm = field("master-confirm");
  const account = prefix === "login" ? field("password") : field("unlock-password");
  const code = prefix === "login" ? field("code") : field("unlock-code");
  let configured = false;

  function show(input, visible) {
    input.disabled = input.parentElement.hidden = !visible;
    if (!visible) input.value = "";
  }

  function render(choice) {
    show(key, choice !== "master");
    show(master, choice === "set" || choice === "master");
    show(confirm, choice === "set");
    master.previousElementSibling.textContent = choice === "set" ? "Новый мастер-пароль" : "Мастер-пароль";
    submit.textContent = choice === "forget" ? "Удалить копию и открыть"
      : choice === "set" ? "Сохранить копию и открыть" : submitLabel;
    field("vault-help").textContent = ({
      key: configured ? "Однократный вход. Мастер-пароль останется прежним."
        : "Создайте ключ в кабинете через «Настройки» → «Ключ хранилища». Ключ останется на устройстве.",
      master: "Мастер-пароль проверяется в расширении. Если забыли его, выберите вход по ключу.",
      set: "От 12 до 256 символов. Придумайте отдельную фразу. Зашифрованная копия ключа останется в этом расширении. Сохраните исходный ключ отдельно.",
      forget: "Расширение удалит локальную копию ключа. Для следующего входа понадобится исходный ключ. Карточки сохранятся."
    })[choice];
  }

  function configure(enabled) {
    configured = enabled;
    mode.replaceChildren();
    if (configured) mode.add(new Option("Мастер-пароль", "master", true, true));
    mode.add(new Option("Ключ хранилища", "key", !enabled, !enabled));
    mode.add(new Option(configured ? "Сменить мастер-пароль" : "Настроить мастер-пароль", "set"));
    if (configured) mode.add(new Option("Удалить локальную копию ключа", "forget"));
    form.reset();
  }

  mode.addEventListener("change", () => {
    master.value = confirm.value = "";
    field("feedback").textContent = "";
    render(mode.value);
  });
  form.addEventListener("reset", () => render(configured ? "master" : "key"));
  configure(false);

  function take() {
    const data = { password: account.value, code: code.value.trim() || null, vaultMode: mode.value };
    if (!key.disabled) data.vaultKey = key.value.trim();
    if (!master.disabled) data.masterPassword = master.value;
    if (!confirm.disabled && confirm.value !== master.value) {
      confirm.value = "";
      confirm.focus();
      throw new Error("Мастер-пароли не совпадают. Повторите ввод.");
    }
    // Clear the fields immediately, including on a failed unlock. Keep the selected mode for retry.
    for (const input of form.querySelectorAll("input")) input.value = "";
    return data;
  }

  return { configure, take };
}
