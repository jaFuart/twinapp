import { exchange } from "./login-form-port.js";
import { checkVault, currentPassword } from "./vault-access.js";
import { updatePassword } from "./vault-crypto.js";

const reasons = {
  quota: "Закончились свободные места для нового адреса.",
  inactive: "Адрес для этого сайта отключён или удалён.",
  ambiguous: "К этому сайту относятся несколько карточек. Сначала выберите адрес в кабинете.",
  different_login: "В карточке этого адреса уже сохранён другой логин."
};

const validAddress = value => typeof value === "string" && /^[^\s@]+@[^\s@]+$/.test(value);
const unavailable = message => ({ state: "unavailable", available: true, reason: message, message });

export async function probeRegistration(target) {
  const { origin, documentKey } = target;
  const form = await chrome.tabs.sendMessage(target.tabId, { action: "registration-probe", origin, documentKey },
    { frameId: 0 }).catch(() => null);
  if (!form?.available) return null;
  return { available: true, minLength: form.minLength, maxLength: form.maxLength };
}

export async function registrationFlow(target, form, { call, current, remember, beginMail, vault }) {
  const card = await call("/credentials/registration-status");
  await current();
  checkVault(vault, card.key_id);
  if (card.state === "unavailable") return unavailable(reasons[card.reason] || "Регистрация для этого адреса недоступна.");
  if (!["new", "empty", "saved"].includes(card.state) ||
      (card.state !== "new" && (!card.id || !validAddress(card.address)))) {
    throw new Error("Сервер вернул неполные данные карточки. Откройте расширение ещё раз.");
  }
  if (["registration-state", "registration-unlock"].includes(target.action)) {
    return { ...form, state: card.state, id: card.id, address: card.address };
  }
  const reuse = target.action === "registration-reuse";
  if ((target.expectedId ?? null) !== (card.id ?? null) || (card.state === "saved") !== reuse) {
    return { state: "stale", message: "Карточка для этого сайта изменилась. Проверьте её ещё раз." };
  }
  let password = target.password;
  if (reuse) {
    const stored = await call("/credentials/fill", { identity_id: card.id });
    await current();
    if (stored.login !== card.address || stored.address !== card.address || stored.box?.version !== card.version) {
      return { state: "stale", message: "Данные карточки изменились. Проверьте адрес." };
    }
    password = await currentPassword(vault, card.id, stored.box);
    await current();
  } else if (typeof password !== "string" || password.length < 16 || password.length > 64) {
    return unavailable("Выберите длину от 16 до 64 символов и сгенерируйте пароль.");
  }
  const port = chrome.tabs.connect(target.tabId, { name: "ukrytie-registration-v1", frameId: 0 });
  const documentTarget = { origin: target.origin, documentKey: target.documentKey };
  try {
    try {
      await exchange(port, { ...documentTarget, action: "prepare", password, address: card.address }, "ready");
    } catch (error) {
      return unavailable(error.message);
    }
    await current();
    let saved = card;
    if (!reuse) {
      const id = card.id || crypto.randomUUID();
      const box = await updatePassword(vault, id, card.version, null, password);
      await current();
      try {
        saved = await call("/credentials/registration", { expected_id: card.id ?? null, box });
      } catch (error) {
        if (error.status === 409 || error.code === "QUOTA_EXCEEDED") {
          return { state: "stale", message: error.message };
        }
        if (!error.status || error.status >= 500) {
          return { state: "stale", message: "Сервер не подтвердил сохранение. Проверьте карточку перед повтором." };
        }
        throw error;
      }
      if (saved.id !== id || !validAddress(saved.address) || (card.id && saved.address !== card.address)) {
        return { state: "stale", message: "Не удалось сверить адрес сохранённой карточки. Обновите её состояние." };
      }
    }
    try {
      await remember();
      await current();
      const activate = await beginMail(saved).catch(error => {
        if (error.status === 401 || error.status === 403) throw error;
        return null;
      });
      await current();
      await exchange(port, { ...documentTarget, action: "fill", address: saved.address, password }, "filled");
      const mailCodeAvailable = activate ? await activate().then(() => true, () => false) : false;
      return { state: "filled", id: saved.id, address: saved.address, mailCodeAvailable };
    } catch {
      return { state: "saved-only", id: saved.id, address: saved.address,
        message: "Данные уже в карточке. Проверьте форму и нажмите «Заполнить из карточки»." };
    }
  } finally {
    port.disconnect();
  }
}
