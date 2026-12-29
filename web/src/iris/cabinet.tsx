import { useEffect, useRef, type ReactNode } from "react";
import { PanelsTopLeft } from "lucide-react";
import { ChevronDown, ChevronRight, Crown, House, Inbox, Menu, Plus, Search, Settings, SquarePen, X } from "lucide-react";
import { usePopover } from "../iris/usePopover";
import type { Design } from "./appearance";
import { Brand, Icon, type SymbolName } from "./parts";
import { offline, isMail, isSettings, isCards, pages, type Page, type Popup } from "./navigation";

type Props = {
  page: Page;
  demo: boolean;
  design: Design;
  query: string;
  search: (value: string) => void;
  popup: (name: Popup) => void;
  unread: number;
  children: ReactNode;
  phoneLab: boolean;
  quota: { used:number;limit:number };
  plan:string;
  email:string;
};
type Item = [Page, SymbolName];
const masks:Item[]=[["cards","Grid2X2"],["fav","Bookmark"],["ignored","UserRoundX"],["trash","Trash2"]];
const tools:Item[]=[["settings","Settings"],["security","ShieldCheck"],["data","FileSpreadsheet"],["plans","CreditCard"]];

export function Cabinet({page,demo,design,query,search,popup,unread,children,phoneLab,quota,plan,email}:Props){
  const {prefs,enabled}=design;
  const {panel,dialog,show,toggle}=usePopover();
  const content=useRef<HTMLElement>(null);
  const prefix=demo?"#demo/":"#app/";
  const mail=isMail(page)||(!demo&&(page==="sms"||page==="calls"));
  const incoming:Item[]=[["inbox","Inbox"],["mail","Mail"]];
  if(enabled("phone")||phoneLab)incoming.push(["sms","MessageSquare"],["calls","Phone"]);
  const extras:Item[]=[["scan","ChartNoAxesCombined"]];
  if(!demo) extras.push(["parking","CarFront"]);
  if(prefs.advanced&&enabled("monitor")) extras.push(["watch","UserRoundSearch"]);
  if(prefs.advanced&&enabled("pay")) extras.push(["pay","CreditCard"]);
  const more=!!dialog;
  const inMessages=mail||page==="sms"||page==="calls";
  const shelf=isCards(page)?masks:inMessages?incoming:[];
  useEffect(()=>{
    show("");
    content.current?.scrollTo(0,0);
  },[page,show]);
  const start=(p:Popup)=>{show("");popup(p)};
  const leave=()=>show("");
  const primary=(p:Page,label:string,sel:boolean,icon:ReactNode)=>
    <a key={p} href={prefix+p} aria-current={sel?"page":undefined} onClick={leave}>
      {icon}<span>{label}</span>{p==="inbox"&&unread>0&&<sup>{unread}</sup>}
    </a>;
  function group(label:string,list:Item[]){
    return <section><h3>{label}</h3>{list.map(([p,symbol])=>
      <a href={prefix+p} onClick={leave} key={p} aria-label={pages[p]} aria-current={p===page?"page":undefined}><Icon name={symbol} size={17}/>{pages[p]}</a>)}</section>;
  }
  return <div ref={panel} className={"cabinet ds-user"+(shelf.length?" ds-with-filter":"")}>
    <header className="app-header ds-header">
      <div className="ds-app-width">
        <Brand/>
        <nav className="ds-tabs" aria-label="Кабинет">
          {primary("home","Обзор",page==="home",<House size={18}/>)}
          {primary("cards","Сайты",isCards(page),<PanelsTopLeft size={20}/>)}
          {primary("inbox","Входящие",inMessages,<Inbox size={18}/>)}
          <button aria-expanded={more} onClick={()=>toggle("more")} className={page!=="home"&&!shelf.length?"is-here":""}>Ещё <ChevronDown size={16}/></button>
        </nav>
        <div className="ds-utilities">
          {demo&&<a href={offline?"#about":"#login"} className="ds-demo-login">{offline?"О демо":"Демо · Войти"}</a>}
          <button aria-label="Поиск по кабинету" title="Поиск по кабинету · Ctrl+K" onClick={()=>start("search")}><Search size={20}/></button>
          <button aria-label="Написать" title="Написать письмо" onClick={()=>start("compose")}><SquarePen size={19}/></button>
          {!demo&&<a href="#app/parking" aria-label="Парковка" title="Парковка" className="ds-tool-wide" onClick={leave}>
            <Icon name="CarFront" size={20}/>
          </a>}
          <button className="ds-me" onClick={()=>start("account")} aria-label={demo?"Демо-профиль":"Профиль и настройки"} title="Профиль и настройки">
             <span className={demo?"ds-example":undefined}>{demo?<><span className="ds-initial">М</span><b>Демо</b></>:(email[0]||"Т").toUpperCase()}</span><ChevronDown size={15}/>
          </button>
          <button className="ds-mobile-menu" onClick={()=>toggle("more")} aria-label={more?"Закрыть меню":"Открыть меню"} aria-expanded={more}>{more?<X size={21}/>:<Menu size={21}/>}</button>
        </div>
      </div>
    </header>
    {more&&<>
      <button className="ds-under" aria-label="Скрыть меню" onClick={leave}/>
      <div className="ds-door ds-popup" onClick={(e)=>{if(e.target instanceof Element && e.target.closest("a"))leave()}}>
        <div className="ds-door-groups">
          {group("Сайты",masks)}{group("Связь",incoming)}
          {group("Инструменты",extras)}{group("Профиль",tools)}
        </div>
        <a className="ds-limit" href={prefix+"plans"}><Crown size={18}/><strong>Твин {plan}</strong><span>{quota.used} из {quota.limit} адресов</span><ChevronRight size={17}/></a>
        <div className="ds-menu-tail">
          {demo&&!offline&&<a href="#login">Войти</a>}<a href="#site">На сайт ↗</a></div>
      </div>
    </>}
    {shelf.length>0&&<div className="ds-ribbon">
      <div className="ds-app-width">
        <nav aria-label={isCards(page)?"Разделы сайтов":"Виды сообщений"}>{shelf.map(([p,s])=><a key={p} href={prefix+p} aria-label={pages[p]} aria-current={p===page?"page":undefined}><Icon name={s} size={16}/>{p==="inbox"||p==="cards"?"Все":pages[p]}</a>)}</nav>
        <label><Search size={17}/><input type="search" autoComplete="off" aria-label={inMessages?"Поиск по сообщениям":"Найти маску или сайт"} id="search"
          placeholder={inMessages?"Поиск по сообщениям":"Найти маску или сайт"} value={query} onChange={(e)=>search(e.target.value)}
          maxLength={320} onKeyDown={(e)=>{if(e.key==="Escape")search("")}}/><kbd>/</kbd></label>
      </div>
    </div>}
    <main ref={content} className={"app-content"+(mail?" mailroom":"")} id="content" data-page={page} inert={more}>{children}</main>
    <nav className="ds-nav-bottom" aria-label="Быстрые действия" inert={more}>
      {primary("home","Обзор",page==="home",<House size={21}/>)}
      {primary("cards","Сайты",isCards(page),<PanelsTopLeft size={23}/>)}
      <button onClick={()=>start("new")} aria-label="Добавить сайт"><Plus size={23}/></button>
      {primary("inbox","Входящие",inMessages,<Inbox size={21}/>)}
      {primary("settings","Настройки",isSettings(page),<Settings size={21}/>)}
    </nav>
  </div>;
}
