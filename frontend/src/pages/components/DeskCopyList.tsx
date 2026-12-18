import type { DeskCopyOut, Locale } from "../../api/generated/model";
import { Button } from "../../components";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";
import { numericDate } from "../../lib/date";
import { readingRoomText } from "../../lib/loanState";

interface DeskCopyListProps {
  copies: DeskCopyOut[];
  /** Given when the scan named several copies and the screen has to pick one. */
  onPick?: (bookId: number) => void;
}

/**
 * The copies a desk action touched, or that a scan at the desk or in
 * maintenance named.
 *
 * **Whether each is out and until when, or back and being reshelved, never who
 * has it.** The screen faces the queue (ticket 25), and `DeskCopyOut` carries
 * no person to show. A copy out on a reading room loan says the hour it is
 * back by, not a date (ticket 848).
 */
export default function DeskCopyList({ copies, onPick }: DeskCopyListProps) {
  const { t, locale } = useTranslation();
  return (
    <ul className="divide-y divide-paper-200 rounded-xl border border-paper-200">
      {copies.map((copy) => (
        <li key={copy.book_id} className="flex items-center gap-3 p-3">
          <div className="min-w-0 flex-1">
            <p className="font-medium truncate">{copy.title}</p>
            <p className="text-sm text-paper-600 truncate">
              {[copy.author, copy.location, copy.accession]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p className="text-sm">
              {t(stateKey(copy))}
              {copy.due_at && ` · ${dueText(copy, locale, t)}`}
              {copy.is_overdue && ` · ${t("desk.overdue")}`}
            </p>
            <CopyNotes copy={copy} />
          </div>
          {onPick && (
            <Button size="sm" onClick={() => onPick(copy.book_id)}>
              {t("desk.pick")}
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * The copy's alert and what goes out with it (ticket 853, owner Q392), at
 * every scan that shows the copy, the checkout and the return among them,
 * a station's included: whoever stands at the scan checks the pieces are
 * there. The library writes both for that reader, about the object alone.
 */
function CopyNotes({ copy }: { copy: DeskCopyOut }) {
  const { t } = useTranslation();
  return (
    <>
      {copy.alert && (
        <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
          {t("desk.copyAlert", { alert: copy.alert })}
        </p>
      )}
      {copy.materials && (
        <p className="text-sm">
          {t("desk.materials", { materials: copy.materials })}
        </p>
      )}
    </>
  );
}

/** The out copy's deadline: the hour for a reading room loan, the date otherwise. */
function dueText(copy: DeskCopyOut, locale: Locale, t: Translate): string {
  if (copy.in_building) return readingRoomText(copy.due_at, locale, t);
  return t("loans.dueOn", { date: numericDate(copy.due_at, locale) });
}

/** Out, being reshelved after a return (ticket 859), or on the shelf. */
function stateKey(copy: DeskCopyOut): MessageKey {
  if (copy.is_out) return "desk.out";
  return copy.is_reshelving ? "desk.reshelving" : "desk.in";
}
