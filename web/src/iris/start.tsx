import { useState } from "react";
import { ArrowRight, ChevronRight, ShieldCheck, Copy, Plus, ChevronDown, Mail, Star, ArrowUpRight } from "lucide-react";
import { type Message, type Identity, type Space, dateLabel } from "../data";
import { type Organizer } from "./cards";
import { RenewalNotice } from "./renewals";
import { ServiceLogo, Icon, Mark } from "./parts";
import { Wave, shade } from "../iris/Wave";
import { verificationCode } from "../mail-code";
import { CodeButton } from "./code";
import { money, nextDue } from "./schedule";
import { shortDate, otherMatch, examples } from "../pult/demo";

type HomeProps = {
  space: Space;
  demo: boolean;
  organizer: Organizer;
  openCard: (c: Identity) => void;
  openLetter: (m: Message) => void;
  copy: (value:string)=>void;
  masked:boolean;
  create: () => void;
};
function Activity({ messages, partial }:{ messages: Message[]; partial:boolean }) {
  const [days,range]=useState(7);
  const buckets=days===7?7:10;
  const now=new Date();
  const bars=Array.from({length:buckets},(_,i)=>{
    const start=new Date(now.getFullYear(),now.getMonth(),now.getDate()+1-(buckets-i)*(days/buckets));
    const end=new Date(start); end.setDate(start.getDate()+days/buckets);
    const count=messages.filter(m=>m.created_at>=start.getTime()/1000 && m.created_at<end.getTime()/1000).length;
    return {start,label:days===7?start.toLocaleDateString("ru",{weekday:"short"}):start.getDate(),count};
  });
  const max=Math.max(1,...bars.map(b=>b.count));
  const sum=bars.reduce((sum,b)=>sum+b.count,0);
  const forms={one:"входящее письмо",few:"входящих письма",many:"входящих писем",other:"входящих писем",two:"входящих письма",zero:"входящих писем"};
  return <section className="tw-panel tw-activity">
    <div className="tw-panel-title"><h2>Активность</h2>
      <label className="tw-period">
        <select value={days} aria-label="Период активности" onChange={e=>range(+e.target.value)}>
          <option value="7">7 дней</option><option value="30">30 дней</option>
        </select><ChevronDown size={14}/>
      </label>
    </div>
    <div className="tw-count"><strong>{sum}</strong> {partial?"из загруженных писем":forms[new Intl.PluralRules("ru").select(sum)]}</div>
    <div className="tw-chart" role="list" aria-label="Получено писем">
      {bars.map(({start,count,label},i)=><div className="tw-bar" tabIndex={0} role="listitem" key={i} aria-label={start.toLocaleDateString("ru")+" — "+count}>
        <span><i style={{height:count?Math.max(8,100*count/max)+"%":"3px"}}><b>{count}</b></i></span><small>{label}</small>
      </div>)}
    </div>
  </section>;
}

function Upcoming({space,href}:{space:Space;href:string}){
  const rows=(space.reminders||[]).flatMap(row=>{
    const date=nextDue(row);
    if(date===undefined)return [];
    return [{row,date,site:space.identities.find(c=>c.id===row.identity_id)}];
  }).sort((a,b)=>a.date-b.date).slice(0,3);
  return <section className="tw-activity folio-pay">
    <h2><a href={href+"pay"}>Подписки <ArrowUpRight size={20}/></a></h2>
    {!rows.length&&<a className="ds-to-mail" href={href+"pay"}>Добавить подписку <Plus size={16}/></a>}
    {rows.map(({row,date,site})=><a href={href+"pay"} key={row.id} className="folio-due">
      <ServiceLogo name={row.name} contact={site}/>
      <span className="ell"><b className="ell">{row.name}</b><small>{shortDate(date)}</small></span>
      <strong>{money(row.amount_minor)}</strong>
    </a>)}
  </section>;
}

export function Start({space,demo,organizer,openCard,openLetter,copy,masked,create}:HomeProps){
  const [unreadOnly,choose]=useState(false);
  const href=demo?"#demo/":"#app/";
  const mail=space.messages.filter(m=>m.direction==="inbound"&&!["quarantine","request"].includes(m.state)&&!m.channel);
  const unread=mail.filter(m=>!m.read);
  const visible=(unreadOnly?unread:mail).slice(0,5);
  const masks=space.identities.filter(c=>organizer.get(c).folder==="active");
  const fav=masks.filter(c=>organizer.get(c).star);

  const shortcuts=(fav.length?fav:masks).slice(0,3);
  const repeat=demo&&examples.some(({id})=>!!otherMatch(space.identities.find(c=>c.id==="c"+id),space));
  const {used,limit}=space.quota;
  const active=masks.filter(c=>c.email_alias.state==="active").length;
  const secure=space.mfa && space.privateVault;
  const today=new Date();
  const greeting=today.getHours()<5?"Доброй ночи":today.getHours()>=18?"Добрый вечер":today.getHours()<12?"Доброе утро":"Добрый день";

  return <div className="ds-overview">
    <div className="ds-ink-banner">
      <div className="ds-app-width">
        <div className="ds-greet">
          <div><time>{today.toLocaleDateString("ru",{weekday:"long",day:"numeric",month:"long"}).replace(/^./, c=>c.toLocaleUpperCase("ru"))}</time>
            <h1>{demo?<>{greeting}, <em>Мила</em></>:<>Мой <em>Твин</em></>}</h1>
          </div>
          <div className="ds-head-buttons">
            <a className="ds-cta ds-dim" href={href+"pay"}><Icon name="CreditCard" size={18}/>Подписки</a>
            <button className="ds-cta ds-light" onClick={create}><Plus size={19}/>Добавить сайт</button>
          </div>
        </div>
        <div className="ds-stripe">
          <a href={href+(fav.length?"fav":"cards")}>{fav.length?"Избранные сайты":"Недавние сайты"} <ChevronRight size={17}/></a>
          <a href={href+"cards"}>Все сайты <span>{masks.length}</span> <ArrowUpRight size={16}/></a>
        </div>
      </div>
    </div>
    <div className="ds-app-width ds-desk">
      <div className="ds-favorites" aria-label="Быстрый доступ">
        {shortcuts.map((c,index)=><article className="ds-slip" key={c.id} data-shade={shade(c)}>
          <Wave index={index}/>
          <button className="ds-slip-main" onClick={()=>openCard(c)} aria-label={"Открыть карточку "+c.label}>
            <span className="ds-slip-head"><ServiceLogo contact={c}/><span><b className="ell">{c.label}</b>
              <small>{c.email_alias.state==="active"?organizer.get(c).category:"Маска на паузе"}</small></span></span>
            <span className="ds-slip-line ell">{masked?"••••@••••":c.email_alias.address}</span>
          </button>
          <button disabled={organizer.saving(c)} onClick={()=>organizer.change(c,{star:!organizer.get(c).star})} aria-pressed={!!organizer.get(c).star} title={fav.length?"Убрать из избранного":"В избранное"} aria-label={(fav.length?"Убрать из избранного — ":"В избранное — ")+c.label} className="ds-pin"><Star size={18}/></button>
          <button className="ds-copy-id" onClick={()=>copy(c.email_alias.address)} title="Скопировать адрес" aria-label={"Скопировать адрес "+c.label}><Copy size={17}/></button>
        </article>)}
        {!shortcuts.length?<button className="ds-add-slip" onClick={create}><Plus size={22}/>Добавить первый сайт</button>:shortcuts.length<3?<a className="ds-add-slip" href={href+"cards"}><Plus size={22}/>Выбрать сайты</a>:null}
      </div>
      {!demo && <RenewalNotice rows={space.reminders||[]}/>}
      {space.forwarding.inbound_paused && <div role="status" className="mail-status"><Icon name="MailWarning"/>Приём писем приостановлен. Маски и пароли по-прежнему доступны.</div>}
      <div className="ds-desk-body">
        <section className="ds-incoming">
          <div className="ds-row-top">
            <h2>Входящие</h2>
            <div className="ds-pick">
              <button onClick={()=>choose(false)} aria-pressed={!unreadOnly}>Все</button>
              <button onClick={()=>choose(true)} aria-pressed={unreadOnly}>Новые <span>{unread.length}</span></button>
            </div>
          </div>
          <div className="ds-mail-list">
          {visible.map(m=>{
            const c=space.identities.find(c=>c.id===m.identity_id);
            const code=verificationCode(m.subject||"",m.body_text||"");
            return <div className={"ds-mail-row"+(!m.read?" ds-new":"")} key={m.id}>
              <button onClick={()=>openLetter(m)} aria-label={(c?.label||m.sender)+" · "+(m.subject||"Без темы")}>
                <ServiceLogo contact={c}/><span className="ds-from ell">{c?.label||m.sender}{!m.read&&<i/>}</span>
                <span className="ds-subject ell">{m.subject||"Без темы"}</span>
              </button>
              {code&&!masked&&<CodeButton code={code}/>}
              <time>{dateLabel(m.created_at)}</time>
            </div>
          })}
          {!visible.length&&<div className="tw-none"><Mail size={28}/>{unreadOnly?"Вы прочитали все новые письма.":"Новые письма появятся здесь."}</div>}
          </div>
          <a className="ds-to-mail" href={href+"inbox"}>Все письма <ArrowRight size={17}/></a>
        </section>
        <aside className="ds-summary">
          {(demo||!!space.reminders?.length)?<Upcoming space={space} href={href}/>:<Activity messages={mail} partial={!!space.nextCursor}/>}
          <div className="ds-info">
            {!demo&&<a href="#app/parking"><Icon name="CarFront" size={23}/><span><b>Парковка</b><small>QR-код для автомобиля</small></span><ChevronRight size={17}/></a>}
            {demo?<a href="#demo/watch"><Icon name="KeyRound" size={23}/><span><b>Пароли</b><small>{repeat?"У двух сайтов одинаковый пароль":"У тестовых сайтов нет повторов"}</small></span><ChevronRight size={17}/></a>:<a href={href+"plans"}><Mark/><span><b>Активных масок · {active}</b><small>Занято {used} из {limit} адресов</small></span><ChevronRight size={17}/></a>}
            <a href={href+"scan"}><ShieldCheck size={23}/><span><b>{secure?"Защита настроена":"Уровень защиты"}</b>
             <small>{!space.mfa?"Подключить второй фактор":!space.privateVault?"Настроить ключ хранилища":"Проверить настройки входа"}</small></span><ChevronRight size={17}/></a>
          </div>
        </aside>
      </div>
      <div className="tw-helpers">{([["extension","Puzzle","Расширение"],["import","FileSpreadsheet","Импорт из Chrome"],["guide","CircleHelp","Как это работает"]] as const).map(([route,symbol,text])=><a href={"#"+route} key={route}><Icon name={symbol} size={16}/>{text}</a>)}</div>
    </div>
  </div>;
}
