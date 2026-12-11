// A port stays attached to the document that checked the form. It cannot follow a navigation.
export async function loginDocument(tabId, origin, documentId) {
  if (!Number.isInteger(tabId) || !origin) return null;
  try {
    const target = documentId ? { documentId } : { frameId: 0 };
    const reply = await chrome.tabs.sendMessage(tabId, { action: "login-document", origin }, target);
    return typeof reply?.documentKey === "string" ? reply.documentKey : null;
  } catch {
    return null;
  }
}

export function exchange(port, message, expectedState) {
  return new Promise((resolve, reject) => {
    const lost = () => {
      void chrome.runtime.lastError;
      finish(new Error("Страница изменилась. Откройте расширение снова."));
    };
    const receive = reply => {
      if (reply?.state === expectedState) finish();
      else finish(new Error(reply?.message || "Подходящая форма входа не найдена."));
    };
    const timer = setTimeout(lost, 4000);
    function finish(error) {
      clearTimeout(timer);
      port.onMessage.removeListener(receive);
      port.onDisconnect.removeListener(lost);
      if (error) reject(error);
      else resolve();
    }
    port.onMessage.addListener(receive);
    port.onDisconnect.addListener(lost);
    try { port.postMessage(message); } catch { lost(); }
  });
}

export async function fillLoginForm(target, getCredentials) {
  const port = chrome.tabs.connect(target.tabId, { name: "ukrytie-login-fill-v1", frameId: 0 });
  const context = { origin: target.origin, documentKey: target.documentKey };
  try {
    await exchange(port, { action: "prepare", ...context }, "ready");
    const { login, address, password } = await getCredentials();
    if (typeof login !== "string" || !login || typeof address !== "string" ||
        typeof password !== "string" || !password) throw new Error("В этой карточке нет данных для входа.");
    await exchange(port, { action: "fill", ...context, login, address, password }, "filled");
  } finally {
    port.disconnect();
  }
}
