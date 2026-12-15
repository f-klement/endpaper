import { useState } from "react";
import { Link } from "react-router-dom";

import type { BookOut, CollectionOut } from "../../../api/generated/model";
import { ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import type { DeliveryPreset } from "../../../lib/carryOver";
import { COPIES_AT_ONCE_MAX } from "../types";
import DeliveryPresetPanel from "./DeliveryPresetPanel";

interface CopiesPanelProps {
  /** The copy being looked at, so it can be marked in the list. */
  book: BookOut;
  copies: BookOut[];
  isAdding: boolean;
  error: unknown;
  /** The list could not be read. Said out loud, because the alternative is a
   * panel that looks exactly like a book with one copy. */
  listError: unknown;
  /** Add `count` copies; `onAdded` runs once they are written. */
  onAdd: (count: number, onAdded: () => void) => void;
  /** False while the preset cannot yet be sent as shown. */
  canAdd: boolean;
  /** What every added copy is given, and the collections it may name. */
  preset: DeliveryPreset;
  /** Whether a preset is stored, whatever of it `preset` still shows. */
  isPresetSet: boolean;
  collections: CollectionOut[];
  onSetPreset: (preset: DeliveryPreset) => void;
}

/** A typed count as one the endpoint takes: a whole number, 1 to the bound. */
function boundedCount(raw: string): number {
  const whole = Math.trunc(Number(raw));
  return Number.isFinite(whole)
    ? Math.min(COPIES_AT_ONCE_MAX, Math.max(1, whole))
    : 1;
}

/**
 * The other objects on the shelf that are this same book.
 *
 * Not `CopyPanel`, which edits the collector details of *this* copy. This one
 * is about there being more than one of them: a library that holds two
 * paperbacks owns two objects, each with its own shelf, condition and loan.
 *
 * Rendered even when there is only one, because the add action lives here and
 * a control that appears only once a thing exists cannot be used to make the
 * thing. The list is suppressed in that case, since "1 copy: this one" tells
 * nobody anything.
 */
export default function CopiesPanel({
  book,
  copies,
  isAdding,
  error,
  listError,
  onAdd,
  canAdd,
  preset,
  isPresetSet,
  collections,
  onSetPreset,
}: CopiesPanelProps) {
  const { t } = useTranslation();
  const hasMore = copies.length > 1;
  const [typed, setTyped] = useTypedCount(book.id);
  const count = boundedCount(typed);

  return (
    <div>
      <p className="text-sm font-semibold text-paper-700 mb-1 dark:text-paper-200">
        {t("copies.title")}
      </p>
      <p className="text-xs text-paper-600 mb-2 dark:text-paper-300">
        {hasMore
          ? t("copies.count", { count: copies.length })
          : t("copies.hint")}
      </p>

      {hasMore && (
        <ul className="space-y-1 mb-2">
          {copies.map((copy) => (
            <CopyRow
              key={copy.id}
              copy={copy}
              isThisOne={copy.id === book.id}
            />
          ))}
        </ul>
      )}

      {listError != null && (
        <div className="mb-2">
          <ErrorState error={listError} fallback={t("copies.loadFailed")} />
        </div>
      )}

      {error != null && (
        <div className="mb-2">
          <ErrorState error={error} fallback={t("copies.addFailed")} />
        </div>
      )}

      <div className="flex gap-2">
        <input
          type="number"
          min={1}
          max={COPIES_AT_ONCE_MAX}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          aria-label={t("copies.howMany")}
          className="field w-20"
        />
        <button
          onClick={() => onAdd(count, () => setTyped("1"))}
          disabled={isAdding || !canAdd}
          className="flex-1 py-2 border border-paper-200 text-paper-700 rounded-lg text-sm font-medium hover:bg-paper-50 disabled:text-paper-600 transition-colors dark:border-paper-700 dark:text-paper-200 dark:hover:bg-paper-800"
        >
          {t(addLabel(count, isAdding), { count })}
        </button>
      </div>

      <DeliveryPresetPanel
        preset={preset}
        isSet={isPresetSet}
        collections={collections}
        onChange={onSetPreset}
      />
    </div>
  );
}

/** One copy: its volume, its shelf, whether it is out, and a link unless it
 * is this one. The volume leads, since it is what tells two volumes of one
 * record apart. */
function CopyRow({ copy, isThisOne }: { copy: BookOut; isThisOne: boolean }) {
  const { t } = useTranslation();
  return (
    <li className="flex items-center justify-between gap-2 text-sm bg-paper-100 rounded-lg px-3 py-2 dark:bg-paper-800">
      <span className="text-paper-700 truncate dark:text-paper-200">
        {copy.volume && <span className="font-medium">{copy.volume} · </span>}
        {copy.location || t("copies.noShelf")}
        {copy.active_loan && (
          <span className="text-paper-600 dark:text-paper-300">
            {" "}
            ({t("copies.onLoan")})
          </span>
        )}
      </span>
      {isThisOne ? (
        <span className="shrink-0 text-xs text-paper-600 dark:text-paper-300">
          {t("copies.thisOne")}
        </span>
      ) : (
        <Link
          to={`/book/${copy.id}`}
          className="shrink-0 text-xs font-medium text-accent-600 hover:text-accent-700 dark:text-accent-400 dark:hover:text-accent-300"
        >
          {t("copies.open")}
        </Link>
      )}
    </li>
  );
}

/** What the add button says: how many it adds, once that is more than one. */
function addLabel(count: number, isAdding: boolean): MessageKey {
  if (isAdding) return "copies.adding";
  return count > 1 ? "copies.addSeveral" : "copies.add";
}

/**
 * The typed count, back to "1" when the book changes. The page stays mounted
 * from one `/book/:id` to the next, and a count typed for one title is not
 * the next title's.
 */
function useTypedCount(bookId: number): [string, (typed: string) => void] {
  const [held, setHeld] = useState({ bookId, typed: "1" });
  return [
    held.bookId === bookId ? held.typed : "1",
    (typed) => setHeld({ bookId, typed }),
  ];
}
