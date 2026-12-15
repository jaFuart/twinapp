export interface Identity {
  id: string;
  label: string;
  site_host: string | null;
  login_origin?: string | null;
  note: string;
  version: number;
  created_at: number;
  email_alias: {
    address: string;
    state: string;
    muted: boolean;
    forwarding_enabled: boolean;
    forwarding_effective?: boolean;
  };
}
export interface Message {
  id: string;
  identity_id: string;
  conversation_id: string;
  sender: string;
  subject: string;
  body_text: string;
  created_at: number;
  read: boolean;
  direction: string;
  state: string;
  safe_reply?: boolean;
}
export interface Plan {
  id: string;
  name: string;
  price_minor: number;
  currency: string;
  period_days: number;
  aliases: number;
  incoming: number;
  replies: number;
  retention_days: number;
  storage_mib: number;
}
export interface Catalog {
  plans: Plan[];
  checkout_available: boolean;
  payment_mode: string;
  renewal_mode: string;
}
export interface Subscription {
  plan_id: string;
  name: string;
  status: string;
  period_end?: number | null;
}
export interface Forward {
  inbound_paused?: boolean;
  outbound_paused?: boolean;
  address: string | null;
  pending_address: string | null;
}
export interface Space {
  phoneLab: boolean;
  identities: Identity[];
  messages: Message[];
  quota: { used: number; limit: number };
  email: string;
  nextCursor?: string | null;
  blocks?: Record<string, { id: string; sender: string }[]>;
  forwarding: Forward;
  subscription: Subscription;
  catalog: Catalog;
}
export const demoCatalog: Catalog = {
  plans: [
    {
      id: "free-v1",
      name: "Free",
      price_minor: 0,
      currency: "RUB",
      period_days: 30,
      aliases: 3,
      incoming: 500,
      replies: 20,
      retention_days: 7,
      storage_mib: 50,
    },
    {
      id: "plus-v1",
      name: "Plus",
      price_minor: 29900,
      currency: "RUB",
      period_days: 30,
      aliases: 50,
      incoming: 5000,
      replies: 200,
      retention_days: 30,
      storage_mib: 250,
    },
  ],
  checkout_available: false,
  payment_mode: "unavailable",
  renewal_mode: "manual",
};
const labels = ["Покупки", "Объявления", "Подписки"];
const sites = ["ozon.ru", "avito.ru", "kinopoisk.ru"];
const hosts = ["market.wren", "board.iris", "media.luna"];
const subjects = [
  "Ваш заказ готов к выдаче",
  "Новый отклик на ваше объявление",
  "Ваша подборка фильмов уже здесь",
];
const bodies = [
  "Заказ ждёт вас в пункте выдачи. Заберите его в удобное время.",
  "Здравствуйте! Подскажите, объявление ещё актуально?",
  "Мы собрали премьеры и фильмы по вашим интересам. Приятного просмотра!",
];
export function demoSpace(): Space {
  const now = new Date();
  function sampleTime(i: number) {
    const date = new Date(now);
    date.setDate(date.getDate() - (i === 2 ? 1 : 0));
    date.setHours(
      i === 0 ? 10 : i === 1 ? 9 : 18,
      i === 0 ? 42 : i === 1 ? 15 : 30,
      0,
      0,
    );
    if (date > now) date.setDate(date.getDate() - 1);
    return Math.floor(date.getTime() / 1000);
  }
  return {
    phoneLab:
      location.protocol === "file:" ||
      ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname),
    identities: labels.map((label, i) => ({
      id: "c" + i,
      label,
      site_host: sites[i],
      note: "",
      version: 1,
      created_at: sampleTime(i),
      email_alias: {
        address: hosts[i] + "@twin.test",
        state: "active",
        muted: false,
        forwarding_enabled: false,
      },
    })),
    messages: subjects.map((subject, i) => ({
      id: "m" + i,
      identity_id: "c" + i,
      conversation_id: "t" + i,
      sender: ["orders@ozon.test", "message@avito.test", "news@kinopoisk.test"][
        i
      ],
      subject,
      body_text: bodies[i],
      created_at: sampleTime(i),
      read: i === 2,
      direction: "inbound",
      state: "received",
    })),
    quota: { used: 3, limit: 50 },
    email: "",
    forwarding: { address: null, pending_address: null },
    catalog: demoCatalog,
    subscription: { name: "Plus", plan_id: "plus-v1", status: "demo" },
  };
}
export function localSpace(): Space {
  const defaults = demoSpace();
  try {
    const value = JSON.parse(
      sessionStorage.getItem("ukrytie.demo.v1") || "null",
    );
    if (
      value &&
      Array.isArray(value.identities) &&
      Array.isArray(value.messages) &&
      value.quota &&
      value.subscription
    )
      return {
        ...defaults,
        ...value,
        phoneLab: defaults.phoneLab,
        catalog: demoCatalog,
      };
  } catch {
    /* Fresh session. */
  }
  return defaults;
}
let csrf = "";
export const setCsrf = (value: string) => {
  csrf = value;
};
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code = "",
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
  extra: Record<string, string> = {},
): Promise<T> {
  if (
    location.protocol === "file:" ||
    document.documentElement.dataset.preview === "demo"
  )
    throw new ApiError(
      503,
      "Для входа в аккаунт запустите сервер проекта. В этом просмотре доступен деморежим.",
    );
  let response: Response;
  try {
    response = await fetch("/api/v1" + path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(data !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...extra,
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
  } catch {
    throw new ApiError(
      0,
      "Не удалось связаться с сервером. Проверьте подключение и повторите попытку.",
    );
  }
  if (
    !response.headers.get("content-type")?.includes("application/json") &&
    response.status !== 204
  )
    throw new ApiError(
      503,
      "Сервер кабинета недоступен. Проверьте, запущен ли локальный стенд.",
    );
  const result = response.status === 204 ? {} : await response.json();
  if (!response.ok) {
    const detail = result.detail;
    const message =
      result.error?.message_ru ||
      result.error?.message ||
      (typeof detail === "string" ? detail : detail?.message) ||
      result.message ||
      (response.status === 422
        ? "Проверьте заполненные поля."
        : "Действие не выполнено. Обновите страницу и попробуйте ещё раз.");
    throw new ApiError(response.status, message, result.error?.code);
  }
  return result as T;
}
export async function fetchSpace(me: {
  email: string;
  features?: { phone_lab?: boolean };
}): Promise<Space> {
  const [ids, msgs, forwarding, subscription, catalog] = await Promise.all([
    api<{ items: Identity[]; quota: Space["quota"] }>("/identities?limit=100"),
    api<{ items: Message[]; next_cursor: string | null }>("/messages?limit=50"),
    api<Forward>("/me/forwarding"),
    api<Subscription>("/me/subscription"),
    api<Catalog>("/plans"),
  ]);
  return {
    phoneLab: me.features?.phone_lab === true,
    identities: ids.items,
    messages: msgs.items.map(normalizeMessage),
    nextCursor: msgs.next_cursor,
    quota: ids.quota,
    email: me.email,
    forwarding,
    subscription,
    catalog,
  };
}
export function normalizeMessage(m: Message): Message {
  return {
    ...m,
    direction:
      m.direction === "out"
        ? "outbound"
        : m.direction === "in"
          ? "inbound"
          : m.direction,
  };
}
export function deliveryLabel(state: string) {
  return (
    (
      {
        queued: "В очереди",
        deferred: "Доставка отложена",
        accepted_by_provider: "Принято почтовым провайдером",
        quarantine: "В карантине",
        unknown_after_submit: "Результат уточняется",
        cancelled: "Отменено",
        bounced: "Возвращено",
        permanent_failure: "Ошибка доставки",
        demo: "Деморежим",
        inbox: "Получено",
      } as Record<string, string>
    )[state] || "Проверяется"
  );
}
export function service(c: Identity | undefined) {
  const host = c?.site_host || "";
  const label = c?.label.toLowerCase() || "";
  if (host === "ozon.ru" || label.includes("покуп"))
    return {
      kind: "shop",
      name: host === "ozon.ru" ? "Ozon" : c?.label || "Покупки",
    };
  if (host === "avito.ru" || label.includes("объяв"))
    return {
      kind: "board",
      name: host === "avito.ru" ? "Авито" : c?.label || "Объявления",
    };
  if (host === "kinopoisk.ru" || label.includes("подпис"))
    return {
      kind: "media",
      name: host === "kinopoisk.ru" ? "Кинопоиск" : c?.label || "Подписки",
    };
  return { kind: "other", name: c?.label || "Контакт" };
}
export function dateLabel(stamp: number | string) {
  const d = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
  if (!Number.isFinite(d.getTime())) return "";
  const now = new Date(),
    yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  if (d.toDateString() === now.toDateString())
    return d.toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
    });
  if (d.toDateString() === yesterday.toDateString()) return "Вчера";
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}
