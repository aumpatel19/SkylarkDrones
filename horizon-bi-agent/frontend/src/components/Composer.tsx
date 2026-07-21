import { useRef, useState } from "react";

interface Props {
  onSend: (text: string) => void;
  disabled?: boolean;
}

/* Full-width input. Enter sends, Shift+Enter inserts a newline. Disabled while
   a request is in flight. */
export function Composer({ onSend, disabled }: Props) {
  const [value, setValue] = useState("");
  const taRef = useRef<HTMLTextAreaElement>(null);

  const submit = () => {
    const text = value.trim();
    if (!text || disabled) return;
    onSend(text);
    setValue("");
    if (taRef.current) taRef.current.style.height = "auto";
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const autosize = () => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  return (
    <div className="flex items-end gap-2 rounded-card border border-line bg-surface p-2 shadow-subtle focus-within:border-accent">
      <textarea
        ref={taRef}
        rows={1}
        value={value}
        disabled={disabled}
        onChange={(e) => {
          setValue(e.target.value);
          autosize();
        }}
        onKeyDown={onKeyDown}
        placeholder="Ask about pipeline, revenue, delivery…"
        aria-label="Ask a question"
        className="max-h-40 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-ink outline-none placeholder:text-ink-soft/70 disabled:opacity-60"
      />
      <button
        onClick={submit}
        disabled={disabled || value.trim() === ""}
        aria-label="Send"
        className="flex h-9 items-center gap-1 rounded-input bg-accent px-3.5 text-sm font-medium text-white transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
      >
        Send <span aria-hidden>→</span>
      </button>
    </div>
  );
}
