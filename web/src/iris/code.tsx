import { useState } from "react";
import { Icon } from "./parts";
export function CodeButton({ code }: { code: string }) {
  const [hint, show] = useState("");
  return (
    <div className="mail-code">
      <button
        type="button"
        className="code-line"
        aria-label="Скопировать код"
        onClick={async (e) => {
          const el = e.currentTarget;
          try {
            await navigator.clipboard.writeText(code);
            show("Код скопирован");
          } catch {
            const node = el.querySelector("strong"),
              sel = window.getSelection();
            if (node && sel) {
              const range = document.createRange();
              range.selectNodeContents(node);
              sel.removeAllRanges();
              sel.addRange(range);
            }
            show("Скопируйте выделенные цифры вручную.");
          }
        }}
      >
        <strong>{code}</strong>
        <Icon name="Copy" size={18} />
      </button>
      {hint && <small role="status">{hint}</small>}
    </div>
  );
}
