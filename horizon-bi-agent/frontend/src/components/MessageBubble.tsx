import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ChatMeta } from "../api";

export interface UiMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  meta?: ChatMeta;
  isError?: boolean;
}

interface Props {
  message: UiMessage;
  onRetry?: () => void;
}

function footerLabel(meta?: ChatMeta): string | null {
  if (!meta) return null;
  const parts: string[] = [];
  if (meta.data_as_of) {
    const d = new Date(meta.data_as_of);
    if (!Number.isNaN(d.getTime())) {
      parts.push(
        `data as of ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
      );
    }
  }
  const tools = (meta.tools_used ?? []).map((t) =>
    t === "get_deals" ? "deals" : t === "get_work_orders" ? "work orders" : t
  );
  if (tools.length) parts.push(tools.join(" + "));
  return parts.length ? parts.join(" · ") : null;
}

export function MessageBubble({ message, onRetry }: Props) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <div className="flex animate-fade-slide justify-end">
        <div className="max-w-[70%] rounded-bubble bg-accent px-4 py-2.5 text-sm leading-relaxed text-white">
          {message.content}
        </div>
      </div>
    );
  }

  const footer = footerLabel(message.meta);

  return (
    <div className="flex animate-fade-slide justify-start">
      <div
        className={`max-w-[85%] rounded-bubble border bg-surface px-4 py-3 shadow-subtle ${
          message.isError ? "border-warn/40" : "border-line"
        }`}
      >
        {message.isError && (
          <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-warn">
            <span aria-hidden>⚠</span> Couldn't complete that
          </div>
        )}
        <div className="markdown text-ink">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
        </div>
        {message.isError && onRetry && (
          <button
            onClick={onRetry}
            className="mt-2 text-xs font-medium text-accent underline underline-offset-2"
          >
            Retry
          </button>
        )}
        {footer && (
          <div className="tabular mt-2 border-t border-line pt-1.5 text-[10px] uppercase tracking-wide text-ink-soft">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
