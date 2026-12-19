import type { Message, Space } from "../data";
import { verificationCode } from "../mail-code";
import { humanDay, localDay, money, upcoming } from "./schedule";

const status: Record<string, string> = {
  ringing: "Входящий звонок",
  missed: "Пропущенный звонок",
  completed: "Звонок завершён",
  dialing: "Исходящий звонок",
  connected: "Разговор",
  canceled: "Отменённый звонок",
  unanswered: "Без ответа",
};

export function stream(space: Space, includeEvents: boolean, demo = false): Message[] {
  if (!includeEvents || demo) return space.messages;
  const list = [...space.messages];
  for (const x of space.activity || []) {
    const sms = x.kind === "sms";
    list.push({
      id: x.id,
      channel: x.kind,
      lab: x.lab,
      identity_id: x.identity_id,
      sender: x.number,
      conversation_id: x.id,
      created_at: x.created_at,
      state: x.state,
      direction: x.direction === "in" ? "inbound" : "outbound",
      read: true,
      subject: sms
        ? x.direction === "in"
          ? "Входящее SMS"
          : "Исходящее SMS"
        : status[x.state] || "Звонок",
      body_text: x.text || x.number,
    });
  }
  for (const c of space.identities) {
    list.push({
      id: "created-" + c.id,
      channel: "event",
      identity_id: c.id,
      conversation_id: c.id,
      sender: "Твин",
      created_at: c.created_at,
      subject: "Создана маска",
      body_text: c.email_alias.address,
      read: true,
      direction: "inbound",
      state: "created",
    });
  }
  for (const { r, due } of upcoming(space.reminders || [])) {
    const date = new Date((due - r.notice_days) * 86400000);
    list.push({
      id: "due-" + r.id + "-" + due,
      channel: "reminder",
      identity_id: r.identity_id || "",
      conversation_id: r.id,
      sender: r.name,
      created_at:
        new Date(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()).getTime() /
        1000,
      subject:
        (due === localDay() ? "Сегодня" : "Ближайший платёж") + " · " + money(r.amount_minor),
      body_text: r.name + " · " + humanDay(due),
      read: true,
      direction: "inbound",
      state: "planned",
    });
  }
  return list.sort((a, b) => b.created_at - a.created_at);
}
export function fits(m: Message, tab: string, selected?: string) {
  if (tab === "request" || tab === "quarantine") return m.state === tab;
  if (["request", "quarantine"].includes(m.state)) return false;
  if (tab === "outbound") return m.direction === "outbound";
  if (tab === "sms" || tab === "call") return m.channel === tab;
  if (tab === "events") return m.channel === "event" || m.channel === "reminder";
  if (m.direction === "outbound") return false;
  if (tab === "unread") return !m.read || selected === m.id;
  if (tab === "codes")
    return (!m.channel || m.channel === "sms") && !!verificationCode(m.subject, m.body_text);
  return true;
}
