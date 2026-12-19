import { useEffect, useState, useRef, type FormEvent } from "react";
import { Mail, ShieldOff, Send, ShieldCheck, KeyRound, Phone, Share2 } from "lucide-react";
import { IdentityCredentials } from "./vault";
import { FileLinks, SenderDecision, Senders } from "./iris/senders";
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
import { Toggle, Status } from "./ui";
import { categories, Icon, ServiceLogo, Tool, draftSite } from "./iris/parts";
import type { Organizer } from "./iris/cards";
import type { CardPanel } from "./iris/navigation";
import { CodeButton } from "./iris/code";
export type Actions = {
  space: Space;
  demo: boolean;
  setDemo: (f: (s: Space) => Space) => void;
  replaceMessage: (message:Message) => void;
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
  initial = "",
  created,
}: Actions & { initial?: string; created: (id: string, generate: boolean, addFields: boolean) => void }) {
  const draft = draftSite(initial);
  const [addFields, setAddFields] = useState(false);
  const [generate, setGenerate] = useState(!!initial && !demo);
  const [label, setLabel] = useState(draft.label),
    [site, setSite] = useState(draft.site),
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
          const u = new URL(/^https?:\/\//i.test(host) ? host : "https://" + host);
          if (!u.hostname.includes(".") || u.username || u.password || u.port) throw Error();
          host = u.hostname.toLowerCase();
        } catch {
          throw Error("Введите домен сайта, например ozon.ru.");
        }
      }
      if (space.quota.used >= space.quota.limit)
        throw Error("Лимит контактов исчерпан. Доступные условия указаны в тарифе.");
      let id: string;
      if (demo) {
        id = crypto.randomUUID();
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
        const result = await api<Identity>(
          "/identities",
          "POST",
          {
            label: label.trim(),
            site_host: host || null,

          },
          { "Idempotency-Key": key.current },
        );
        id = result.id;
        await reload();
      }
      notify(demo ? "Тестовая маска создана" : "Маска создана");
      created(id, generate, addFields);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="form" onSubmit={submit}>
      <p className="dlg-desc">Для какого сайта создать адрес{demo ? "" : " и пароль"}?</p>
      {space.forwarding.inbound_paused ? (
        <p className="notice">
          Адрес можно создать сейчас. Пока приём почты отключён, не используйте его для
          регистрации на сайтах с подтверждением по почте.
        </p>
      ) : null}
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
      <div className="examples">
        {["Яндекс", "Ozon", "Avito"].map((name) => (
          <button
            type="button"
            className="example-site"
            key={name}
            onClick={() => {
              const preset = draftSite(name);
              setLabel(name);
              setSite(preset.site);
            }}
          >
            {name}
          </button>
        ))}
      </div>
      {demo && <label>
        Заметка <small>необязательно</small>
        <textarea
          maxLength={500}
          placeholder="Для чего нужен этот контакт?"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>}
      {!demo && (
        <label className="check">
          <input
            type="checkbox"
            checked={generate}
            onChange={(e) => setGenerate(e.target.checked)}
          />
          Предложить пароль в зашифрованном хранилище
        </label>
      )}
      {!demo && !generate && (
        <label className="check">
          <input type="checkbox" checked={addFields} onChange={(e) => setAddFields(e.target.checked)} />
          Добавить защищённую заметку после создания
        </label>
      )}
      {demo && <p className="notice">В деморежиме адрес существует только в этой вкладке.</p>}
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
      <button className="btn primary" disabled={busy}>
        {busy ? "Создаём…" : "Создать маску"}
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
  organizer,
  openLetter,
  generate = false,
  addFields = false,
  ...a
}: Actions & {
  id: string;
  copy: (s: string) => void;
  openMail: () => void;
  openSettings: () => void;
  openLogin: () => void;
  initialPanel?: CardPanel;
  organizer: Organizer;
  openLetter: (message: Message) => void;
  generate?: boolean;
  addFields?: boolean;
}) {
  const c = a.space.identities.find((x) => x.id === id)!;
  const [panel, setPanel] = useState<"mail" | "vault" | "phone" | "share">(initialPanel);
  const [archive, setArchive] = useState(false);
  const [confirmSite, setConfirmSite] = useState(false);
  const contactTip = useRef<HTMLDetailsElement>(null);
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
  async function update(data: Partial<Identity["email_alias"]>, after?: () => void) {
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
      after?.();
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
        if (confirmSite) {
          await api("/auth/step-up", "POST", {password,code:factor.trim()||null});
          setConfirmSite(false);
        }
        await api("/identities/" + id, "PATCH", {
          version: c.version,
          label:data.label,site_host:data.site_host,
        });
        await a.reload();
      }
      setEdit(false);
      setError("");
    } catch (e) {
      if(e instanceof ApiError && e.code==="STEP_UP_REQUIRED") setConfirmSite(true);
      setError((e as Error).message);
    } finally {
      setPassword("");
      setFactor("");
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
  const removeForm = (
    <form className="form" onSubmit={remove}>
      <p className="notice">
        После удаления письма, в том числе ссылки восстановления от сайтов, перестанут
        приходить. Данные для входа и телефонная история контакта будут удалены, ссылки на
        карточку перестанут действовать. Чтобы просто приостановить приём, закройте эту форму и
        отключите адрес.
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
          onClick={() => {
            setRemoving(false);
            setTyped("");
            setPassword("");
            setFactor("");
          }}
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
  const editForm = (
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
        <input maxLength={253} value={site} onChange={(e) => setSite(e.target.value)} />
      </label>
      {!a.demo && (site.trim() !== (c.site_host || "")) && <p className="notice">После сохранения автозаполнение будет доступно для нового сайта. Сверьте его адрес.</p>}
      {confirmSite && <>
        <label>Пароль аккаунта<input required type="password" autoComplete="current-password" value={password}
          onChange={e=>setPassword(e.target.value)}/></label>
        {a.space.mfa && <label>Код подтверждения Твина<input required inputMode="numeric" autoComplete="one-time-code"
          value={factor} onChange={e=>setFactor(e.target.value)}/></label>}
      </>}
      {a.demo && <label>
        Заметка
        <textarea maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>}
      {error && <p className="error">{error}</p>}
      <button className="btn primary" disabled={busy}>
        Сохранить
      </button>
      <button
        type="button"
        className="btn secondary"
        onClick={() => {
          setLabel(c.label);
          setSite(c.site_host || "");
          setNote(c.note || "");
          setConfirmSite(false);
          setPassword("");
          setFactor("");
          setEdit(false);
          setError("");
        }}
      >
        Отмена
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

  const { get, change } = organizer;
  const meta = get(c);
  const active = meta.folder === "active";
  const move = async (folder: "active" | "ignored" | "trash") => {
    if (!await change(c, { folder })) return;
    a.close();
    a.notify(
      folder === "ignored"
        ? "Маска скрыта"
        : folder === "trash"
          ? "Маска в корзине. Приём писем отключён."
          : "Маска возвращена в общий список",
    );
  };
  const latest = a.space.messages.find(
    (m) =>
      m.identity_id === id &&
      m.direction === "inbound" &&
      !["request", "quarantine"].includes(m.state) &&
      verificationCode(m.subject || "", m.body_text || ""),
  );
  const code = latest ? verificationCode(latest.subject || "", latest.body_text || "") : null;
  const siteName = c.login_origin || c.site_host;
  return (
    <>
      <div className="sheet-bar">
        <Tool
          name="X"
          label="Закрыть карточку"
          disabled={organizer.saving(c)}
          onClick={a.close}
          className="round app-small"
          size={19}
        />
        <div className="row">
          {!removing && !edit && !archive && (
            <>
              {active ? (
                <>
                  <button onClick={openMail} className="sheet-inbox">
                    <Icon name="Inbox" size={17} />
                    Входящие
                  </button>
                  <Tool
                    name="UserRoundX"
                    label="Скрыть маску"
                    disabled={organizer.saving(c)}
                    onClick={() => move("ignored")}
                    className="round app-small"
                    size={17}
                  />
                  <Tool
                    name={meta.star ? "BookmarkCheck" : "Bookmark"}
                    label={meta.star ? "Убрать из избранного" : "В избранное"}
                    disabled={organizer.saving(c)}
                    onClick={() => change(c, { star: !meta.star })}
                    className={"round app-small " + (meta.star ? "save-on" : "")}
                    size={17}
                  />
                </>
              ) : (
                <button className="app-btn" disabled={organizer.saving(c)} onClick={() => move("active")}>
                  <Icon name="Undo2" size={17} />
                  {meta.folder === "trash" ? "Восстановить" : "Вернуть в список"}
                </button>
              )}
              {meta.folder !== "trash" ? (
                <Tool
                  name="Trash2"
                  label="В корзину"
                  disabled={organizer.saving(c)}
                  onClick={() => setArchive(true)}
                  className="round app-small"
                  size={17}
                />
              ) : (
                <Tool
                  name="Trash2"
                  label="Удалить навсегда"
                  onClick={() => setRemoving(true)}
                  className="round app-small"
                  size={17}
                />
              )}
            </>
          )}
        </div>
      </div>
      {removing || edit || archive ? (
        <div className="sheet-box">
          <h2 className="sheet-heading">
            {removing
              ? "Удалить почтовый адрес"
              : archive
                ? "Перенести маску в корзину?"
                : "Изменить контакт"}
          </h2>
          {removing ? (
            removeForm
          ) : archive ? (
            <div className="form">
              <p>
                Твин отключит приём писем на {c.email_alias.address} для всех устройств. Маска и
                данные для входа сохранятся. Её можно будет вернуть в список и включить приём
                заново.
              </p>
              <p className="notice">
                {a.demo ? "Изменение останется в деморежиме." : "Корзина синхронизируется на всех устройствах."}
              </p>
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
              <div className="detail-actions">
                <button
                  className="btn secondary"
                  disabled={busy}
                  onClick={() => setArchive(false)}
                >
                  Отмена
                </button>
                <button
                  className="btn primary"
                  disabled={busy || organizer.saving(c)}
                  onClick={() =>
                    a.demo && c.email_alias.state === "active"
                      ? update({ state: "disabled" }, () => move("trash"))
                      : move("trash")
                  }
                >
                  В корзину
                </button>
              </div>
            </div>
          ) : (
            editForm
          )}
        </div>
      ) : (
        <>
          <div className="sheet-box">
            <div className="identity-title">
              <ServiceLogo contact={c} />
              <div className="grow">
                <h2>{c.label}</h2>
                <p>
                  {!active ? (
                    meta.folder === "trash" ? (
                      "В корзине"
                    ) : (
                      "Скрыта в этом браузере"
                    )
                  ) : a.demo ? (
                    "Демо · в этой вкладке"
                  ) : (
                    <Status state={c.email_alias.state} />
                  )}
                </p>
              </div>
              <Tool
                name="Pencil"
                size={15}
                className="round app-small"
                label="Изменить контакт"
                onClick={() => setEdit(true)}
              />
            </div>
            <div className="field-line">
              <span>Категория</span>
              <div className="field-contents">
                <label className="sheet-select">
                  <Icon name="Tag" size={15} />
                  <select
                    aria-label="Категория маски"
                    value={meta.category}
                    onChange={(e) => change(c, { category: e.target.value })}
                  >
                    {categories.map((k) => (
                      <option key={k}>{k}</option>
                    ))}
                  </select>
                  <Icon name="ChevronDown" size={14} />
                </label>
              </div>
            </div>
            <div className="field-line">
              <span>Сайт</span>
              <div className="field-contents">
                <div className="value-wrap">
                  <div className="data-string">
                    <Icon name="Link" size={16} />
                    <span className="ell" title={siteName || undefined}>
                      {siteName || "Не указан"}
                    </span>
                  </div>
                  {siteName ? (
                    <Tool
                      name="Copy"
                      label="Копировать адрес сайта"
                      className="round row-action"
                      size={16}
                      onClick={() => copy(siteName)}
                    />
                  ) : (
                    <Tool
                      name="Plus"
                      label="Указать сайт"
                      className="round row-action"
                      size={16}
                      onClick={() => setEdit(true)}
                    />
                  )}
                </div>
              </div>
            </div>
            <div
              className="contact-sections in-tabs"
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
          </div>
          {panel !== "mail" ? (
            <div className="sheet-box">
              {a.demo ? (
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
                <IdentityCredentials
                  cardVersion={c.version}
                  alias={c.email_alias.address}
                  key={id}
                  id={id}
                  demo={a.demo}
                  suggest={generate ? c.email_alias.address : addFields ? "" : undefined}
                />
              ) : panel === "phone" && a.space.phoneLab ? (
                <PhoneLab key={id} identityId={id} demo={a.demo} />
              ) : panel === "share" ? (
                <ContactSharing key={id} identity={c} demo={a.demo} />
              ) : null}
            </div>
          ) : (
            <>
              <div className="sheet-box">
                <div className="sheet-sub">
                  Данные маски{" "}
                  <Tool
                    name="CircleHelp"
                    label="Как работает маска"
                    onClick={() => {
                      if (contactTip.current) {
                        contactTip.current.open = true;
                        contactTip.current.scrollIntoView({ block: "nearest" });
                      }
                    }}
                    size={16}
                  />
                </div>
                <div className="field-line address-box">
                  <span>Почта</span>
                  <div className="field-contents">
                    <div className="value-wrap">
                      <div className="data-string">
                        <Icon name="Mail" size={16} />
                        <code title={c.email_alias.address}>{c.email_alias.address}</code>
                      </div>
                      <Tool
                        name="Copy"
                        label="Скопировать адрес"
                        className="round row-action"
                        size={16}
                        onClick={() => copy(c.email_alias.address)}
                      />
                    </div>
                  </div>
                </div>
                {(
                  [
                    ["Логин", "UserRound"],
                    ["Пароль", "KeyRound"],
                    ["Разовый код", "Timer"],
                  ] as const
                ).map(([field, symbol]) => (
                  <div key={field} className="field-line">
                    <span>{field}</span>
                    <div className="field-contents">
                      <button className="value-wrap" onClick={() => setPanel("vault")}>
                        <span className="data-string">
                          <Icon name={symbol} size={16} />
                          {field === "Пароль"
                            ? "••••••••••••"
                            : field === "Логин"
                              ? "Данные для входа"
                              : "Код TOTP"}
                        </span>
                        <Icon
                          name={field === "Пароль" ? "LockKeyhole" : "ChevronRight"}
                          size={16}
                        />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
              <div className="sheet-box code-box">
                <div className="sheet-sub between">
                  Код из письма{" "}
                  <button
                    className="chip-btn"
                    disabled={busy}
                    onClick={async () => {
                      if (a.demo) {
                        openMail();
                        return;
                      }
                      setBusy(true);
                      try {
                        await a.reload();
                        a.notify("Почта обновлена");
                      } catch (e) {
                        a.notify((e as Error).message);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Icon name={a.demo ? "Inbox" : "RefreshCw"} size={15} />
                    {a.demo ? "К письмам" : "Обновить"}
                  </button>
                </div>
                {latest && code ? (
                  <div className="between wrap">
                    <CodeButton code={code} />
                    <button className="textlink small" onClick={() => openLetter(latest)}>
                      Открыть письмо
                    </button>
                    <small className="subtle">
                      {latest.sender} · {dateLabel(latest.created_at)}
                    </small>
                  </div>
                ) : (
                  <p className="subtle">
                    {a.space.forwarding.inbound_paused
                      ? "Приём почты приостановлен."
                      : "В последних письмах нет кода подтверждения."}
                  </p>
                )}
              </div>
              <div className="sheet-box expandable">
                <details ref={contactTip}>
                  <summary>
                    Контакты <Icon name="ChevronDown" size={17} />
                  </summary>
                  <p className="subtle">
                    У каждой маски свой почтовый адрес. Вы можете отключить его отдельно,
                    сохранив данные для входа.
                  </p>
                  <div className="between">
                    <span>Сервис</span>
                    <strong>{siteName || c.label}</strong>
                  </div>
                </details>
                <details>
                  <summary>
                    Настройки связи{" "}
                    <small>{c.email_alias.state === "active" ? "Активен" : "Отключён"}</small>
                    <Icon name="ChevronDown" size={17} />
                  </summary>
                  <div className="detail">
                    <Toggle
                      label={
                        a.space.forwarding.inbound_paused ? "Адрес активен" : "Принимать письма"
                      }
                      description={
                        a.space.forwarding.inbound_paused
                          ? "Письма с сайтов пока не приходят даже на активные адреса."
                          : "Отключение остановит приём и ответы с этого адреса."
                      }
                      on={c.email_alias.state === "active"}
                      disabled={busy || !["active", "disabled"].includes(c.email_alias.state)}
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
                      disabled={
                        busy ||
                        a.space.forwarding.outbound_paused ||
                        !a.space.forwarding.address
                      }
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
                    {!a.demo && <>
                      <Toggle label="Запросы от новых отправителей" description="Проверяйте первый контакт до пересылки и уведомлений."
                        on={!!c.email_alias.screen_senders} disabled={busy}
                        onChange={()=>update({screen_senders: !c.email_alias.screen_senders})}/>
                      <Senders id={id}/>
                    </>}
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
                                  setBlocks((items) => items.filter((x) => x.id !== b.id));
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
                  </div>
                </details>
              </div>
              {!a.demo ? (<button className="sheet-box between" onClick={()=>setPanel("vault")}>
                <span>Заметки и личные поля</span><Icon name="LockKeyhole" size={16}/>
              </button>) : <div className="sheet-box notes">
                <div className="field-line wide">
                  <span>Заметка</span>
                  <div className="field-contents">
                    <textarea
                      rows={3}
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      maxLength={500}
                      placeholder="Добавить заметку"
                      aria-label="Заметка"
                      autoComplete="off"
                    />
                    {note !== (c.note || "") && (
                      <form onSubmit={save}>
                        <button className="app-btn dark" disabled={busy}>
                          Сохранить заметку
                        </button>
                        {error && (
                          <p className="error" role="alert">
                            {error}
                          </p>
                        )}
                      </form>
                    )}
                  </div>
                </div>
              </div>}
            </>
          )}
        </>
      )}
    </>
  );
}
export function Letter({
  message: m,
  openCard,
  startReply = false,
  ...a
}: Actions & {
  message: Message;
  openCard?: (contact: Identity) => void;
  startReply?: boolean;
}) {
  const code =
    m.direction === "inbound" && !["request", "quarantine"].includes(m.state)
      ? verificationCode(m.subject || "", m.body_text || "")
      : null;

  const [text, setText] = useState(""),
    [reply, setReply] = useState(startReply),
    [preview, setPreview] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [blocked, setBlocked] = useState(
      Boolean(a.space.blocks?.[m.identity_id]?.some((b) => b.sender === m.sender)),
    ),
    [privatePrompt, showPrivate] = useState(false),
    [allowPrivate, setAllowPrivate] = useState(false),
    [uncertain, setUncertain] = useState(false);
  const key = useRef(crypto.randomUUID());
  const c = a.space.identities.find((x) => x.id === m.identity_id);
  const outgoing = a.space.messages
    .filter(
      (x) =>
        x.conversation_id === m.conversation_id && x.direction === "outbound" && x.id !== m.id,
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
      a.notify(a.demo ? "Демоответ сохранён в переписке" : "Ответ принят в очередь");
    } catch (e) {
      setError((e as Error).message);
      setUncertain(e instanceof ApiError && (e.status === 0 || e.status >= 500));
      if (e instanceof ApiError && e.code === "private_contact") showPrivate(true);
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
    <div className="read-body letter">
      <h2>{m.subject || "Без темы"}</h2>
      <button
        className="mail-who"
        disabled={!c || !openCard}
        onClick={() => c && openCard?.(c)}
      >
        <ServiceLogo contact={c} />
        <div className="grow">
          <b>{m.sender}</b>
          <small>
            {m.direction === "outbound" ? "От" : "Кому"} ·{" "}
            {c?.email_alias.address || c?.label || "Маска недоступна"}
          </small>
        </div>
        <time>{dateLabel(m.created_at)}</time>
      </button>
      {m.state==="request" && <SenderDecision a={a} message={m}/>}
      <FileLinks message={m}/>
      <div className="letter-body">{m.body_text || "Текст недоступен."}</div>
      {code && (
        <>
          <CodeButton code={code} />
          <p className="subtle">Нажмите на код, чтобы скопировать его.</p>
        </>
      )}
      {m.direction === "inbound" && m.forward_state && (
        <p className="notice">Пересылка · {deliveryLabel(m.forward_state)}</p>
      )}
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
      {m.direction !== "outbound" && m.state !== "request" && m.safe_reply === false && (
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
              disabled={busy || !text.trim() || (preview && privatePrompt && !allowPrivate)}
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
        m.direction !== "outbound" && m.state !== "request" && (
          <div className="detail-actions">
            <button className="btn secondary" disabled={busy || blocked} onClick={block}>
              <ShieldOff size={15} />
              {blocked ? "Заблокирован" : "Заблокировать"}
            </button>
            <button
              className="btn primary"
              disabled={
                blocked ||
                c?.email_alias.state !== "active" ||
                m.state.includes("quarant") ||
                a.space.forwarding.outbound_paused ||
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
