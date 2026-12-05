interface ChoiceCardProps {
  title: string;
  hint: string;
  pressed: boolean;
  disabled?: boolean;
  onChoose: () => void;
}

/**
 * One large choice: a title and the sentence saying what it means. A real
 * button with `aria-pressed`, so a keyboard reaches it and a screen reader
 * hears which one is chosen.
 */
export default function ChoiceCard({
  title,
  hint,
  pressed,
  disabled = false,
  onChoose,
}: ChoiceCardProps) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onChoose}
      className={`card card-interactive w-full p-4 text-left hover:bg-paper-50 dark:hover:bg-paper-800 disabled:opacity-50 ${
        pressed ? "ring-2 ring-accent-500" : ""
      }`}
    >
      <span className="block text-sm font-semibold text-paper-900 dark:text-paper-100">
        {title}
      </span>
      <span className="block text-xs text-paper-600 dark:text-paper-400">
        {hint}
      </span>
    </button>
  );
}
