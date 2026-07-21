import { useEffect, useRef, useState } from "react";
import { getStatus, type StatusResult } from "../api";

interface Props {
  onOpenLeadership: () => void;
}

/* Dark HUD strip. Polls /api/status every 60s. Degrades to OFFLINE (red dot)
   without breaking the chat below it. */
export function TelemetryBar({ onOpenLeadership }: Props) {
  const [status, setStatus] = useState<StatusResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [showQuality, setShowQuality] = useState(false);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const s = await getStatus();
        if (active) {
          setStatus(s);
          setFailed(false);
        }
      } catch {
        if (active) setFailed(true);
      }
    };
    poll();
    const id = setInterval(poll, 60_000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setShowQuality(false);
      }
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const connected = !!status?.monday_connected && !failed;
  const boards = status?.boards ?? [];
  const dealsCount = boards.find((b) => /deal/i.test(b.name))?.items;
  const woCount = boards.find((b) => /work/i.test(b.name))?.items;
  const issues = status?.quality_summary.total_issues;

  const num = (n: number | undefined) => (n === undefined ? "—" : String(n).padStart(2, "0"));

  return (
    <header className="sticky top-0 z-20 flex h-12 items-center justify-between gap-3 bg-ink px-4 text-white">
      {/* Left: brand */}
      <div className="flex shrink-0 items-center gap-2">
        <span className="inline-block h-3 w-3 rounded-[2px] bg-accent" aria-hidden />
        <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.14em]">
          Horizon
        </span>
      </div>

      {/* Center: live telemetry */}
      <div className="flex min-w-0 flex-1 items-center justify-center gap-3 font-mono text-[11px] uppercase tracking-[0.08em] text-white/80">
        <span className="flex items-center gap-1.5">
          <span
            className={`inline-block h-2 w-2 rounded-full ${connected ? "bg-ok" : "bg-bad"}`}
            aria-hidden
          />
          <span className="hidden sm:inline">Monday:</span>
          <span className={connected ? "text-ok" : "text-bad"}>
            {connected ? "Connected" : "Offline"}
          </span>
        </span>
        <span className="hidden text-white/60 md:inline">Deals {num(dealsCount)}</span>
        <span className="hidden text-white/60 md:inline">WO {num(woCount)}</span>
        <div ref={popoverRef} className="relative hidden lg:block">
          <button
            onClick={() => setShowQuality((v) => !v)}
            className="rounded px-1 text-white/60 hover:text-white"
            aria-haspopup="dialog"
            aria-expanded={showQuality}
          >
            Quality: {issues === undefined ? "—" : issues} issues
          </button>
          {showQuality && (
            <div
              role="dialog"
              aria-label="Data quality summary"
              className="absolute left-1/2 top-8 w-64 -translate-x-1/2 rounded-card border border-line bg-surface p-3 text-ink shadow-subtle"
            >
              <p className="mb-2 font-mono text-[10px] uppercase tracking-wide text-ink-soft">
                Data quality
              </p>
              {boards.length === 0 ? (
                <p className="text-xs text-ink-soft">No board data available.</p>
              ) : (
                <ul className="space-y-1 text-xs">
                  {boards.map((b) => (
                    <li key={b.name} className="flex justify-between">
                      <span>{b.name}</span>
                      <span className="tabular text-ink-soft">{b.items} items</span>
                    </li>
                  ))}
                  <li className="mt-1 flex justify-between border-t border-line pt-1 font-medium">
                    <span>Total issues</span>
                    <span className="tabular">{issues ?? 0}</span>
                  </li>
                </ul>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Right: leadership update */}
      <button
        onClick={onOpenLeadership}
        className="shrink-0 rounded-input bg-accent px-3 py-1.5 font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-white transition hover:brightness-110"
      >
        Leadership <span aria-hidden>↗</span>
      </button>
    </header>
  );
}
