import type { Dispatch, SetStateAction } from "react";
import type { Identity, Message, Space } from "../data";
import { money, nextDue } from "../iris/schedule";

export const examples = [
  {id:4,name:"Кинопоиск",domain:"kinopoisk.ru",mask:"film.62",code:"629184"},
  {id:0,name:"Яндекс",domain:"yandex.ru",mask:"taxi.34",code:"402763"},
  {id:11,name:"Okko",domain:"okko.tv",mask:"show.111",code:"851329"},
];

export function exampleLetters(now:number): Message[] {
  return examples.map((row,index)=>({
    id:"intro"+row.id, identity_id:"c"+row.id, conversation_id:"intro"+row.id,
    subject:"Код для входа", sender:"id@"+row.domain.split(".")[0]+".test",
    body_text:"Код для входа — "+row.code+". Введите его на странице входа в аккаунт «"+row.name+"».",
    created_at:now-[52,3500,43200][index],read:index!==0,direction:"inbound",state:"received"
  }));
}

// A fixed set of fictional examples is enough to demonstrate duplicate detection.
const secrets=["Демо-Lime.27","Демо-Tea.83","Демо-Snow.49","Демо-Fox.37","Демо-Rose.56","Демо-Pine.62","Демо-June.18","Демо-Star.30","Демо-Rain.71"];
export function sampleSecret(item?:Identity) {
  const idx=examples.findIndex(s=>"c"+s.id===item?.id);
  if(idx<0) return "Только пример";
  const revision=item?.sampleRevision||0;
  if(!revision) return secrets[idx===2?1:0];
  return secrets[2+idx*2+((revision-1)%2)];
}
export function otherMatch(item:Identity|undefined,space:Space){
  return item&&space.identities.find(x=>x.id!==item.id && examples.some(ex=>x.id==="c"+ex.id) && sampleSecret(x)===sampleSecret(item));
}

export type AccountDemo = {
  space: Space;
  update: Dispatch<SetStateAction<Space>>;
  current: number;
  select: (index:number)=>void;
  inTrash: (entry:Identity)=>boolean;
};
export function shortDate(day:number){
  return new Date(day*86400000).toLocaleDateString("ru-RU",{day:"numeric",month:"long",timeZone:"UTC"});
}
export function getFolder({space,update,current,select,inTrash}:AccountDemo){
  const services=examples.map(item=>{
    const ref="c"+item.id;
    const c=space.identities.find(a=>a.id===ref);
    return {...item,ref,c,label:c?.label||item.name};
  });
  const active=services[current]?current:0;
  const selected=services[active];
  const {id,ref,c,label,mask,code,domain}=selected;
  const row=space.reminders?.find(r=>r.identity_id===ref && r.active) || space.reminders?.find(r=>r.identity_id===ref);
  const due=row&&nextDue(row);
  const when=due===undefined?(row?(row.active?"Завершена":"На паузе"):"Нет подписки"):shortDate(due);
  const noticeOn=row&&due!==undefined?shortDate(due-row.notice_days):undefined;
  const amount=row?money(row.amount_minor):"—";
  const email=c?.email_alias.address||mask+"@twin.example";
  const available=!!c && !inTrash(c) && ["active","disabled"].includes(c.email_alias.state);
  const enabled=available && c.email_alias.state==="active";
  const letter=space.messages.find(m=>m.id==="intro"+id);
  const repeated=otherMatch(c,space);
  const secret=sampleSecret(c);
  function toggle(){
    if(!available)return;
    update(prev=>({...prev,identities:prev.identities.map(item=>item.id!==ref?item:{
      ...item,version:item.version+1,
      email_alias:{...item.email_alias,state:item.email_alias.state==="active"?"disabled":"active"}
    })}));
  }
  function changeSample(){
    if(!available)return;
    update(prev=>({...prev,identities:prev.identities.map(item=>item.id===ref?
      {...item,sampleRevision:(item.sampleRevision||0)+1}:item)}));
  }
  function notice(days:number){
    if(!available||!row)return;
    update(prev=>({...prev,reminders:prev.reminders?.map(r=>r.id!==row.id?r:
      {...r,notice_days:days,version:r.version+1})}));
  }
  function markRead(){
    if(!available||!letter||letter.read)return;
    update(prev=>({...prev,messages:prev.messages.map(m=>m.id===letter.id?{...m,read:true}:m)}));
  }
  return {
    active,services,id,ref,label,domain:c?.site_host||domain,enabled,available,row,
    amount,when,noticeOn,email,secret,repeated,letter,code,changeSample,notice,markRead,
    toggle,select,
  };
}
export type Folder=ReturnType<typeof getFolder>;
