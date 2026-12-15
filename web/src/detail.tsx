import { useEffect, useState, useRef, type FormEvent } from "react";
import {
  AtSign,
  Copy,
  Mail,
  ShieldOff,
  Send,
  ShieldCheck,
  KeyRound,
  Phone,
  Share2,
} from "lucide-react";
import { IdentityCredentials } from "./vault";
import { PhoneLab } from "./phone-lab";
import { ContactSharing } from "./sharing";
import { verificationCode } from "./mail-code";
import {
  api,
  ApiError,
  deliveryLabel,
  dateLabel,
  type Identity,
  type Space,
  type Message,
} from "./data";
import { Toggle, Spot, Status, ServiceMark } from "./ui";
export type Actions = {
  space: Space;
  demo: boolean;
  setDemo: (f: (s: Space) => Space) => void;
  reload: () => Promise<void>;
  notify: (s: string) => void;
  close: () => void;
};
export function CreateContact({
  space,
  demo,
  setDemo,
  reload,
  notify,
  close,
}: Actions) {
  const [label, setLabel] = useState(""),
    [site, setSite] = useState(""),
    [note, setNote] = useState(""),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  const key = useRef(crypto.randomUUID());
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setErr("");
    setBusy(true);
    try {
      if (!label.trim()) throw Error("Введите название контакта.");
      let host = site.trim();
      if (host) {
        try {
          const u = new URL(
            /^https?:\/\//i.test(host) ? host : "https://" + host,
          );
          if (!u.hostname.includes(".") || u.username || u.password || u.port)
            throw Error();
          host = u.hostname.toLowerCase();
        } catch {
          throw Error("Введите домен сайта, например ozon.ru.");
        }
      }
      if (space.quota.used >= space.quota.limit)
        throw Error(
          "Лимит контактов исчерпан. Доступные условия указаны в тарифе.",
        );
      if (demo) {
        const id = crypto.randomUUID();
        const c: Identity = {
          id,
          label: label.trim(),
          site_host: host || null,
          note: note.trim(),
          version: 1,
          created_at: Math.floor(Date.now() / 1000),
          email_alias: {
            address: id.replaceAll("-", "").slice(0, 16) + "@twin.test",
            state: "active",
            muted: false,
            forwarding_enabled: false,
          },
        };
        setDemo((s) => ({
          ...s,
          identities: [c, ...s.identities],
          quota: { ...s.quota, used: s.quota.used + 1 },
        }));
      } else {
        await api(
          "/identities",
          "POST",
          {
            label: label.trim(),
            site_host: host || null,
            note: note.trim() || null,
          },
          { "Idempotency-Key": key.current },
        );
        await reload();
      }
      notify(demo ? "Тестовый контакт создан" : "Контакт создан");
      close();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="form" onSubmit={submit}>
      {space.forwarding.inbound_paused ? (
        <p className="notice">Адрес можно создать сейчас. Пока приём почты отключён, не используйте его для регистрации на сайтах с подтверждением по почте.</p>
      ) : (
        <p className="muted">У каждого контакта будет свой почтовый адрес.</p>
      )}
      <label>
        Название
        <input
          autoFocus
          required
          maxLength={80}
          placeholder="Например, покупки"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
      </label>
      <label>
        Сайт <small>необязательно</small>
        <input
          maxLength={253}
          placeholder="magazin.ru"
          value={site}
          onChange={(e) => setSite(e.target.value)}
        />
      </label>
      <label>
        Заметка <small>необязательно</small>
        <textarea
          maxLength={500}
          placeholder="Для чего нужен этот контакт?"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      {demo && (
        <p className="notice">
          В деморежиме адрес существует только в этой вкладке.
        </p>
      )}
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
      <button className="btn primary" disabled={busy}>
        {busy ? "Создаём…" : "Создать контакт"}
      </button>
    </form>
  );
}
export function ContactDetails({
  id,
  copy,
  openMail,
  openSettings,
  openLogin,
  initialPanel = "mail",
  ...a
}: Actions & {
  id: string;
  copy: (s: string) => void;
  openMail: () => void;
  openSettings: () => void;
  openLogin: () => void;
  initialPanel?: "mail" | "vault";
}) {
  const c = a.space.identities.find((x) => x.id === id)!;
  const [panel, setPanel] = useState<"mail" | "vault" | "phone" | "share">(
    initialPanel,
  );
  const [removing, setRemoving] = useState(false),
    [typed, setTyped] = useState(""),
    [password, setPassword] = useState(""),
    [factor, setFactor] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [edit, setEdit] = useState(false),
    [label, setLabel] = useState(c.label),
    [note, setNote] = useState(c.note || ""),
    [site, setSite] = useState(c.site_host || ""),
    [blocks, setBlocks] = useState<{ id: string; sender: string }[]>(
      a.demo ? a.space.blocks?.[id] || [] : [],
    );
  useEffect(() => {
    if (!a.demo)
      api<{ items: typeof blocks }>("/identities/" + id + "/blocks")
        .then((x) => setBlocks(x.items))
        .catch((e) => setError(e.message));
  }, [id, a.demo]);
  async function update(data: Partial<Identity["email_alias"]>) {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (a.demo) {
        a.setDemo((s) => ({
          ...s,
          identities: s.identities.map((x) =>
            x.id === id
              ? {
                  ...x,
                  version: x.version + 1,
                  email_alias: { ...x.email_alias, ...data },
                }
              : x,
          ),
        }));
      } else {
        await api("/identities/" + id + "/email-settings", "PATCH", {
          version: c.version,
          ...data,
        });
        await a.reload();
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const data = {
        label: label.trim(),
        note: note.trim(),
        site_host: site.trim() || null,
      };
      if (!data.label) throw Error("Введите название.");
      if (a.demo)
        a.setDemo((s) => ({
          ...s,
          identities: s.identities.map((x) =>
            x.id === id ? { ...x, ...data, version: x.version + 1 } : x,
          ),
        }));
      else {
        await api("/identities/" + id, "PATCH", {
          version: c.version,
          ...data,
        });
        await a.reload();
      }
      setEdit(false);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove(e: FormEvent) {
    e.preventDefault();
    if (busy || typed !== c.email_alias.address) return;
    setBusy(true);
    setError("");
    try {
      if (a.demo) {
        a.setDemo((s) => ({
          ...s,
          identities: s.identities.filter((x) => x.id !== id),
          messages: s.messages.filter((x) => x.identity_id !== id),
          quota: { ...s.quota, used: Math.max(0, s.quota.used - 1) },
        }));
      } else {
        await api("/auth/step-up", "POST", {
          password,
          code: factor.trim() || null,
        });
        await api("/identities/" + id + "/email-alias", "DELETE", {
          version: c.version,
          address: typed,
        });
        await a.reload();
      }
      a.close();
      a.notify("Почтовый адрес удалён");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (removing)
    return (
      <form className="form" onSubmit={remove}>
        <p className="notice">
          После удаления письма, в том числе ссылки восстановления от сайтов,
          перестанут приходить. Данные для входа и телефонная история контакта
          будут удалены, ссылки на карточку перестанут действовать. Чтобы просто
          приостановить приём, закройте эту форму и отключите адрес.
        </p>
        <code>{c.email_alias.address}</code>
        <label>
          Введите адрес целиком
          <input
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            required
            autoComplete="off"
          />
        </label>
        {!a.demo && (
          <>
            <label>
              Пароль аккаунта
              <input
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <label>
              Код MFA, если включён
              <input
                autoComplete="one-time-code"
                value={factor}
                onChange={(e) => setFactor(e.target.value)}
              />
            </label>
          </>
        )}
        {error && <p className="error">{error}</p>}
        <div className="detail-actions">
          <button
            type="button"
            className="btn secondary"
            onClick={() => setRemoving(false)}
          >
            Назад
          </button>
          <button
            className="btn secondary danger-text"
            disabled={busy || typed !== c.email_alias.address}
          >
            Удалить адрес
          </button>
        </div>
      </form>
    );
  if (edit)
    return (
      <form className="form" onSubmit={save}>
        <label>
          Название
          <input
            required
            maxLength={80}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </label>
        <label>
          Сайт
          <input
            maxLength={253}
            value={site}
            onChange={(e) => setSite(e.target.value)}
          />
        </label>
        <label>
          Заметка
          <textarea
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="btn primary" disabled={busy}>
          Сохранить
        </button>
        <button
          className="subtle-link danger-text"
          type="button"
          onClick={() => {
            setError("");
            setRemoving(true);
          }}
        >
          Удалить почтовый адрес
        </button>
      </form>
    );
  return (
    <div className="detail">
      <div className="detail-id">
        <Spot contact={c} />
        <div>
          <h3>{c.label}</h3>
          <span>{c.login_origin || c.site_host || "Почтовый контакт"}</span>
        </div>
        <Status state={c.email_alias.state} />
      </div>
      <div
        className="contact-sections"
        role="group"
        aria-label="Разделы контакта"
      >
        <button
          type="button"
          aria-pressed={panel === "mail"}
          onClick={() => setPanel("mail")}
        >
          <Mail size={15} />
          Почта
        </button>
        <button
          type="button"
          aria-pressed={panel === "vault"}
          onClick={() => setPanel("vault")}
        >
          <KeyRound size={15} />
          Вход
        </button>
        {a.space.phoneLab && (
          <button
            type="button"
            aria-pressed={panel === "phone"}
            onClick={() => setPanel("phone")}
          >
            <Phone size={15} />
            Телефон
          </button>
        )}
        <button
          type="button"
          aria-pressed={panel === "share"}
          onClick={() => setPanel("share")}
        >
          <Share2 size={15} />
          Поделиться
        </button>
      </div>
      {panel !== "mail" && a.demo ? (
        <div className="contact-signin">
          <h3>
            {
              {
                vault: "Данные для входа",
                phone: "Учебный телефон",
                share: "Ссылка на контакт",
              }[panel]
            }
          </h3>
          <p>
            {
              {
                vault:
                  "Войдите в кабинет и выберите свой контакт, чтобы сохранить логин, пароль и ключ для одноразовых кодов.",
                phone:
                  "В своём контакте вы сможете получить учебный номер, обменяться SMS и принять пробный звонок.",
                share:
                  "Войдите в кабинет, чтобы передать выбранные поля своего контакта по временной ссылке.",
              }[panel]
            }
          </p>
          {location.protocol === "file:" ? (
            <a className="btn primary" href="http://localhost:8080/#/contacts">
              Открыть локальный кабинет
            </a>
          ) : (
            <button className="btn primary" onClick={openLogin}>
              Войти в аккаунт
            </button>
          )}
        </div>
      ) : panel === "vault" ? (
        <IdentityCredentials key={id} id={id} demo={a.demo} />
      ) : panel === "phone" && a.space.phoneLab ? (
        <PhoneLab key={id} identityId={id} demo={a.demo} />
      ) : panel === "share" ? (
        <ContactSharing key={id} identity={c} demo={a.demo} />
      ) : (
        <>
          <div className="address-box">
            <AtSign size={17} />
            <code>{c.email_alias.address}</code>
            <button
              className="icon-btn"
              onClick={() => copy(c.email_alias.address)}
              aria-label="Скопировать адрес"
            >
              <Copy size={17} />
            </button>
          </div>
          {c.note && <p>{c.note}</p>}
          <Toggle
            label={a.space.forwarding.inbound_paused ? "Адрес активен" : "Принимать письма"}
            description={a.space.forwarding.inbound_paused
              ? "Письма с сайтов пока не приходят даже на активные адреса."
              : "Отключение остановит приём и ответы с этого адреса."}
            on={c.email_alias.state === "active"}
            disabled={
              busy || !["active", "disabled"].includes(c.email_alias.state)
            }
            onChange={() =>
              update({
                state: c.email_alias.state === "active" ? "disabled" : "active",
              })
            }
          />
          <Toggle
            label="Пересылать письма"
            description={
              a.space.forwarding.outbound_paused
                ? "Пересылка временно отключена."
                : a.space.forwarding.address
                ? "В подтверждённый ящик " + a.space.forwarding.address
                : "Для пересылки подтвердите личный ящик."
            }
            on={c.email_alias.forwarding_enabled}
            disabled={busy || a.space.forwarding.outbound_paused || !a.space.forwarding.address}
            onChange={() =>
              update({ forwarding_enabled: !c.email_alias.forwarding_enabled })
            }
          />
          {!a.space.forwarding.outbound_paused && !a.space.forwarding.address && (
            <button className="subtle-link" onClick={openSettings}>
              Настроить ящик для пересылки
            </button>
          )}
          <Toggle
            label="Без уведомлений"
            description="Письма по-прежнему появятся во входящих."
            on={c.email_alias.muted}
            disabled={busy}
            onChange={() => update({ muted: !c.email_alias.muted })}
          />
          {blocks.length > 0 && (
            <div>
              <h3>Заблокированные отправители</h3>
              {blocks.map((b) => (
                <div className="list-line" key={b.id}>
                  <span>{b.sender}</span>
                  <button
                    className="subtle-link"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        if (a.demo) {
                          a.setDemo((s) => ({
                            ...s,
                            blocks: {
                              ...s.blocks,
                              [id]: (s.blocks?.[id] || []).filter(
                                (x) => x.id !== b.id,
                              ),
                            },
                          }));
                        } else
                          await api(
                            "/identities/" + id + "/blocks/" + b.id,
                            "DELETE",
                          );
                        setBlocks((items) =>
                          items.filter((x) => x.id !== b.id),
                        );
                      } catch (e) {
                        setError((e as Error).message);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Разблокировать
                  </button>
                </div>
              ))}
            </div>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <div className="detail-actions">
            <button className="btn secondary" onClick={() => setEdit(true)}>
              Изменить контакт
            </button>
            <button className="btn primary" onClick={openMail}>
              <Mail size={16} />К письмам
            </button>
          </div>
        </>
      )}
    </div>
  );
}
export function Letter({ message: m, ...a }: Actions & { message: Message }) {
  const code =
    m.direction === "inbound" && !m.state.includes("quarant")
      ? verificationCode(m.subject || "", m.body_text || "")
      : null;
  const [copyHint, setCopyHint] = useState("");
  const [text, setText] = useState(""),
    [reply, setReply] = useState(false),
    [preview, setPreview] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [blocked, setBlocked] = useState(
      Boolean(
        a.space.blocks?.[m.identity_id]?.some((b) => b.sender === m.sender),
      ),
    ),
    [privatePrompt, showPrivate] = useState(false),
    [allowPrivate, setAllowPrivate] = useState(false),
    [uncertain, setUncertain] = useState(false);
  const key = useRef(crypto.randomUUID());
  const c = a.space.identities.find((x) => x.id === m.identity_id);
  const outgoing = a.space.messages
    .filter(
      (x) =>
        x.conversation_id === m.conversation_id &&
        x.direction === "outbound" &&
        x.id !== m.id,
    )
    .sort((x, y) => x.created_at - y.created_at);
  async function submit() {
    if (busy || !text.trim()) return;
    setBusy(true);
    setError("");
    try {
      if (a.demo) {
        const response: Message = {
          ...m,
          id: crypto.randomUUID(),
          read: true,
          direction: "outbound",
          state: "demo",
          sender: c?.email_alias.address || "",
          body_text: text.trim(),
          subject: "Re: " + m.subject,
          created_at: Math.floor(Date.now() / 1000),
        };
        a.setDemo((s) => ({ ...s, messages: [response, ...s.messages] }));
      } else {
        await api(
          "/conversations/" + m.conversation_id + "/replies",
          "POST",
          {
            reply_to_message_id: m.id,
            body_text: text.trim(),
            personal_contact_disclosure_confirmed: allowPrivate,
          },
          { "Idempotency-Key": key.current },
        );
        await a.reload();
      }
      setReply(false);
      setPreview(false);
      setText("");
      key.current = crypto.randomUUID();
      setUncertain(false);
      a.notify(
        a.demo ? "Демоответ сохранён в переписке" : "Ответ принят в очередь",
      );
    } catch (e) {
      setError((e as Error).message);
      setUncertain(
        e instanceof ApiError && (e.status === 0 || e.status >= 500),
      );
      if (e instanceof ApiError && e.code === "private_contact")
        showPrivate(true);
    } finally {
      setBusy(false);
    }
  }
  async function block() {
    if (busy) return;
    setBusy(true);
    try {
      if (a.demo) {
        a.setDemo((s) => ({
          ...s,
          blocks: {
            ...s.blocks,
            [m.identity_id]: [
              ...(s.blocks?.[m.identity_id] || []),
              { id: crypto.randomUUID(), sender: m.sender },
            ],
          },
        }));
      } else
        await api("/identities/" + m.identity_id + "/blocks", "POST", {
          sender: m.sender,
        });
      setBlocked(true);
      a.notify("Отправитель заблокирован");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="letter">
      <div className="sender-line">
        <ServiceMark contact={c} />
        <div>
          <b>{m.sender}</b>
          <small>
            {c?.label} · {dateLabel(m.created_at)}
          </small>
        </div>
      </div>
      <h3>{m.subject || "Без темы"}</h3>
      {code && (
        <div className="mail-code">
          <div>
            <small>Код подтверждения</small>
            <strong>{code}</strong>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Скопировать код"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(code);
                setCopyHint("Код скопирован");
              } catch {
                setCopyHint("Выделите цифры и скопируйте код вручную.");
              }
            }}
          >
            <Copy size={17} />
          </button>
          {copyHint && <small role="status">{copyHint}</small>}
        </div>
      )}
      <div className="letter-body">{m.body_text || "Текст недоступен."}</div>
      {m.direction === "outbound" && (
        <p className="notice">Статус отправки: {deliveryLabel(m.state)}</p>
      )}
      {outgoing.map((x) => (
        <div key={x.id} className="sent">
          <b>Ваш ответ</b>
          <p>{x.body_text}</p>
          <small>{deliveryLabel(x.state)}</small>
        </div>
      ))}
      {m.direction !== "outbound" && m.safe_reply === false && (
        <p className="notice">
          {a.space.forwarding.outbound_paused
            ? "Отправка ответов временно отключена."
            : "Не удалось подтвердить адрес получателя или письмо попало в карантин. Ответ недоступен."}
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {reply ? (
        <div className="form compose">
          <p className="notice">
            <ShieldCheck size={17} />
            От: {c?.email_alias.address}
            <br />
            Кому: {m.sender}
          </p>
          {privatePrompt && (
            <label className="check">
              <input
                type="checkbox"
                checked={allowPrivate}
                onChange={(e) => setAllowPrivate(e.target.checked)}
              />
              Я хочу отправить текст, в котором указан мой личный адрес.
            </label>
          )}
          {preview ? (
            <div className="letter-body">{text}</div>
          ) : (
            <label>
              Ваш ответ
              <textarea
                autoFocus
                required
                maxLength={32000}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Напишите ответ…"
              />
            </label>
          )}
          <div className="detail-actions">
            <button
              className="btn secondary"
              disabled={busy || uncertain}
              onClick={() => (preview ? setPreview(false) : setReply(false))}
            >
              {preview ? "Изменить" : "Отмена"}
            </button>
            <button
              className="btn primary"
              disabled={
                busy ||
                !text.trim() ||
                (preview && privatePrompt && !allowPrivate)
              }
              onClick={() => (preview ? submit() : setPreview(true))}
            >
              <Send size={15} />
              {busy
                ? "Отправляем…"
                : uncertain
                  ? "Проверить отправку"
                  : preview
                    ? "Отправить"
                    : "Предпросмотр"}
            </button>
          </div>
        </div>
      ) : (
        m.direction !== "outbound" && (
          <div className="detail-actions">
            <button
              className="btn secondary"
              disabled={busy || blocked}
              onClick={block}
            >
              <ShieldOff size={15} />
              {blocked ? "Заблокирован" : "Заблокировать"}
            </button>
            <button
              className="btn primary"
              disabled={
                blocked ||
                c?.email_alias.state !== "active" ||
                m.state.includes("quarant") ||
                m.safe_reply === false
              }
              onClick={() => setReply(true)}
            >
              Ответить
            </button>
          </div>
        )
      )}
    </div>
  );
}
