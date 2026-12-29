import { useEffect, useRef, useState, type PointerEvent, type CSSProperties } from "react";
import { CornerDownLeft, Volume2, VolumeX } from "lucide-react";
import { Word } from "../iris/parts";
import { Display } from "./Screen";
import { pads, readout, type ControlProps, type Clicks, type Mode } from "./kit";

function Cable(){
  const curve="M 28 146 C28 83 21 41 98 40 C199 39 163 186 294 185 C417 184 417 29 591 32 C725 34 773 210 1020 152 L1400 122";
  return <div className="pc-cable" aria-hidden="true">
    <svg viewBox="0 0 1400 300" preserveAspectRatio="none" fill="none" strokeLinecap="round">
      <g className="pc-sleeve-loop">
        <path d={curve} stroke="#171617" strokeWidth="17.4"/>
        <path d={curve} transform="translate(-.38 -1.6)" stroke="#242324" strokeWidth="14.8"/>
        <path d={curve} transform="translate(-.6 -2.7)" stroke="#313033" strokeWidth="11.6"/>
        <path d={curve} transform="translate(-.4 -3.1)" stroke="#39373a" strokeWidth="8.7"/>
        <path d={curve} transform="translate(-.1 -3.7)" stroke="#484649" strokeWidth="5.0"/>
        <path d={curve} transform="translate(-.4 -4.1)" stroke="#706e6b" opacity=".62" strokeWidth="2"/>
        <path d={curve} transform="translate(-.35 -7)" stroke="#88807e" opacity=".58" strokeWidth=".75"/>
        <path d={curve} stroke="#0a0a0a" opacity=".27" strokeWidth="16.5" strokeLinecap="butt" strokeDasharray=".6 1.8"/>
      </g>
    </svg>
    <div className="pc-plug"><i/><b/><span/></div>
  </div>;
}
function Wheel({f,sounds}:Pick<ControlProps,"f"|"sounds">){
  const gesture=useRef<{id:number;start:number;steps:number;didMove:boolean}|null>(null);
  const [spin,setSpin]=useState(f.active*120);
  const [hold,grip]=useState(false);
  const current=useRef(f.active);
  useEffect(()=>{
    if(current.current===f.active)return;
    const distance=(f.active-current.current+4)%3-1;
    current.current=f.active;setSpin(prev=>prev+distance*120);
  },[f.active]);
  const step=(direction:number)=>{
    const dest=(current.current+direction+f.services.length*10)%f.services.length;
    current.current=dest;
    f.select(dest);setSpin(prev=>prev+direction*120);sounds.strike("dial");
  };
  function drag(e:PointerEvent<HTMLButtonElement>){
    if(!e.isPrimary||e.button!==0)return;
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current={id:e.pointerId,start:e.clientX-e.clientY,steps:0,didMove:false};grip(true);
  }
  function move(e:PointerEvent<HTMLButtonElement>){
    const from=gesture.current;
    if(!from||e.pointerId!==from.id)return;
    const dx=e.clientX-e.clientY-from.start;
    const n=Math.trunc(dx/Math.max(26,e.currentTarget.clientWidth*.34));
    if(n===from.steps)return;
    step(n-from.steps);from.steps=n;from.didMove=true;
  }
  return <div className="pc-wheel">
    <div className="pc-index" aria-hidden="true">{Array.from({length:25},(_,i)=><i key={i} style={{transform:"rotate("+(i-12)*10+"deg)"}}/>)}</div>
    <button className="pc-dial" aria-label="Переключить сайт" aria-description="Перетащите регулятор или нажмите, чтобы выбрать другой сайт"
      title="Сменить сайт · нажмите или поверните" style={{"--turn":spin+"deg"} as CSSProperties}
      data-hold={hold} onPointerDown={drag} onPointerMove={move}
      onPointerUp={()=>grip(false)} onPointerCancel={()=>{grip(false);gesture.current=null}}
      onClick={e=>{if(!e.detail||!gesture.current?.didMove)step(1);gesture.current=null}}
      onKeyDown={e=>{if(["ArrowUp","ArrowRight","ArrowDown","ArrowLeft"].includes(e.key)){
        e.preventDefault();e.stopPropagation();step(e.key==="ArrowUp"||e.key==="ArrowRight"?1:-1);
      }}}>
      <span className="pc-dial-side"><span className="pc-dial-head"><i/></span></span>
    </button>
    <span className="pc-wheel-label" aria-hidden="true">САЙТ</span>
  </div>;
}
function CodeMark(){
  return <svg viewBox="0 0 32 32" width={32} height={32} aria-hidden="true" fill="currentColor">
    {[6,16,26].flatMap(x=>[6,16,26].map(y=><circle key={x+":"+y} cx={x} cy={y} r={2.75}/>))}
  </svg>
}

type PadKeyProps={index:number;current:Mode;activate:(index:number)=>void;down:boolean;site:string};
function PadKey({index,current,activate,down,site}:PadKeyProps){
  const action=index===5;
  const spec=pads[index];
  const Glyph=action?CornerDownLeft:index===1?CodeMark:spec.glyph;
  const label=action?"Открыть":spec.title;
  const hint=action?"Открыть · "+pads[current].title+" · "+site:label;
  return <button className="pc-key" data-key={index} data-down={down||undefined}
    aria-label={hint} aria-pressed={action?undefined:index===current}
    aria-keyshortcuts={action?"Enter":""+(index+1)}
    aria-haspopup={action?"dialog":undefined}
    title={action?hint:label+" · "+(index+1)}
    onClick={()=>activate(index)}>
    <span className="pc-key-bed">
      <span className="pc-key-wall"><span className="pc-key-cap">
        <span className="pc-key-no">{action?"↵":index+1}</span>
        {!action&&<i className="pc-led"/>}
        <Glyph strokeWidth={2.1}/>
        <span className="pc-legend">{label}</span>
      </span></span>
    </span>
  </button>
}

export function Pad(props:ControlProps){
  const {f,mode,sounds,choose,inspect}=props;
  const host=useRef<HTMLDivElement>(null);
  const [down,press]=useState<number|null>(null);
  const timer=useRef<ReturnType<typeof setTimeout>|undefined>(undefined);
  function activate(n:number,selectOnly=false){
    clearTimeout(timer.current);
    press(n);
    timer.current=setTimeout(()=>press(null),140);
    sounds.strike(n===5?"open":"tap");
    if(n===5||(!selectOnly&&n===mode))inspect(mode);
    else choose(n as Mode);
  }
  useEffect(()=>()=>{clearTimeout(timer.current)},[]);
  useEffect(()=>{
    function keys(e:KeyboardEvent){
      if(e.defaultPrevented||e.metaKey||e.ctrlKey||e.altKey||e.repeat||e.shiftKey||document.querySelector("dialog[open]"))return;
      const target=e.target as HTMLElement|null;
      if(target?.closest("input,textarea,select,[contenteditable=true]")||document.querySelector(".pc-dropdown"))return;
      const rect=host.current?.getBoundingClientRect();
      if(!rect||rect.bottom<120||rect.top>=window.innerHeight-35)return;
      if(/^[1-5]$/.test(e.key)){
        const n=Number(e.key)-1;
        e.preventDefault();activate(n,true);
        host.current?.querySelectorAll<HTMLButtonElement>(".pc-key")[n].focus({preventScroll:true});
      }else if(e.key==="Enter"&&!target?.closest("button,a,summary,[role=button]")){
        e.preventDefault();activate(5);
      }
    }
    document.addEventListener("keydown",keys);
    return ()=>document.removeEventListener("keydown",keys);
  });
  return <div ref={host} className="pc-machine" role="group" aria-label="Интерактивный пульт Твина">
    <div className="pc-rotated">
      <Cable/>
      <div className="pc-base"><div className="pc-side"><i/><b/></div></div>
      <div className="pc-top">
        <div className="pc-branding" aria-hidden="true">
          <Word/><span className="pc-stamp">T–01</span>
          <div className="pc-grille">{Array.from({length:21},(_,i)=><i key={i}/>)}</div>
          <span className="pc-indicator"/>
        </div>
        <div className="pc-board"><Display {...props}/><Wheel f={f} sounds={sounds}/></div>
        <div className="pc-keys">
          {[0,1,2,3,4,5].map(i=><PadKey key={i} index={i} current={mode} activate={activate} down={down===i} site={f.label}/>)}
        </div>
      </div>
    </div>
    <span className="pc-sr" role="status">{f.label}, {pads[mode].title}. {readout(f,mode).description}</span>
  </div>
}

export function KeySound({sounds}:{sounds:Clicks}){
  return (
    <button className="pc-sonic" aria-label="Звук клавиш" aria-pressed={sounds.sound} onClick={sounds.toggle}>
      {sounds.sound?<Volume2 size={20}/>:<VolumeX size={20}/>}<span>Звук клавиш</span>
      <i aria-hidden="true"/>
    </button>
  );
}
