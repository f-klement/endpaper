import { Icon, type IconName } from "../../../components";

interface DoorButtonProps {
  icon: IconName;
  title: string;
  hint: string;
  /** Who has to be there, said before the tap rather than after it. */
  note?: string;
  onOpen: () => void;
}

/** One door: what it is for, and a button the whole card is. */
export default function DoorButton({
  icon,
  title,
  hint,
  note,
  onOpen,
}: DoorButtonProps) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="card card-interactive flex w-full items-start gap-3 p-4 text-left hover:bg-paper-50 dark:hover:bg-paper-800"
    >
      <Icon
        name={icon}
        className="mt-0.5 h-5 w-5 shrink-0 text-accent-700 dark:text-accent-300"
      />
      <span>
        <span className="block text-sm font-semibold text-paper-900 dark:text-paper-100">
          {title}
        </span>
        <span className="block text-xs text-paper-600 dark:text-paper-400">
          {hint}
        </span>
        {note && (
          <span className="mt-1 flex items-center gap-1 text-xs text-paper-600 dark:text-paper-400">
            <Icon name="lock" className="h-3 w-3" />
            {note}
          </span>
        )}
      </span>
    </button>
  );
}
