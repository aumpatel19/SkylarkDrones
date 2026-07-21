import { useEffect, useRef } from "react";
import { MessageBubble, type UiMessage } from "./MessageBubble";

interface Props {
  messages: UiMessage[];
  loading: boolean;
  onRetry: () => void;
}

function TypingIndicator() {
  return (
    <div className="flex justify-start">
      <div className="flex items-center gap-1 rounded-bubble border border-line bg-surface px-4 py-3.5 shadow-subtle">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className="h-1.5 w-1.5 animate-dot-pulse rounded-full bg-ink-soft"
            style={{ animationDelay: `${i * 0.16}s` }}
          />
        ))}
      </div>
    </div>
  );
}

/* Scrollable transcript. aria-live keeps assistant replies announced to
   screen readers; auto-scrolls to the newest message. */
export function ChatWindow({ messages, loading, onRetry }: Props) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  return (
    <div
      className="mx-auto flex w-full max-w-content flex-col gap-4 px-4 py-6"
      role="log"
      aria-live="polite"
      aria-label="Conversation"
    >
      {messages.map((m, i) => (
        <MessageBubble
          key={m.id}
          message={m}
          onRetry={m.isError && i === messages.length - 1 ? onRetry : undefined}
        />
      ))}
      {loading && <TypingIndicator />}
      <div ref={endRef} />
    </div>
  );
}
