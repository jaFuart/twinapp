import { useEffect, useState } from "react";
import { Check, Download, Puzzle, ShieldCheck } from "lucide-react";
import { api, ApiError, setCsrf } from "./data";
import { AuthView } from "./auth-view";
import { Logo } from "./ui";

type Link = {
  id: string;
  name: string;
  created_at: number;
  last_used_at: number | null;
};
type Account = { email: string; csrf_token: string };
const settingsUrl = "/#/settings";
const archiveUrl = "/downloads/ukrytie-chromium.zip";

export function ExtensionConnect() {
  const [code] = useState(
    () => new URLSearchParams(location.hash.slice(1)).get("code")?.trim() || "",
  );
  const [account, setAccount] = useState<Account | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [authTitle, setAuthTitle] = useState("Вход в Укрытие");
  const validCode = /^[a-zA-Z0-9-]{6,32}$/.test(code);

  async function loadAccount() {
    const me = await api<Account>("/me");
    setCsrf(me.csrf_token);
    setAccount(me);
    setError("");
  }
  useEffect(() => {
    if (!validCode) {
      setLoading(false);
      return;
    }
    loadAccount()
      .catch((e) => {
        if (!(e instanceof ApiError && e.status === 401)) setError(e.message);
      })
      .finally(() => setLoading(false));
  }, [validCode]);

  async function approve() {
    if (!account || !validCode || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      await api("/me/extensions/approve", "POST", { code });
      setDone(true);
      history.replaceState(null, "", "/?extension=connect");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setAccount(null);
        setCsrf("");
      }
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }
  return (
    <main className="extension-connect">
      <header>
        <Logo />
      </header>
      <section className="panel connect-card">
        <span className="icon-tile">{done ? <Check /> : <Puzzle />}</span>
        {done ? (
          <>
            <h1>Подключение подтверждено</h1>
            <p>
              Вернитесь к форме регистрации или откройте расширение. Теперь оно
              может создать адрес и пароль для сайта, а по вашему нажатию
              подставить код подтверждения из письма на этот адрес.
            </p>
            <a className="btn secondary" href={settingsUrl}>
              К настройкам расширения
            </a>
          </>
        ) : !validCode ? (
          <>
            <h1>Подключение расширения</h1>
            <p>
              Откройте «Укрытие для Chromium» на панели браузера и начните
              подключение из него.
            </p>
            <a className="btn secondary" href={settingsUrl}>
              Установка и настройки
            </a>
          </>
        ) : loading ? (
          <p role="status">Проверяю сессию…</p>
        ) : !account ? (
          <>
            <h1>{authTitle}</h1>
            <p>Войдите в аккаунт, к которому хотите подключить расширение.</p>
            <AuthView
              initial="login"
              onLogin={loadAccount}
              changeTitle={setAuthTitle}
            />
          </>
        ) : (
          <>
            <h1>Подключить Укрытие для Chromium?</h1>
            <p className="connect-account">
              <ShieldCheck size={17} /> {account.email}
            </p>
            <p>
              Расширение сможет искать и создавать почтовые адреса. После
              разблокировки вы сможете сохранять и подставлять логины и пароли,
              а при регистрации — подставлять код из письма на созданный адрес.
              Подключение можно отозвать в настройках.
            </p>
            <div className="pair-code">
              <span>Сверьте код с кодом в окне расширения</span>
              <strong>{code}</strong>
            </div>
            <button
              className="btn primary"
              disabled={submitting}
              onClick={approve}
            >
              {submitting ? "Подключаем…" : "Подключить расширение"}
            </button>
            <a className="subtle-link" href={settingsUrl}>
              Отмена
            </a>
          </>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </section>
    </main>
  );
}

export function ExtensionSettings({
  demo,
  notify,
}: {
  demo: boolean;
  notify: (message: string) => void;
}) {
  const [links, setLinks] = useState<Link[]>([]);
  const [error, setError] = useState("");
  const [revoking, setRevoking] = useState("");
  const [revision, retry] = useState(0);
  const standalone =
    location.protocol === "file:" ||
    document.documentElement.dataset.preview === "demo";
  useEffect(() => {
    let active = true;
    setError("");
    setLinks([]);
    if (!demo)
      api<{ items: Link[] }>("/me/extensions")
        .then((data) => {
          if (active) setLinks(data.items);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    return () => {
      active = false;
    };
  }, [demo, revision]);
  async function revoke(id: string) {
    setRevoking(id);
    setError("");
    try {
      await api("/me/extensions/" + encodeURIComponent(id), "DELETE");
      setLinks((current) => current.filter((link) => link.id !== id));
      notify("Доступ расширения отозван");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRevoking("");
    }
  }
  return (
    <section className="panel extension-settings">
      <div className="panel-heading">
        <span className="icon-tile">
          <Puzzle />
        </span>
        <div>
          <h2>Расширение для Chromium</h2>
          <p>
            При регистрации расширение создаёт почтовый адрес, генерирует пароль
            и сохраняет их в одной карточке. На шаге подтверждения откройте
            расширение, чтобы подставить код из письма. При следующем входе
            выберите сохранённую карточку, чтобы заполнить форму.
          </p>
        </div>
      </div>
      {standalone ? (
        <a
          className="btn secondary"
          href={"http://localhost:8080" + settingsUrl}
        >
          Открыть настройки в локальном кабинете
        </a>
      ) : (
        <>
          <a className="btn secondary" download href={archiveUrl}>
            <Download size={16} /> Скачать расширение
          </a>
          <details className="extension-install">
            <summary>Как установить</summary>
            <ol>
              <li>
                Распакуйте ZIP в папку, которую будете хранить на компьютере.
              </li>
              <li>
                Откройте <code>chrome://extensions</code>, включите режим
                разработчика и нажмите «Загрузить распакованное расширение».
                Выберите папку с <code>manifest.json</code>.
              </li>
              <li>
                Откройте «Укрытие» на панели расширений. Начните подключение и
                сверьте код в кабинете.
              </li>
            </ol>
          </details>
          {location.origin === "http://localhost:8080" && (
            <p className="demo-shop-note">
              На стенде <code>browser-demo</code> можно проверить{" "}
              <a
                href="http://shop.localhost:8091/register/password"
                target="_blank"
                rel="noreferrer"
              >
                регистрацию с генератором
              </a>
              {" и "}
              <a
                href="http://shop.localhost:8091/login/password"
                target="_blank"
                rel="noreferrer"
              >
                вход с паролем
              </a>
              .
            </p>
          )}
        </>
      )}
      {links.length > 0 && (
        <div className="extension-devices">
          <h3>Подключения</h3>
          {links.map((link) => (
            <div className="list-line" key={link.id}>
              <div>
                <strong>{link.name}</strong>
                <small>
                  Подключено{" "}
                  {new Date(link.created_at * 1000).toLocaleDateString("ru-RU")}
                </small>
              </div>
              <button
                className="subtle-link"
                disabled={!!revoking}
                onClick={() => revoke(link.id)}
              >
                Отозвать доступ
              </button>
            </div>
          ))}
        </div>
      )}
      {error && (
        <div className="error" role="alert">
          {error}{" "}
          <button className="subtle-link" onClick={() => retry((x) => x + 1)}>
            Повторить
          </button>
        </div>
      )}
    </section>
  );
}
