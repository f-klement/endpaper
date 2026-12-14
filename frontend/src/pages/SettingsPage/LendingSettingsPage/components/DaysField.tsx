import { useState } from "react";

import { useTranslation, type MessageKey } from "../../../../i18n";

interface DaysFieldProps {
  id: string;
  label: MessageKey;
  hint: MessageKey;
  saveLabel: MessageKey;
  /** The stored count, or undefined before the server has said. */
  stored: number | undefined;
  /** What the server stores when nobody has chosen. */
  fallback: number;
  /** The server's bounds: a count outside them is answered with a 422. 1 when not given. */
  min?: number;
  /** The server's upper bound. */
  max: number;
  isSaving: boolean;
  onSave: (days: number) => void;
}

/**
 * A whole count from `min` to `max`, or null for anything the server would refuse.
 *
 * The server answers a count outside its bounds with a 422, so the button is
 * withheld rather than offering a save that can only fail. Zero in particular
 * would resend the overdue list on every tick, so `min` is 1 unless a field
 * says otherwise: the reshelving hours take 0 for off.
 */
function wholeDays(draft: string, min: number, max: number): number | null {
  const days = Number(draft);
  return /^\d+$/.test(draft.trim()) && days >= min && days <= max ? days : null;
}

/**
 * A count of days with its own save: the overdue reminder interval and the
 * patron notices' leads (ticket 845), and one count of hours, the reshelving
 * time, which is the same field with a different unit in its label.
 *
 * **A draft, not a write per keystroke.** Bound straight to the stored value
 * it would be a controlled field whose value only changes after a round trip,
 * so clearing it to type 14 snapped back to the stored number and saved 714.
 * It would also have saved the 1 on the way to 14.
 */
export default function DaysField({
  id,
  label,
  hint,
  saveLabel,
  stored,
  fallback,
  min = 1,
  max,
  isSaving,
  onSave,
}: DaysFieldProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(String(stored ?? fallback));
  const parsed = wholeDays(draft, min, max);
  const dirty = draft !== String(stored ?? fallback);

  return (
    <div className="space-y-1.5">
      <label
        htmlFor={id}
        className="block text-xs font-medium text-paper-600 dark:text-paper-300"
      >
        {t(label)}
      </label>
      <div className="flex gap-2 items-center">
        <input
          id={id}
          type="number"
          min={min}
          max={max}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          className="w-24 px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        />
        {dirty && parsed !== null && (
          <button
            type="button"
            disabled={isSaving}
            onClick={() => onSave(parsed)}
            className="px-3 py-1.5 rounded-lg bg-accent-fill text-on-accent text-xs font-medium hover:bg-accent-fill-hover disabled:opacity-40 transition-colors"
          >
            {isSaving ? t("common.saving") : t(saveLabel)}
          </button>
        )}
      </div>
      <p className="text-xs text-paper-600 dark:text-paper-400">{t(hint)}</p>
    </div>
  );
}
