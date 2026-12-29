import { useEffect, useRef, useState } from "react";
import { AtSign, CreditCard, Grid2X2, KeyRound, ShieldCheck } from "lucide-react";
import type { Folder } from "./demo";

export const pads = [
  { title:"Пароли", glyph:KeyRound, view:"Данные для входа", more:"Открыть карточку", url:"demo/cards/vault-" },
  { title:"Коды", glyph:Grid2X2, view:"Код для входа", more:"Открыть письмо", url:"demo/inbox/intro-" },
  { title:"Маски", glyph:AtSign, view:"Почтовая маска", more:"Настроить маску", url:"demo/cards/mail-" },
  { title:"Подписки", glyph:CreditCard, view:"Продление подписки", more:"Календарь подписок", url:"demo/pay" },
  { title:"Защита", glyph:ShieldCheck, view:"Проверка паролей", more:"Смотреть отчёт", url:"demo/watch" }
] as const;
export type Mode=0|1|2|3|4;
export const modes:Mode[]=[0,1,2,3,4];

export function readout(f:Folder,mode:Mode){
  if(!f.available)return {label:"Карточка",value:"В корзине",description:"Откройте корзину в демо-кабинете"};
  switch(mode){
    case 0:return {label:"Пароль",value:"******",description:"Пароль скрыт"};
    case 1:return {label:"Код входа",value:f.code.slice(0,3)+" "+f.code.slice(3),description:"Код для входа "+f.code.split("").join(" ")};
    case 2:return {label:f.enabled?"Маска":"Пауза",value:f.email.split("@")[0].slice(0,10),description:f.email+(f.enabled?"":" · на паузе")};
    case 3:return {label:f.when,value:f.amount.replace(/\s+/gu," "),description:"Подписка "+f.amount+" · "+f.when};
    case 4:return {label:"Пароли",value:f.repeated?"Повтор":"В норме",description:f.repeated?"Пароль повторяется":"Нет повторов"};
  }
}
export function useClicks(){
  const [sound,set]=useState(false);
  const buffer=useRef<AudioBuffer|null>(null);
  const audio=useRef<AudioContext|null>(null);
  useEffect(()=>()=>{audio.current?.close().catch(()=>{});audio.current=null},[]);
  const strike=(kind:"tap"|"dial"|"open"="tap",force=false)=>{
    if(!sound&&!force)return;
    try{
      const ctx=audio.current??(audio.current=new AudioContext());
      if(ctx.state==="suspended")ctx.resume().catch(()=>set(false));
      const t=ctx.currentTime;
      const duration=kind==="dial"?.035:.075;
      if(!buffer.current){
        const buf=ctx.createBuffer(1,Math.floor(.12*ctx.sampleRate),ctx.sampleRate);
        const pcm=buf.getChannelData(0);
        for(let i=0;i<pcm.length;i++)pcm[i]=Math.random()*2-1;
        buffer.current=buf;
      }
      function knock(delay:number,frequency:number,vol:number){
        const at=t+delay;
        const hiss=ctx.createBufferSource(),filter=ctx.createBiquadFilter(),env=ctx.createGain();
        hiss.buffer=buffer.current;
        filter.type="bandpass";filter.frequency.value=frequency;
        filter.Q.value=1.35;
        env.gain.setValueAtTime(vol,at);env.gain.exponentialRampToValueAtTime(.0001,at+duration*.65);
        hiss.connect(filter);filter.connect(env);env.connect(ctx.destination);
        hiss.start(at);hiss.stop(at+duration);
      }
      knock(0,kind==="dial"?2800:1740,.29);
      if(kind!=="dial")knock(.041,2450,.085);
      const note=ctx.createOscillator(),gain=ctx.createGain();
      note.frequency.setValueAtTime(kind==="open"?294:kind==="dial"?428:346,t);
      note.frequency.exponentialRampToValueAtTime(116,t+duration*.58);
      gain.gain.setValueAtTime(.069,t);gain.gain.exponentialRampToValueAtTime(.0001,t+duration*.85);
      note.connect(gain);gain.connect(ctx.destination);note.start(t);note.stop(t+duration);
    }catch{set(false)}
  };
  return {sound,strike,toggle:()=>{set(!sound);if(!sound)strike("tap",true)}};
}
export type Clicks=ReturnType<typeof useClicks>;
export type ControlProps={f:Folder;mode:Mode;choose:(mode:Mode)=>void;inspect:(mode:Mode)=>void;sounds:Clicks};
