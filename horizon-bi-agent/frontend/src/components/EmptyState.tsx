import { SuggestedChips } from "./SuggestedChips";

interface Props {
  onPick: (text: string) => void;
  disabled?: boolean;
}

/* First-run hero: topographic contour texture (drawn inline), headline, and
   the suggested prompts. */
export function EmptyState({ onPick, disabled }: Props) {
  return (
    <div className="relative mx-auto flex max-w-content flex-col items-center px-4 py-16 text-center">
      {/* Faint topographic contour lines, echoing aerial mapping. */}
      <svg
        className="pointer-events-none absolute inset-0 h-full w-full"
        aria-hidden
        preserveAspectRatio="xMidYMid slice"
        viewBox="0 0 800 400"
      >
        <g fill="none" stroke="var(--line)" strokeWidth="1" opacity="0.4">
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <path
              key={i}
              d={`M0 ${60 + i * 40} C 160 ${20 + i * 40}, 320 ${100 + i * 40}, 480 ${
                50 + i * 40
              } S 720 ${90 + i * 40}, 800 ${40 + i * 40}`}
            />
          ))}
        </g>
      </svg>

      <div className="relative">
        <h1 className="mb-3 font-display text-2xl font-semibold text-ink sm:text-3xl">
          Ask anything about your pipeline and operations.
        </h1>
        <p className="mx-auto mb-8 max-w-md text-sm text-ink-soft">
          Horizon reads your live monday.com Deals and Work Orders boards, states its
          assumptions, and flags any data caveats.
        </p>
        <SuggestedChips onPick={onPick} disabled={disabled} />
      </div>
    </div>
  );
}
