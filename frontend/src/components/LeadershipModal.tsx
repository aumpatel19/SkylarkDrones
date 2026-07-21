import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ApiError, getLeadershipUpdate } from "../api";

interface Props {
  open: boolean;
  onClose: () => void;
}

function Skeleton() {
  return (
    <div className="space-y-3 py-2">
      {[90, 70, 80].map((w, i) => (
        <div
          key={i}
          className="h-4 animate-dot-pulse rounded bg-line"
          style={{ width: `${w}%`, animationDelay: `${i * 0.15}s` }}
        />
      ))}
    </div>
  );
}

/* Generates the leadership update via POST /api/leadership-update, then offers
   copy-to-clipboard and .md download. Closable via ✕ and Esc. */
export function LeadershipModal({ open, onClose }: Props) {
  const [loading, setLoading] = useState(false);
  const [markdown, setMarkdown] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    setMarkdown(null);
    let active = true;
    getLeadershipUpdate()
      .then((r) => active && setMarkdown(r.markdown))
      .catch((e: ApiError) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 1800);
    return () => clearTimeout(id);
  }, [toast]);

  if (!open) return null;

  const copy = async () => {
    if (!markdown) return;
    try {
      await navigator.clipboard.writeText(markdown);
      setToast("Copied");
    } catch {
      setToast("Copy failed");
    }
  };

  const download = () => {
    if (!markdown) return;
    const blob = new Blob([markdown], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `leadership-update-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-ink/40 p-4"
      onMouseDown={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Leadership update"
        className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-card border border-line bg-surface shadow-subtle"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <h2 className="font-display text-base font-semibold text-ink">Leadership Update</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="rounded p-1 text-ink-soft hover:text-ink"
          >
            ✕
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {loading && <Skeleton />}
          {error && (
            <div className="rounded-input border border-warn/40 bg-accent-soft/40 p-3 text-sm text-ink">
              {error}
            </div>
          )}
          {markdown && (
            <div className="markdown text-ink">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{markdown}</ReactMarkdown>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-line px-5 py-3">
          {toast && <span className="mr-auto text-xs font-medium text-ok">{toast}</span>}
          <button
            onClick={copy}
            disabled={!markdown}
            className="rounded-input border border-line px-3 py-1.5 text-sm text-ink transition hover:bg-canvas disabled:opacity-40"
          >
            Copy markdown
          </button>
          <button
            onClick={download}
            disabled={!markdown}
            className="rounded-input bg-accent px-3 py-1.5 text-sm font-medium text-white transition hover:brightness-110 disabled:opacity-40"
          >
            Download .md
          </button>
        </div>
      </div>
    </div>
  );
}
