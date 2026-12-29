import { useState, useEffect } from "react";
import { ArrowDown, ArrowRight, ArrowUpRight, ChevronDown, LayoutGrid, Menu, Plus, X } from "lucide-react";
import { Brand, Icon, type SymbolName } from "./parts";
import { Modal } from "../ui";
import type { Design } from "./appearance";
import { features, type Feature } from "./content";
import { usePopover } from "./usePopover";
import { offline } from "./navigation";
import { getFolder, type AccountDemo } from "../pult/demo";
import { Pad, KeySound } from "../pult/Pad";
import { useClicks, type Mode, type ControlProps } from "../pult/kit";
import { FocusPanel } from "../pult/Focus";
import { Tour, Catalogue, Questions, Footer, FeaturePage, Plans, Stories } from "../pult/Sections";

type Props={page:string;account:boolean;design:Design;create:(site:string)=>void;accountDemo:AccountDemo};
const links:[string,string,SymbolName][]=[
  ["Вопросы и ответы","help","CircleHelp"],["Подписки","stories","CreditCard"],
  ["На телефоне","platforms","Smartphone"],["Расширение","extension","Puzzle"],
  ["Импорт паролей","import","FileSpreadsheet"],["О Твине","about","LifeBuoy"],
  ["Приватность","privacy","ShieldCheck"]
];

function Header({shown,account,internal}:{shown:Feature[];account:boolean;internal:boolean}){
  const {panel,dialog,show,toggle}=usePopover();
  const [sticky,stuck]=useState(false);
  useEffect(()=>{
    const sync=()=>stuck(window.scrollY>32);
    sync();
    window.addEventListener("scroll",sync,{passive:true});
    const mq=matchMedia("(max-width: 930px)");
    const reset=()=>show("");
    mq.addEventListener("change",reset);
    return ()=>{window.removeEventListener("scroll",sync);mq.removeEventListener("change",reset)};
  },[show]);
  const mobile=dialog==="mobile";
  return <header className="pc-header" data-stuck={sticky||internal||!!dialog}>
    <div className="pc-frame pc-nav" ref={panel} onClick={e=>{if((e.target as Element).closest("a"))show("")}}>
      <Brand/>
      <nav className="pc-links" aria-label="Основное меню">
        <a href="#steps">Как работает</a>
        <button aria-expanded={dialog==="features"} onClick={()=>toggle("features")}>Возможности<ChevronDown size={16}/></button>
        <a href="#plans">Тарифы</a>
        <button aria-expanded={dialog==="help"} onClick={()=>toggle("help")}>Помощь<ChevronDown size={16}/></button>
      </nav>
      <div className="pc-nav-right">
        <a className="pc-nav-icon" href="#gallery" title="Все возможности" aria-label="Все возможности"><LayoutGrid size={21}/></a>
        <a className="pc-enter" href={offline?"#demo/home":account?"#app/home":"#login"}>{offline||account?"Кабинет":"Войти"}<ArrowUpRight size={17}/></a>
        <button className="pc-nav-icon pc-hamburger" aria-label={mobile?"Закрыть меню":"Открыть меню"} aria-expanded={mobile} onClick={()=>toggle("mobile")}>{mobile?<X size={25}/>:<Menu size={25}/>}</button>
      </div>
      {dialog&&<div className="pc-dropdown" data-panel={dialog}>
        {mobile&&<div className="pc-useful"><a href="#steps">Как работает</a><a href="#plans">Тарифы</a><a href="#demo/home">Открыть демо</a><a href="#gallery">Возможности</a><a href="#stories">Расходы</a><a href="#help">Помощь</a></div>}
        {(mobile||dialog==="features")&&<div>{shown.map(f=><a href={"#feature/"+f.key} key={f.key}><Icon name={f.symbol} size={20}/>{f.title}</a>)}
          {!mobile&&<a className="pc-strong" href="#gallery">Все функции <ArrowRight size={18}/></a>}</div>}
        {(mobile||dialog==="help")&&<div>{links.filter(([,route])=>!mobile||!(["help","stories"].includes(route)||shown.some(item=>item.key===route))).map(([label,route,icon])=><a href={"#"+route} key={route}><Icon name={icon} size={20}/>{label}</a>)}</div>}
      </div>}
    </div>
  </header>;
}
function PointerHint(){
  return <div className="pc-hint" aria-hidden="true">
    <span>Нажимайте на клавиши</span>
    <svg viewBox="0 0 78 38" fill="none" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 32C28 35 62 28 70 4M58 10Q66 7 70 3L74 17"/>
    </svg>
  </div>
}
function Hero({pad,create,scan}:{scan:boolean;pad:ControlProps;create:Props["create"]}){
  return <section className="pc-hero" aria-labelledby="pc-h1">
    <div className="pc-stage pc-frame">
      <div className="pc-intro">
        <h1 id="pc-h1">Все аккаунты.<br/>Один пульт.</h1>
        <p>Твин хранит пароли, находит коды в&nbsp;письмах и&nbsp;напоминает о&nbsp;продлении подписок.</p>
        <div className="pc-start">
          <a className="pc-button primary" href="#demo/home">Открыть демо <ArrowUpRight size={21}/></a>
          {scan?<a className="pc-button outline" href="#sample">Пример проверки <ArrowUpRight size={19}/></a>:
            <button className="pc-button outline" onClick={()=>create("")}>Добавить сайт <Plus size={19}/></button>}
        </div>
      </div>
      <div className="pc-desk"><Pad {...pad}/><PointerHint/></div>
      <div className="pc-baseline">
        <KeySound sounds={pad.sounds}/>
        <a className="pc-next" href="#steps" title="Как работает Твин" aria-label="К следующему разделу"><ArrowDown size={22}/></a>
      </div>
    </div>
  </section>
}

function StartSite({create,close}:{create:Props["create"];close:()=>void}){
  return <Modal title="Добавить сайт" onClose={close} className="pc-new-site">
    <form className="form" onSubmit={event=>{
      event.preventDefault();
      const value=String(new FormData(event.currentTarget).get("website")||"");
      close();
      create(value);
    }}>
      <label>Название или адрес сайта
        <input name="website" type="text" inputMode="url" maxLength={70} spellCheck={false}
          autoComplete="off" autoCapitalize="off" placeholder="Например, kinopoisk.ru" autoFocus/>
      </label>
      <p>{offline?"Для примера введите название вымышленного сервиса. Карточка останется в этой вкладке.":"После входа вы сможете проверить название, создать почтовую маску и сохранить пароль."}</p>
      <button type="submit" className="pc-full">Продолжить <ArrowUpRight size={19}/></button>
      {!offline&&<a href="#demo/home" className="pc-small-link">Попробовать в демо <ArrowRight size={17}/></a>}
    </form>
  </Modal>;
}

export function Site({page,account,design,create,accountDemo}:Props){
  const [mode,choose]=useState<Mode>(1);
  const [expanded,show]=useState(false);
  const [adding,add]=useState(false);
  const start=()=>account?create(""):add(true);
  const sounds=useClicks();
  const f=getFolder(accountDemo);
  const item=page.startsWith("feature/")?features.find(feature=>feature.key===page.split("/")[1]):undefined;
  const plans=page==="plans";
  const main=!item&&!plans;
  const pad:ControlProps={mode,choose,inspect:n=>{choose(n);show(true)},sounds,f};
  return <div id="pult">
    <Header shown={design.shown} internal={!main} account={account}/>
    <main>
      {main?<><Hero pad={pad} scan={design.prefs.scan} create={start}/>
        <Tour pad={pad} create={start}/>
        <Catalogue shown={design.shown}/>
        <Stories pad={pad} space={accountDemo.space}/>
        <Questions/>
      </>:plans?<Plans/>:item?<FeaturePage item={item} pad={pad}/>:null}
    </main>
    <Footer create={start}/>
    {adding&&<StartSite create={create} close={()=>add(false)}/>}
    {expanded&&<FocusPanel pad={pad} close={()=>show(false)}/>}
  </div>;
}
