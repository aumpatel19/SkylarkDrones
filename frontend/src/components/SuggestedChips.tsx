interface Props {
  onPick: (text: string) => void;
  disabled?: boolean;
}

const SUGGESTIONS = [
  "How's our pipeline looking for the energy sector this quarter?",
  "Which sector has the best win rate?",
  "Any delayed work orders for clients with open deals?",
  "What's our total closed revenue this month?",
];

/* Pill prompts shown while the conversation is empty; submit on click. */
export function SuggestedChips({ onPick, disabled }: Props) {
  return (
    <div className="flex flex-wrap justify-center gap-2">
      {SUGGESTIONS.map((s) => (
        <button
          key={s}
          disabled={disabled}
          onClick={() => onPick(s)}
          className="rounded-full border border-line bg-surface px-3.5 py-2 text-left text-sm text-ink-soft shadow-subtle transition duration-150 ease-out hover:-translate-y-0.5 hover:border-accent hover:bg-accent-soft hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
        >
          {s}
        </button>
      ))}
    </div>
  );
}
