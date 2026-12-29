import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, ArrowUp, ArrowUpRight, Check, ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { offline } from "../iris/navigation";
import { api, type Catalog, demoCatalog, type Space } from "../data";
import { isIdea, type Feature } from "../iris/content";
import { Brand, Icon, ServiceLogo } from "../iris/parts";
import { localDay, money, monthly } from "../iris/schedule";
import { shortDate } from "./demo";
import { Detail } from "./Focus";
import { Matrix } from "./Screen";
import { type ControlProps, type Mode } from "./kit";

const walkthrough=[
  [2,"Новый адрес","Для каждого сайта Твин создаёт отдельный адрес. Отключите его, если надоест рассылка."],
  [0,"Свой пароль","Твин сохраняет логин и пароль в карточке сайта. Нажмите на круглые стрелки, чтобы сменить пароль."],
  [1,"Вход по коду","Твин находит код в письме. Нажмите на него, чтобы скопировать и вставить на сайте."],
] as const;
export type AddSite={create:(site:string)=>void};
export function Tour({pad,create}:{pad:ControlProps}&AddSite){
  const {f,sounds}=pad;
  const [step,advance]=useState(0);
  const [n]=walkthrough[step];
  return <section className="pc-frame pc-section pc-tour" id="steps">
    <div className="pc-section-head"><h2>Как работает Твин</h2>
      <button className="pc-small-link" onClick={()=>create("")}>Добавить свой сайт <Plus size={19}/></button>
    </div>
    <div className="pc-sandbox">
      <div className="pc-lessons">
        <div className="pc-steps" role="group" aria-label="Шаги регистрации">
          {walkthrough.map(([,title],i)=><button key={i} aria-label={title} aria-pressed={i===step}
            onClick={()=>{sounds.strike("tap");advance(i)}}><span>0{i+1}</span></button>)}
        </div>
        <div className="pc-lesson-copy" key={step}>
          <h3>{walkthrough[step][1]}</h3>
          <p>{walkthrough[step][2]}</p>
        </div>
        <button className="pc-small-link" onClick={()=>{sounds.strike("tap");advance((step+1)%3)}}>
          {step<2?"Дальше":"Сначала"} <ArrowRight size={19}/>
        </button>
      </div>
      <div className="pc-practice">
        <div className="pc-account-picker" role="group" aria-label="Сайт для примера">
          {f.services.map((service,i)=><button key={service.name} onClick={()=>{sounds.strike("dial");f.select(i)}}
            aria-label={service.label} aria-pressed={f.active===i}><ServiceLogo name={service.name}/><span>{service.label}</span></button>)}
        </div>
        <Detail f={f} mode={n}/>
      </div>
    </div>
  </section>;
}

export function Catalogue({shown}:{shown:Feature[]}){
  return <section id="gallery" className="pc-frame pc-section pc-catalogue">
    <div className="pc-section-head"><h2>Возможности</h2><a href="#demo/home" className="pc-small-link">В демо-кабинет <ArrowUpRight size={19}/></a></div>
    <div className="pc-features">{shown.map(f=><a href={"#feature/"+f.key} key={f.key}>
      <span className="pc-tile-icon"><Icon name={f.symbol} size={25}/></span>
      <span><b>{f.title}{isIdea(f.key)&&<sup>Идея</sup>}</b><small>{f.sub}</small></span><ArrowUpRight size={18}/></a>)}</div>
  </section>;
}

export function Stories({pad,space}:{pad:ControlProps;space:Space}){
  const [offset,move]=useState(0);
  const {from,charges,total}=monthly(space.reminders||[],localDay(),offset);
  const month=new Date(from*86400000).toLocaleDateString("ru-RU",{month:"long",year:"numeric",timeZone:"UTC"}).replace(" г.","");
  function shift(n:number){move(n);pad.sounds.strike("dial")}
  return <section id="stories" className="pc-band">
    <div className="pc-frame pc-section pc-budget">
      <div>
        <h2>Сколько уйдёт <br/>на подписки?</h2>
        <p>Посмотрите расходы по месяцам и выберите, когда напомнить о продлении. Суммы в демо условные.</p>
        <a className="pc-small-link" href="#demo/pay">Открыть календарь <ArrowUpRight size={19}/></a>
      </div>
      <div className="pc-calc">
        <div className="pc-calc-top">
          <button aria-label="Предыдущий месяц" disabled={offset<=-12} onClick={()=>shift(offset-1)}><ChevronLeft size={20}/></button>
          <button className="pc-month" onClick={()=>shift(0)} title="Вернуться к текущему месяцу">{month}</button>
          <button aria-label="Следующий месяц" disabled={offset>=12} onClick={()=>shift(offset+1)}><ChevronRight size={20}/></button>
        </div>
        <div role="status" className="pc-total"><span className="pc-sr">{month}, {money(total)}</span><Matrix value={money(total).replace(/\s+/gu," ")}/></div>
        <div className="pc-expenses">
          {charges.map(({due,r})=>{
            const index=pad.f.services.findIndex(s=>s.ref===r.identity_id);
            const content=<><ServiceLogo name={r.name}/><b className="ell">{r.name}</b><small>{shortDate(due)}</small><span>{money(r.amount_minor)}</span><ArrowUpRight size={16}/></>;
            return index<0?<a key={r.id+due} href="#demo/pay">{content}</a>:
              <button key={r.id+due} onClick={()=>{pad.f.select(index);pad.sounds.strike("open");pad.inspect(3)}}>{content}</button>;
          })}
          {!charges.length&&<p>На этот месяц платежей нет.</p>}
        </div>
      </div>
    </div>
  </section>;
}
const questions=[
  ["Как пользоваться пультом?", "Выберите функцию клавишей от 1 до 5. Регулятор справа от дисплея переключает сайты. Нажмите на экран, фиолетовую клавишу или Enter, чтобы открыть подробности.", "site", "К пульту"],
  ["Зачем нужна почтовая маска?", "Это отдельный адрес для одного сайта. Магазин или сервис отправит письмо на маску, а вы получите его в Твине. Если надоест рассылка, выключите приём для этого сайта.", "feature/alias", "Подробнее о масках"],
  ["Можно перенести пароли из Chrome?", "В полной версии выберите CSV-файл из Chrome. До сохранения вы увидите новые карточки и повторы. В демо импорт отключён.", "import", "К импорту"],
  ["Где найти проверку паролей?", "Выберите «Защита» на пульте. В демо два сайта используют одинаковый пароль. Смените пример пароля у одного из них и проверьте отчёт в кабинете.", "demo/watch", "Открыть отчёт"],
  ["Твин сам оплачивает подписки?", "Твин показывает календарь расходов и напоминает о продлении. Оплата и отмена подписок остаются на стороне сервисов.", "demo/pay", "Открыть календарь"],
  ["Как открыть Твин на телефоне?", "Откройте эту страницу в браузере телефона. В кабинете основные разделы и кнопка добавления сайта будут на нижней панели.", "platforms", "Посмотреть"],
];
export function Questions(){
  const [open,expand]=useState<number|null>(0);
  return <section className="pc-frame pc-section pc-faq" id="help">
    <div><h2>Вопросы <br/>и ответы</h2><a className="pc-small-link" href="#guide">Руководство <ArrowUpRight size={19}/></a></div>
    <div>{questions.map(([q,a,url,label],i)=><article key={q}>
      <button aria-expanded={open===i} onClick={()=>expand(open===i?null:i)}>{q}<Plus size={21}/></button>
      {open===i&&<div><p>{a}</p><a className="pc-small-link" href={"#"+url}>{label}<ArrowUpRight size={16}/></a></div>}
    </article>)}</div>
  </section>;
}
export function Footer({create}:AddSite){
  return <footer className="pc-bottom"><div className="pc-frame">
    <div className="pc-bottom-main"><Brand/>
      <div><a href="#gallery">Возможности</a><a href="#plans">Тарифы</a><a href="#demo/home">Демо-кабинет</a></div>
      <div><a href="#extension">Расширение</a><a href="#platforms">На телефоне</a><a href="#import">Импорт из Chrome</a></div>
      <div><a href="#help">Помощь</a><a href="#about">О Твине</a><a href="#privacy">Приватность</a></div>
      <button className="pc-button primary" onClick={()=>create("")}>Добавить сайт <Plus size={19}/></button>
    </div>
    <div className="pc-legal"><b>© Твин, {new Date().getFullYear()}</b><span>В демо используются вымышленные данные.</span><a href="#site" aria-label="В начало страницы"><ArrowUp size={21}/></a></div>
  </div></footer>;
}
const shortcuts:Record<string,Mode>={alias:2,monitor:4,password:0,inbox:1,pay:3};
export function FeaturePage({item,pad}:{item:Feature;pad:ControlProps}){
  const n=shortcuts[item.key];
  return <section className="pc-frame pc-inner-page">
    <a className="pc-small-link" href="#gallery"><ArrowLeft size={18}/>Возможности</a>
    <div className="pc-feature-body">
      <div>
        <div className="pc-overline">{item.title}{isIdea(item.key)?" · Идея":""}</div>
        <h1>{item.headline}</h1>
        <p>{item.description}</p>
        <div className="pc-start">
          {n!==undefined&&<button className="pc-button primary" onClick={()=>pad.inspect(n)}>Попробовать <ArrowUpRight size={20}/></button>}
          <a className={n===undefined?"pc-button primary":"pc-small-link"} href={"#"+item.target}>{item.cta}<ArrowRight size={18}/></a>
        </div>
      </div>
      {n!==undefined?<button className="pc-feature-symbol" aria-label={"Попробовать · "+item.title} onClick={()=>{pad.sounds.strike("open");pad.inspect(n)}}><span><Icon name={item.symbol} size="44%"/></span></button>:
        <a href={"#"+item.target} className="pc-feature-symbol" aria-label={item.cta+" · "+item.title}><span><Icon name={item.symbol} size="44%"/></span></a>}
    </div>
  </section>
}
export function Plans(){
  const [cat, setCat] = useState<Catalog | undefined>(offline ? demoCatalog : undefined),
    [error, setError] = useState(""),
    [retry, refresh] = useState(0);
  useEffect(() => {
    if (offline) return;
    let valid = true;
    setError("");
    api<Catalog>("/plans")
      .then((info) => {
        if (valid) setCat(info);
      })
      .catch((e) => {
        if (valid) setError(e.message);
      });
    return () => {
      valid = false;
    };
  }, [retry]);
  return <section className="pc-frame pc-inner-page pc-plans">
    <a className="pc-small-link" href="#site"><ArrowLeft size={18}/>На главную</a>
    <h1>Тарифы Твина</h1>
    {error ? <p role="alert">{error} <button className="pc-small-link" onClick={()=>refresh(retry+1)}>Повторить <ArrowRight size={17}/></button></p> :
      !cat ? <p role="status">Загружаем тарифы…</p> : <>
      <p>{offline?"Пример сравнения тарифов. В демо нет оплаты и списаний.":cat.checkout_available?"Выберите лимиты для своих сайтов. Без автопродления.":"Сравните доступные лимиты. Оплата пока недоступна."}</p>
      <div className="pc-plan-list">{cat.plans.map(plan=><article key={plan.id}>
      <h2>{plan.name}</h2><strong>{plan.currency==="RUB"?money(plan.price_minor):(plan.price_minor/100).toLocaleString("ru-RU")+" "+plan.currency}</strong>
      <small>{plan.price_minor?"за "+plan.period_days+" дней":"без привязки карты"}</small>
      <ul>{["Адресов — "+plan.aliases,"Входящих писем — "+plan.incoming,"Ответов — "+plan.replies,"Хранение писем — "+plan.retention_days+" дн.","Объём — "+plan.storage_mib+" МиБ","Пароли и коды входа","Расширение для браузера"].map(text=><li key={text}><Check size={17}/>{text}</li>)}</ul>
      <a className="pc-full" href={offline?"#demo/plans":"#app/plans"}>Посмотреть в кабинете <ArrowUpRight size={18}/></a>
    </article>)}</div></>}
  </section>;
}
