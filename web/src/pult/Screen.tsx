import { ArrowUpRight } from "lucide-react";
import { readout, type ControlProps } from "./kit";

// Each character is a seven-row, five-column LED cell. Spaces have a shorter advance.
const glyph:Record<string,number[]> = {
  "0":[14,17,19,21,25,17,14], "1":[4,12,4,4,4,4,14], "2":[14,17,1,2,4,8,31],
  "3":[30,1,1,14,1,1,30], "4":[2,6,10,18,31,2,2], "5":[31,16,16,30,1,1,30],
  "6":[14,16,16,30,17,17,14], "7":[31,1,2,4,8,8,8], "8":[14,17,17,14,17,17,14], "9":[14,17,17,15,1,1,14],
  "*":[0,4,21,14,21,4,0], "₽":[30,17,17,30,16,30,16], "—":[0,0,0,31,0,0,0],
  ".":[0,0,0,0,0,6,6], ",":[0,0,0,0,0,4,8], "-":[0,0,0,14,0,0,0],
  "a":[0,0,14,1,15,17,15],"f":[3,4,4,14,4,4,4],"h":[16,16,30,17,17,17,17],
  "i":[4,0,12,4,4,4,14],"l":[12,4,4,4,4,4,14],"m":[0,0,26,21,21,21,21],
  "o":[0,0,14,17,17,17,14],"s":[0,0,15,16,14,1,30],"t":[4,4,31,4,4,4,3],
  "w":[0,0,17,17,21,21,10],"x":[0,0,17,10,4,10,17],
  "П":[31,17,17,17,17,17,17],"о":[0,0,14,17,17,17,14],"в":[0,0,30,17,30,17,30],
  "т":[0,0,31,4,4,4,4],"р":[0,0,30,17,30,16,16],"В":[30,17,17,30,17,17,30],
  "н":[0,0,17,17,31,17,17],"м":[0,0,17,27,21,17,17],"е":[0,0,14,17,31,16,14],
  "к":[0,0,17,18,28,18,17],"з":[0,0,30,1,14,1,30],"и":[0,0,17,19,21,25,17],
};
export function Matrix({value}:{value:string}){
  let x=0;
  let path="";
  for(const c of value){
    if(c===" "){x+=2.15;continue}
    const rows=glyph[c];
    if(!rows)return <span className="pc-ascii">{value}</span>;
    rows.forEach((bits,y)=>{
      for(let j=0;j<5;j++)if(bits & (16>>j)){
        const cx=(x+j+.5).toFixed(2);
        path+="M"+cx+" "+(y+.1)+"a.4 .4 0 1 0 0 .8a.4 .4 0 1 0 0 -.8Z";
      }
    });
    x+=6.22;
  }
  return <svg viewBox={"0 0 "+(x-1.22)+" 7"} aria-hidden="true" className="pc-matrix" preserveAspectRatio="xMinYMid meet"><path d={path} fill="currentColor"/></svg>;
}
export function Display({f,mode,inspect,sounds}:ControlProps){
  const read=readout(f,mode);
  return <button className="pc-screen" onClick={()=>{sounds.strike("open");inspect(mode)}} title="Открыть подробности"
    aria-haspopup="dialog" aria-label={f.label+" · "+read.description+". Открыть подробности"}>
    <span className="pc-glass" aria-hidden="true">
      <span className="pc-indicators"><strong><i/>{f.label.length>18?f.label.slice(0,16)+"…":f.label}</strong><small>{read.label}</small></span>
      <span className="pc-readout" key={read.value+f.id+mode}><Matrix value={read.value}/><ArrowUpRight/></span>
    </span>
  </button>
}
