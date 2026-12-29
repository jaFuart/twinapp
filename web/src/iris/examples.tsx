import { useState } from "react";
import { ArrowRight, Check, ChevronDown, Copy, Eye, EyeOff, KeyRound, Link, Mail, MessageSquare, Phone, RefreshCw, ShieldCheck } from "lucide-react";
import type {Identity,Renewal} from "../data";
import { nextDue, money } from "./schedule";
import { examples, sampleSecret, shortDate } from "../pult/demo";

type Params={card:Identity;panel:"share"|"phone"|"vault";copy:(s:string)=>void;row?:Renewal;changePassword?:()=>void};
export function ExampleFields({card,panel,copy,row,changePassword}:Params){
  const [revealed,reveal]=useState(false);
  const [site,change]=useState(!!card.site_host);
  const [note,addNote]=useState(false);
  const [preview,show]=useState(false);
  const [ttl,expire]=useState("1 час");
  const [ring,ringOnce]=useState(false);
  const email=card.email_alias.address;
  const code=(examples.find(item=>"c"+item.id===card.id)?.code)||"531290";
  const date=row&&nextDue(row);
  const phone=card.demoPhone || "+7 (000) 000-00-00";
  const label=card.label;
  const hint=<div className="sample-tip"><ShieldCheck size={15}/>Демо · Данные для примера</div>;
  if(panel==="vault") return <section className="sample-pane">
    <h3>Данные для входа</h3>
    <div><small>Логин</small><div className="sample-value"><Mail size={17}/><span className="ell">{email}</span>
      <button title="Скопировать логин" aria-label="Скопировать логин" onClick={()=>copy(email)}><Copy size={16}/></button>
    </div></div>
    <div><small>Пароль</small><div className="sample-value"><KeyRound size={17}/><span>{revealed?sampleSecret(card):"••••••••••••••"}</span>
      <button aria-pressed={revealed} onClick={()=>reveal(!revealed)} aria-label={revealed?"Скрыть пример":"Показать пример"}>{revealed?<EyeOff size={17}/>:<Eye size={17}/>}</button>
      {changePassword&&<button aria-label="Сменить пример пароля" title="Сменить пример пароля" onClick={()=>{changePassword();reveal(true)}}><RefreshCw size={17}/></button>}
    </div></div>
    <div><small>Одноразовый код</small><div className="sample-value otp"><span>{code.slice(0,3)+" "+code.slice(3)}</span>
      <button title="Скопировать код" aria-label="Скопировать код" onClick={()=>copy(code)}><Copy size={17}/></button>
    </div></div>
    {row&&date!==undefined&&<div><small>Подписка</small><a className="sample-value vault-renewal" href="#demo/pay"><span>{money(row.amount_minor)} · {shortDate(date)}</span><ArrowRight size={17}/></a></div>}
    {hint}
  </section>;
  if(panel==="phone") return <section className="sample-pane">
    <h3>Учебный номер</h3>
    <div className="sample-value"><Phone size={17}/><span>{phone}</span>
      <button onClick={()=>copy(phone)} title="Скопировать номер" aria-label="Скопировать номер"><Copy size={16}/></button></div>
    <p>Проверьте, как выглядит звонок или сообщение на отдельный номер для {label}.</p>
    <div className="sample-msg"><MessageSquare size={18}/><span><b>{label} · SMS</b>Ваш код подтверждения 614 208</span></div>
    {ring&&<div className="sample-msg" role="status"><Phone size={18}/><span><b>Входящий звонок</b>Тестовая запись · 00:14</span></div>}
    <button className="app-btn" onClick={()=>ringOnce(!ring)}>{ring?"Скрыть звонок":"Показать пробный звонок"}</button>
    {hint}
  </section>;
  return <section className="sample-pane">
    <h3>{preview?"Предпросмотр ссылки":"Поделиться маской"}</h3>
    {preview?<><div className="sample-value"><Link size={17}/><span>{label}</span></div>
      <dl className="sample-share">
       <dt>Адрес</dt><dd>{email}</dd>
       {site&&<><dt>Сайт</dt><dd>{card.site_host}</dd></>}
       {note&&<><dt>Заметка</dt><dd>{card.note||"Личные покупки"}</dd></>}
       <dt>Срок доступа</dt><dd>{ttl}</dd>
      </dl>
      <p>Так получатель увидит данные. В демо публичная ссылка не создаётся.</p>
      <button className="app-btn" onClick={()=>show(false)}>Изменить поля</button>
    </>:<>
      <p>Любой, у кого есть ссылка, увидит выбранные поля до окончания срока доступа.</p>
      <div className="sample-checks">
        <label><input type="checkbox" checked disabled readOnly/>Почтовый адрес<Check size={16}/></label>
        {card.site_host&&<label><input type="checkbox" checked={site} onChange={()=>change(!site)}/>Сайт</label>}
        <label><input type="checkbox" checked={note} onChange={()=>addNote(!note)}/>Заметка</label>
      </div>
      <div><small>Срок доступа</small><label className="sample-value">
        <select value={ttl} aria-label="Срок доступа" onChange={e=>expire(e.target.value)}>
          {["15 минут","1 час","1 день","7 дней"].map(t=><option key={t}>{t}</option>)}
        </select><ChevronDown size={16}/></label></div>
      <button className="app-btn dark" onClick={()=>show(true)}>Предпросмотр <ArrowRight size={17}/></button>
    </>}
    {hint}
  </section>
}
