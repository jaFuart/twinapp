import { exampleLetters } from "./pult/demo";

export const demoSession = "twin.demo.v2";
export interface Identity {
  sampleRevision?: number;
  demoPhone?: string;
  organizer?: { star: boolean; category: string; folder: "active" | "ignored" | "trash"; version: number };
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
    screen_senders?: boolean;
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
  expires_at?: number;
  created_at: number;
  read: boolean;
  direction: string;
  state: string;
  safe_reply?: boolean;
  forward_state?: string;
  attachments?: {id: string; name: string; type: string; size: number}[];
  channel?: "sms" | "call" | "event" | "reminder";
  lab?: boolean;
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
export interface Renewal {
  id: string;
  version: number;
  name: string;
  identity_id: string | null;
  amount_minor: number;
  first_date: string;
  interval: "week" | "month" | "quarter" | "year" | "once";
  notice_days: number;
  card_name?: string;
  last4: string;
  active: boolean;
}
export interface Activity {
  id: string; identity_id: string; created_at: number;
  number: string; kind: "sms" | "call"; direction: "in" | "out";
  text?: string; state: string; lab: boolean;
}
export interface Space {
  reminders?: Renewal[];
  activity?: Activity[];
  phoneLab: boolean;
  privateVault?: boolean;
  userId?: string;
  mfa?: boolean;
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
const samples = [
  ["Яндекс", "yandex.ru", "taxi.34", "22-96"],
  ["Avito", "avito.ru", "offer.41", "31-89"],
  ["Ozon", "ozon.ru", "shop.48", "30-85"],
  ["Telegram", "telegram.org", "chat.55", "13-36"],
  ["Кинопоиск", "kinopoisk.ru", "film.62", "16-38"],
  ["VK", "vk.com", "share.69", "68-16"],
  ["Wildberries", "wildberries.ru", "fit.76", "12-28"],
  ["hh.ru", "hh.ru", "hire.83", "45-01"],
  ["Figma", "figma.com", "sketch.90", "30-73"],
  ["Ламода", "lamoda.ru", "look.97", "13-07"],
  ["Додо Пицца", "dodopizza.ru", "pizza.104", "74-50"],
  ["Okko", "okko.tv", "show.111", "09-05"],
];
const exampleMail: [number, string, string, string][] = [
  [
    2,
    "Код подтверждения",
    "Подтвердите вход в личный кабинет. Код подтверждения 614208 действует пять минут.",
    "orders@ozon.test",
  ],
  [
    0,
    "Поездка завершена",
    "Спасибо за поездку! Электронный чек на сумму 480 ₽ сохранён в разделе «История».",
    "taxi@yandex.test",
  ],
  [
    4,
    "Премьера в вашей подборке",
    "В библиотеке появился новый фильм из вашего списка. Приятного просмотра!",
    "news@kinopoisk.test",
  ],
  [
    8,
    "Приглашение в команду",
    "Вас пригласили в проект «Семейный альбом». Откройте список команд в приложении.",
    "team@figma.test",
  ],
  [7, "Новые вакансии за неделю", "Мы подобрали вакансии по вашим параметрам.", "news@hh.test"],
  [5, "Уведомление о входе", "В демо-профиль выполнен вход через браузер.", "hello@vk.test"],
  [
    1,
    "Новый отклик на ваше объявление",
    "Здравствуйте! Подскажите, объявление ещё актуально?",
    "message@avito.test",
  ],
  [
    2,
    "Ваш заказ готов к выдаче",
    "Заказ ждёт вас в пункте выдачи. Заберите его в удобное время.",
    "orders@ozon.test",
  ],
];
export function demoSpace(): Space {
  const now = Math.floor(Date.now() / 1000);
  return {
    phoneLab:
      location.protocol === "file:" ||
      ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname),
    reminders: ([
      ["Кинопоиск","c4",29900,4],["Яндекс","c0",39900,12],["Okko","c11",19900,24],
    ] as const).map(([name,identity_id,amount_minor,day],i)=>({
      id:"rem"+i,version:1,name,identity_id,amount_minor,
      first_date:new Date(Date.UTC(new Date().getFullYear(),new Date().getMonth()-1,day)).toISOString().slice(0,10),
      interval:"month" as const,notice_days:2,last4:"",active:true,
    })),
    identities: samples.map(([label, site, alias, phone], i) => ({
      id: "c" + i,
      label,
      site_host: site,
      note: "",
      version: 1,
      created_at: now - i * 192000,
      demoPhone: "+7 (000) 000-" + phone,
      email_alias: {
        address: alias + "@twin.example",
        state: "active",
        muted: false,
        forwarding_enabled: false,
      },
    })),
    messages: [...exampleLetters(now), ...exampleMail.map<Message>(([index, subject, body, sender], i) => ({
      id: "m" + i,
      identity_id: "c" + index,
      conversation_id: "t" + i,
      sender,
      subject,
      body_text: body,
      created_at: now - [120, 4800, 86400, 259200, 604800, 864000, 1100000, 1900000][i],
      read: i > 1,
      direction: "inbound",
      state: "received",
    }))].sort((a,b)=>b.created_at-a.created_at),
    quota: { used: samples.length, limit: 50 },
    email: "",
    forwarding: { address: null, pending_address: null },
    catalog: demoCatalog,
    subscription: { name: "Plus", plan_id: "plus-v1", status: "demo" },
  };
}
export function localSpace(): Space {
  const defaults = demoSpace();
  try {
    const value = JSON.parse(sessionStorage.getItem(demoSession) || "null");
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
  if (location.protocol === "file:" || document.documentElement.dataset.preview === "demo")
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
  id?: string;
  mfa_enabled?: boolean;
  email: string;
  features?: { phone_lab?: boolean; private_vault?: boolean };
}): Promise<Space> {
  const [ids, msgs, forwarding, subscription, catalog, reminders, activity] = await Promise.all([
    api<{ items: Identity[]; quota: Space["quota"] }>("/identities?limit=100"),
    api<{ items: Message[]; next_cursor: string | null }>("/messages?limit=50"),
    api<Forward>("/me/forwarding"),
    api<Subscription>("/me/subscription"),
    api<Catalog>("/plans"),
    api<{items: Renewal[]}>("/me/reminders"),
    me.features?.phone_lab ? api<{items: Activity[]}>("/me/activity") : {items: []},
  ]);
  return {
    userId: me.id,
    mfa: me.mfa_enabled,
    phoneLab: me.features?.phone_lab === true,
    privateVault: me.features?.private_vault === true,
    identities: ids.items,
    reminders: reminders.items,
    activity: activity.items,
    messages: msgs.items.map(normalizeMessage),
    nextCursor: msgs.next_cursor,
    quota: ids.quota,
    email: me.email,
    forwarding,
    subscription,
    catalog,
  };
}
// Preserve additional pages when a background refresh overlaps the current inbox.
export function mergeMessagePages(fresh: Space, previous: Space | null): Space {
  if (
    !previous ||
    !fresh.userId ||
    fresh.userId !== previous.userId ||
    !fresh.nextCursor ||
    previous.messages.length <= fresh.messages.length
  )
    return fresh;
  const boundary = fresh.messages.at(-1)?.id;
  const overlap = previous.messages.findIndex((m) => m.id === boundary);
  if (overlap < 0) return fresh;
  const seen = new Set(fresh.messages.map((m) => m.id));
  const contacts = new Set(fresh.identities.map((c) => c.id));
  const now = Date.now() / 1000;
  const older = previous.messages
    .slice(overlap + 1)
    .filter(
      (m) =>
        !seen.has(m.id) && contacts.has(m.identity_id) && (!m.expires_at || m.expires_at > now),
    );
  return { ...fresh, messages: [...fresh.messages, ...older], nextCursor: previous.nextCursor };
}
export function normalizeMessage(m: Message): Message {
  return {
    ...m,
    direction:
      m.direction === "out" ? "outbound" : m.direction === "in" ? "inbound" : m.direction,
  };
}
export function deliveryLabel(state: string) {
  return (
    (
      {
        queued: "В очереди",
        submitting: "Отправляем",
        failed: "Ошибка доставки",
        deferred: "Доставка отложена",
        accepted_by_provider: "Принято почтовым провайдером",
        quarantine: "В карантине",
        request: "Запрос от отправителя",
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
