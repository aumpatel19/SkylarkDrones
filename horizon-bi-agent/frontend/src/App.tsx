import { useCallback, useState } from "react";
import { ApiError, sendChat, type ChatMessage } from "./api";
import { ChatWindow } from "./components/ChatWindow";
import { Composer } from "./components/Composer";
import { EmptyState } from "./components/EmptyState";
import { LeadershipModal } from "./components/LeadershipModal";
import type { UiMessage } from "./components/MessageBubble";
import { TelemetryBar } from "./components/TelemetryBar";

let idSeq = 0;
const nextId = () => `m${++idSeq}`;

export default function App() {
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);

  const runTurn = useCallback(async (history: ChatMessage[], display: UiMessage[]) => {
    setLoading(true);
    try {
      const res = await sendChat(history);
      setMessages([
        ...display,
        { id: nextId(), role: "assistant", content: res.reply, meta: res.meta },
      ]);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Something went wrong. Please retry.";
      setMessages([
        ...display,
        { id: nextId(), role: "assistant", content: message, isError: true },
      ]);
    } finally {
      setLoading(false);
    }
  }, []);

  const send = useCallback(
    (text: string) => {
      if (loading) return;
      const userMsg: UiMessage = { id: nextId(), role: "user", content: text };
      const display = [...messages.filter((m) => !m.isError), userMsg];
      setMessages(display);
      const history: ChatMessage[] = display.map((m) => ({ role: m.role, content: m.content }));
      void runTurn(history, display);
    },
    [loading, messages, runTurn]
  );

  const retry = useCallback(() => {
    if (loading) return;
    const kept = messages.filter((m) => !m.isError);
    const lastUser = [...kept].reverse().find((m) => m.role === "user");
    if (!lastUser) return;
    setMessages(kept);
    const history: ChatMessage[] = kept.map((m) => ({ role: m.role, content: m.content }));
    void runTurn(history, kept);
  }, [loading, messages, runTurn]);

  const isEmpty = messages.length === 0;

  return (
    <div className="flex h-full flex-col">
      <TelemetryBar onOpenLeadership={() => setModalOpen(true)} />

      <main className="flex min-h-0 flex-1 flex-col">
        <div className="min-h-0 flex-1 overflow-y-auto">
          {isEmpty ? (
            <EmptyState onPick={send} disabled={loading} />
          ) : (
            <ChatWindow messages={messages} loading={loading} onRetry={retry} />
          )}
        </div>

        <div className="border-t border-line bg-canvas/80 backdrop-blur">
          <div className="mx-auto w-full max-w-content px-4 py-3">
            <Composer onSend={send} disabled={loading} />
          </div>
        </div>
      </main>

      <LeadershipModal open={modalOpen} onClose={() => setModalOpen(false)} />
    </div>
  );
}
