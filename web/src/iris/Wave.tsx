import type { Identity } from "../data";
import { companyFor } from "../iris/parts";

const swatches:Record<string,string> = {
  "Яндекс":"sand",Ozon:"blue",VK:"mint",Avito:"mint",Telegram:"sky","Кинопоиск":"peach",
  Wildberries:"blush",Figma:"mint","hh.ru":"blush","Ламода":"sand","Додо Пицца":"peach",Okko:"lilac"
};
export function shade(c:Identity){
  const k=companyFor(c);
  return swatches[k]||["peach","blue","mint","sand","blush","lilac"][c.label.length%6]
}

export function Wave({index=0}:{index?:number}){
  return <svg className="ds-wave" viewBox="0 0 360 160" preserveAspectRatio="xMaxYMid slice" aria-hidden="true" fill="currentColor">
    {Array.from({length:3},(_,y)=>Array.from({length:8},(_,x)=>
      <circle key={x+8*y} cx={246+x*8} cy={70+y*8} r={1.96} opacity={x===(index+1)%8?1:.75}/>
    ))}
  </svg>
}
