import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, Check, ChevronLeft, ChevronRight, Copy, Eye, EyeOff, RefreshCw, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { Modal } from "../ui";
import { ServiceLogo } from "../iris/parts";
import type { Folder } from "./demo";
import { modes, pads, type ControlProps, type Mode } from "./kit";

function CopyField({text,label,code=false}:{text:string;label:string;code?:boolean}){
  const [msg,set]=useState("");
  const ref=useRef<HTMLSpanElement>(null);
  useEffect(()=>{
    if(!msg)return;
    const t=setTimeout(()=>set(""),1850);
    return ()=>clearTimeout(t);
  },[msg]);
  return <div className="pc-copy-field">
    <button className={code?"pc-data pc-token":"pc-data"} aria-label={label} onClick={async()=>{
      try{await navigator.clipboard.writeText(text);set("Скопировано")}
      catch{if(ref.current)window.getSelection()?.selectAllChildren(ref.current);set("Скопируйте выделенный текст")}
    }}>
      <span ref={ref}>{code?text.slice(0,3)+" "+text.slice(3):text}</span>
      {msg==="Скопировано"?<Check size={19}/>:<Copy size={18}/>}
    </button>
    {!!msg&&<span className="pc-toast" role="status">{msg}</span>}
  </div>
}
function Login({f}:{f:Folder}){
  const [visible,reveal]=useState(false);
  return <>
    <small>Логин</small><CopyField text={f.email} label="Скопировать логин"/>
    <small>Пример пароля</small>
    <div className="pc-data">
      <span className="pc-secret">{visible?f.secret:"••••••••••••"}</span>
      <button className="pc-icon-act" aria-label={visible?"Скрыть пароль":"Показать пароль"} aria-pressed={visible} onClick={()=>reveal(!visible)}>{visible?<EyeOff size={19}/>:<Eye size={19}/>}</button>
      <button className="pc-icon-act" aria-label="Сменить пример пароля" title="Сменить пример пароля" onClick={()=>{f.changeSample();reveal(true)}}><RefreshCw size={17}/></button>
    </div>
    <p role="status">{f.repeated?"Этот пароль сохранён и для сайта «"+f.repeated.label+"». Нажмите на круглые стрелки, чтобы задать новый.":"У этого сайта отдельный пароль. Все данные в примере вымышлены."}</p>
  </>;
}
function Protection({f}:{f:Folder}){
  return <>
    <div className="pc-assessment" data-repeat={!!f.repeated} role="status">
      {f.repeated?<ShieldAlert size={28}/>:<ShieldCheck size={28}/>}
      <span>{f.repeated?"Пароль повторяется":"Повторов нет"}</span>
    </div>
    <p>{f.repeated?"Ещё один аккаунт с таким паролем найден на сайте «"+f.repeated.label+"». В демо можно сменить пароль и проверить результат.":"Среди трёх тестовых сайтов нет других аккаунтов с таким же паролем."}</p>
    {f.repeated&&<button className="pc-alt" onClick={f.changeSample}><RefreshCw size={17}/> Сменить пример пароля</button>}
  </>;
}
function Subscription({f}:{f:Folder}){
  const row=f.row;
  return <>
    <div className="pc-invoice">
      <div><small>Следующий платёж</small><b>{f.when}</b></div>
      <strong>{f.amount}</strong>
    </div>
    {row?.active&&f.noticeOn?<><label className="pc-option-line">Напомнить
      <select aria-label="Когда напомнить" value={row.notice_days} onChange={e=>f.notice(Number(e.target.value))}>
        {[...new Set([0,1,2,3,7,row.notice_days])].sort((a,b)=>a-b).map(n=><option key={n} value={n}>{n===0?"В день платежа":n===1?"За день":"За "+n+(n%10===1&&n!==11?" день":n%10>=2&&n%10<=4&&!(n>11&&n<15)?" дня":" дней")}</option>)}
      </select>
    </label><p role="status">Напоминание на {f.noticeOn}. Платёж показан для примера. Твин не списывает деньги.</p></>:<p>В календаре можно добавить новую запись или включить приостановленную подписку.</p>}
  </>;
}
function Mask({f}:{f:Folder}){
  return <>
    <small>Адрес для сайта {f.label}</small>
    <CopyField label="Скопировать маску" text={f.email}/>
    <div className="pc-option-line">Принимать письма
      <button className="pc-switch" role="switch" aria-checked={f.enabled} aria-label="Принимать письма" onClick={f.toggle}><i/></button>
    </div>
    <p role="status">{f.enabled?"Письма приходят в Твин. Сайт видит только этот адрес.":"Новые письма на паузе. Старые письма и пароль остались в карточке сайта."}</p>
  </>;
}
export function Detail({f,mode}:{f:Folder;mode:Mode}){
  if(!f.available)return <div className="pc-detail"><p>Сайт удалён из демо. Выберите другой или верните карточку из корзины.</p></div>;
  return <div className="pc-detail" key={f.id+"-"+mode}>
    {mode===0?<Login f={f}/>:mode===1?<><small>Код из письма</small><CopyField code label="Скопировать код входа" text={f.code}/>
      <p>Письмо пришло на <b>{f.email}</b>. Нажмите на шесть цифр, чтобы скопировать тестовый код.</p>
    </>:mode===2?<Mask f={f}/>:mode===3?<Subscription f={f}/>:<Protection f={f}/>}
  </div>
}
export function destination(f:Folder,n:Mode){
  if(!f.available)return "#demo/trash";
  return "#"+pads[n].url+(n<3?f.id:"");
}
export function Service({pad}:{pad:ControlProps}){
  const {f,sounds}=pad;
  const change=(n:number)=>{sounds.strike("dial");f.select((f.active+n+3)%3)};
  return <div className="pc-identity">
    <ServiceLogo name={f.services[f.active].name}/>
    <div><b className="ell">{f.label}</b><small className="ell">{f.domain}</small></div>
    <button aria-label="Предыдущий сайт" onClick={()=>change(-1)}><ChevronLeft size={18}/></button>
    <button aria-label="Следующий сайт" onClick={()=>change(1)}><ChevronRight size={18}/></button>
  </div>
}

export function FocusPanel({pad,close}:{pad:ControlProps;close:()=>void}){
  const {f,mode,choose,sounds}=pad;
  const selected=pads[mode];
  const row=useRef<HTMLDivElement>(null);
  useEffect(()=>{if(mode===1&&f.available)f.markRead()},[mode,f.id]);
  return <Modal title={selected.view+" · "+f.label} onClose={close} className="pc-modal" custom>
    <div className="pc-modal-bar"><span>Демо</span><button aria-label="Закрыть" onClick={close}><X size={21}/></button></div>
    <Service pad={pad}/>
    <div className="pc-tabstrip" role="group" aria-label="Функции" ref={row} onKeyDown={e=>{
      if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
      e.preventDefault();const n=(mode+(e.key==="ArrowLeft"?4:1))%5;
      choose(n as Mode);sounds.strike("tap");
      row.current?.querySelectorAll<HTMLButtonElement>("button")[n].focus({preventScroll:true});
    }}>
      {modes.map(n=><button key={n} onClick={()=>{choose(n);sounds.strike("tap")}} aria-pressed={mode===n}>{pads[n].title}</button>)}
    </div>
    <div className="pc-modal-content">
      <h2>{selected.view}</h2>
      <Detail f={f} mode={mode}/>
    </div>
    <a className="pc-full" href={destination(f,mode)}>{f.available?selected.more:"Открыть корзину"}{f.available?<ArrowUpRight size={19}/>:<ArrowRight size={18}/>}</a>
  </Modal>
}
