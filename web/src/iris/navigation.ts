import type { AuthMode } from "../auth-view";
export const pages = {
  home: "Главная",
  scan: "Уровень защиты",
  watch: "Мониторинг",
  pay: "Подписки",
  cards: "Все маски",
  fav: "Избранное",
  ignored: "Скрытые",
  trash: "Корзина",
  inbox: "Все входящие",
  mail: "Письма",
  sms: "Сообщения",
  calls: "Звонки",
  settings: "Настройки",
  security: "Безопасность",
  data: "Данные",
  plans: "Тариф и лимиты",
};
export type Page = keyof typeof pages;
export const isCards = (page: Page) => ["cards", "fav", "ignored", "trash"].includes(page);
export const isMail = (page: Page) => page === "mail" || page === "inbox";
export const isSettings = (page: Page) => ["settings", "security", "data"].includes(page);
export const popups = [
  "design",
  "about",
  "guide",
  "privacy",
  "platforms",
  "import",
  "extension",
  "new",
  "sample",
  "account",
  "compose",
  "search",
] as const;
export type Popup = (typeof popups)[number];
export function isPopup(path: string): path is Popup {
  return popups.some((p) => p === path);
}
export type CardPanel = "mail" | "vault" | "phone" | "share";
export type Overlay = {
  kind: Popup | "contact" | "copy";
  generate?: boolean;
  addFields?: boolean;
  id?: string;
  panel?: CardPanel;
};
export type View =
  | { kind: "site"; path: string }
  | { kind: "app" | "demo"; page: Page }
  | { kind: "auth"; mode: AuthMode; token?: string };
export const offline =
  location.protocol === "file:" || document.documentElement.dataset.preview === "demo";
const legacy: Record<string, Page> = {
  contacts: "cards",
  overview: "home",
  settings: "settings",
  inbox: "inbox",
  plans: "plans",
};
export function parseView(): View {
  const hash = location.hash.slice(1);
  if (hash.startsWith("/") && Object.hasOwn(legacy, hash.slice(1)))
    return { kind: "app", page: legacy[hash.slice(1)] };
  const [key, id] = hash.split("/");
  if (key === "app" || key === "demo")
    return { kind: key, page: Object.hasOwn(pages, id) ? (id as Page) : "cards" };
  if (key === "login" || key === "signup")
    return { kind: "auth", mode: key === "login" ? "login" : "register" };
  if (!hash && offline) return { kind: "demo", page: "cards" };
  return {
    kind: "site",
    path: ["plans", "feature", "gallery", "stories", "help", "steps"].includes(key)
      ? hash
      : "site",
  };
}
export function tokenLink() {
  const params = new URLSearchParams(location.search),
    action = params.get("action") || "";
  const token =
    new URLSearchParams(location.hash.slice(1)).get("token") ||
    (action === "invitation" ? "" : params.get("token")) ||
    "";
  return token &&
    ["verify-email", "reset", "forwarding", "email-change", "invitation"].includes(action)
    ? { kind: "auth" as const, mode: action as AuthMode, token }
    : null;
}
export function initialView(): View {
  const token = tokenLink();
  if (token) return token;
  const params = new URLSearchParams(location.search);
  if (params.has("InvId") || params.has("invoice")) return { kind: "app", page: "plans" };
  if (params.has("conversation")) return { kind: "app", page: "inbox" };
  if (params.get("contact") === "login") return { kind: "app", page: "cards" };
  return parseView();
}
