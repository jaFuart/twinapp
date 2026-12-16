import { useEffect, useState, type FormEvent } from "react";
import { Eye, EyeOff, MailCheck, ShieldCheck } from "lucide-react";
import { api, setCsrf } from "./data";
type AuthMethods = { email: boolean; invitation: boolean; inbound_paused?: boolean };
export type AuthMode =
  | "login"
  | "register"
  | "invitation"
  | "recover"
  | "verify-email"
  | "forwarding"
  | "reset"
  | "email-change";
export function AuthView({
  initial,
  token,
  onLogin,
  changeTitle,
}: {
  initial: AuthMode;
  token?: string;
  onLogin: () => Promise<void>;
  changeTitle: (s: string) => void;
}) {
  const [mode, setMode] = useState(initial),
    [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [visible, show] = useState(false),
    [consent, agree] = useState(false),
    [methods, setMethods] = useState<AuthMethods>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState(""),
    [challenge, setChallenge] = useState(""),
    [code, setCode] = useState(""),
    [terms, setTerms] = useState(false),
    [timer, setTimer] = useState(0);
  const title = challenge
    ? "Подтвердите вход"
    : {
        login: "Вход в Твин",
        register: "Создать аккаунт",
        invitation: "Войти по приглашению",
        recover: "Восстановить доступ",
        "verify-email": "Подтвердить почту",
        forwarding: "Подтвердить пересылку",
        reset: "Новый пароль",
        "email-change": "Подтвердить смену почты",
      }[mode];
  const unavailable = methods?.email === false && (mode === "register" || mode === "recover");
  useEffect(() => changeTitle(title), [title, changeTitle]);
  useEffect(() => {
    if (location.protocol === "file:" || document.documentElement.dataset.preview === "demo")
      return;
    let active = true;
    api<AuthMethods>("/auth/methods")
      .then((value) => {
        if (active) setMethods(value);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (timer <= 0) return;
    const id = setTimeout(() => setTimer(timer - 1), 1000);
    return () => clearTimeout(id);
  }, [timer]);
  const switchMode = (v: AuthMode) => {
    setMode(v);
    setError("");
    setNotice("");
    setChallenge("");
    setPassword("");
    show(false);
    agree(false);
    setCode("");
  };
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy || unavailable) return;
    setBusy(true);
    setError("");
    try {
      if (challenge) {
        const res = await api<{ csrf_token: string }>("/auth/login/mfa", "POST", {
          token: challenge,
          code,
        });
        setCsrf(res.csrf_token);
        await onLogin();
      } else if (mode === "login") {
        const res = await api<{
          mfa_required?: boolean;
          token?: string;
          csrf_token: string;
        }>("/auth/login", "POST", { email, password });
        if (res.mfa_required) {
          setChallenge(res.token || "");
          setPassword("");
        } else {
          setCsrf(res.csrf_token);
          await onLogin();
        }
      } else if (mode === "invitation") {
        const result = await api<{ login: string }>("/auth/invitation", "POST", {
          token,
          password,
          adult_consent: consent,
        });
        setEmail(result.login);
        setPassword("");
        show(false);
        setNotice(
          "Сохраните логин для входа на всех устройствах. Восстановление пароля по почте отключено.",
        );
      } else if (mode === "register") {
        await api("/auth/register", "POST", {
          email,
          password,
          adult_consent: consent,
        });
        setNotice(
          "Проверьте почту и подтвердите адрес по ссылке." +
            (location.hostname === "localhost"
              ? " В локальном стенде письмо появится в Mailpit."
              : ""),
        );
        setTimer(60);
        setPassword("");
      } else if (mode === "recover") {
        await api("/auth/password-reset/request", "POST", { email });
        setNotice(
          "Если аккаунт зарегистрирован, письмо со ссылкой появится в вашем ящике." +
            (location.hostname === "localhost" ? " В локальном стенде откройте Mailpit." : ""),
        );
      } else {
        const path = {
          "verify-email": "/auth/verify-email",
          forwarding: "/me/forwarding/confirm",
          reset: "/auth/password-reset/confirm",
          "email-change": "/me/login-email-change/confirm",
        }[mode];
        await api(path, "POST", mode === "reset" ? { token, password } : { token });
        setPassword("");
        setNotice(
          mode === "forwarding"
            ? "Адрес пересылки подтверждён."
            : mode === "reset"
              ? "Новый пароль сохранён."
              : "Почтовый адрес подтверждён.",
        );
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function resend() {
    setBusy(true);
    try {
      await api("/auth/resend-verification", "POST", { email });
      setTimer(60);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const mail = ["login", "register", "recover"].includes(mode);
  if (location.protocol === "file:" || document.documentElement.dataset.preview === "demo")
    return (
      <div className="form">
        <p>
          Аккаунты и доставка почты доступны в запущенном локальном проекте. Этот файл
          показывает кабинет на примерах.
        </p>
        <a className="btn primary" href="http://localhost:8080">
          Открыть локальный кабинет
        </a>
      </div>
    );
  if (unavailable)
    return (
      <div className="form">
        <p className="notice" role="status">
          {mode === "recover"
            ? "Восстановление пароля по почте отключено."
            : methods.invitation
              ? "Сейчас зарегистрироваться можно по приглашению. Откройте ссылку из приглашения, чтобы создать аккаунт."
              : "Регистрация временно закрыта."}
        </p>
        <button className="btn primary" type="button" onClick={() => switchMode("login")}>
          Перейти ко входу
        </button>
      </div>
    );
  return (
    <form className="form" onSubmit={submit}>
      {notice ? (
        <>
          <div className="form-result">
            {mode === "invitation" ? <ShieldCheck /> : <MailCheck />}
            <p>{notice}</p>
          </div>
          {mode === "invitation" && (
            <label>
              Ваш логин
              <input readOnly value={email} onFocus={(event) => event.target.select()} />
            </label>
          )}
          {mode === "register" && (
            <button
              type="button"
              className="btn secondary"
              disabled={busy || timer > 0}
              onClick={resend}
            >
              {timer ? "Повторная отправка через " + timer + " с" : "Отправить ещё раз"}
            </button>
          )}
          <button type="button" className="btn primary" onClick={() => switchMode("login")}>
            Перейти ко входу
          </button>
        </>
      ) : (
        <>
          {challenge ? (
            <label>
              Код из приложения или резервный код
              <input
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                required
              />
            </label>
          ) : (
            <>
              {mail ? (
                <label>
                  {mode === "login" && methods?.email === false ? "Логин" : "Электронная почта"}
                  <input
                    type="email"
                    autoComplete={mode === "login" ? "username" : "email"}
                    placeholder="name@example.ru"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    maxLength={320}
                  />
                </label>
              ) : mode === "invitation" ? (
                <p className="notice">
                  Придумайте пароль. Твин выдаст отдельный логин.{" "}
                  {methods?.inbound_paused && "Письма и коды с сайтов пока не приходят. "}
                  Отправка и восстановление по почте отключены.
                </p>
              ) : (
                <p className="notice">
                  <ShieldCheck size={18} /> Подтвердите действие, запрошенное по ссылке из
                  письма.
                </p>
              )}
              {["login", "register", "reset", "invitation"].includes(mode) && (
                <label>
                  Пароль
                  <div className="password">
                    <input
                      type={visible ? "text" : "password"}
                      autoComplete={mode === "login" ? "current-password" : "new-password"}
                      value={password}
                      minLength={mode === "login" ? 1 : 12}
                      placeholder={mode === "login" ? "Ваш пароль" : "Не менее 12 символов"}
                      onChange={(e) => setPassword(e.target.value)}
                      required
                    />
                    <button
                      type="button"
                      onClick={() => show(!visible)}
                      aria-label={visible ? "Скрыть пароль" : "Показать пароль"}
                    >
                      {visible ? <EyeOff size={17} /> : <Eye size={17} />}
                    </button>
                  </div>
                </label>
              )}
              {(mode === "register" || mode === "invitation") && (
                <>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={consent}
                      onChange={(e) => agree(e.target.checked)}
                      required
                    />
                    Мне исполнилось 18 лет, я принимаю условия тестового стенда.
                  </label>
                  <button
                    className="subtle-link"
                    type="button"
                    onClick={() => setTerms(!terms)}
                  >
                    Условия и обработка данных
                  </button>
                  {terms && (
                    <div className="notice">
                      Стенд предназначен для проверки на синтетических данных.
                      {mode === "invitation"
                        ? "Служебный логин используется только для входа. Сохраните его вместе с паролем."
                        : "Адрес аккаунта нужен для входа и восстановления доступа."}{" "}
                      Тексты писем обрабатываются сервером для показа и пересылки. Не
                      используйте стенд для рассылок или хранения чувствительной переписки.
                    </div>
                  )}
                </>
              )}
            </>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="btn primary" disabled={busy}>
            {busy
              ? "Подождите…"
              : challenge
                ? "Подтвердить"
                : mode === "login"
                  ? "Войти"
                  : mode === "register" || mode === "invitation"
                    ? "Создать аккаунт"
                    : mode === "recover"
                      ? "Получить ссылку"
                      : mode === "reset"
                        ? "Сохранить пароль"
                        : "Подтвердить"}
          </button>
          {!challenge && mode === "login" && methods?.email === false && (
            <p className="notice">
              {methods.invitation
                ? "Новый аккаунт можно создать по приглашению."
                : "Регистрация временно закрыта."}{" "}
              {methods.inbound_paused && "Письма и коды с сайтов пока не приходят. "}
              Восстановление по почте отключено.
            </p>
          )}
          {!challenge && mode === "login" && methods?.email !== false && (
            <div className="form-links">
              <button type="button" onClick={() => switchMode("register")}>
                Создать аккаунт
              </button>
              <button type="button" onClick={() => switchMode("recover")}>
                Забыли пароль?
              </button>
            </div>
          )}
          {!challenge && ["register", "recover"].includes(mode) && (
            <button type="button" className="subtle-link" onClick={() => switchMode("login")}>
              У меня уже есть аккаунт
            </button>
          )}
        </>
      )}
      {notice && error && <p className="error">{error}</p>}
    </form>
  );
}
