import {useRef, useState, useEffect} from "react";
export function usePopover() {
  const panel = useRef<HTMLDivElement>(null);
  const [dialog, show] = useState("");
  const toggle = (id: string) => show(v => id===v ? "" : id);
  useEffect(()=>{
    if(!dialog)return;
    const dismiss=(e:Event)=>{if(e.target instanceof Node && !panel.current?.contains(e.target))show("")};
    const esc=(e:KeyboardEvent)=>{if(e.key==="Escape"){
      panel.current?.querySelector<HTMLButtonElement>('[aria-expanded="true"]')?.focus();show("");
    }};
    document.addEventListener("pointerdown",dismiss);
    document.addEventListener("focusin",dismiss);
    document.addEventListener("keydown",esc);
    return ()=>{document.removeEventListener("pointerdown",dismiss);document.removeEventListener("focusin",dismiss);document.removeEventListener("keydown",esc)};
  },[dialog]);
  return {panel,dialog,show,toggle};
}
