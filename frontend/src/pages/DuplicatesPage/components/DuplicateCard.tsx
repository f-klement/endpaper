import { useState } from "react";

import type {
  DuplicateGroup,
  DuplicateMember,
} from "../../../api/generated/model";
import { useTranslation, type Translate } from "../../../i18n";
import { CoverImage } from "../../components";
import { FORMAT_LABELS } from "../../types";

interface DuplicateCardProps {
  group: DuplicateGroup;
  isMerging: boolean;
  onMerge: (bookIds: number[], keepId: number) => void;
  isRelinking: boolean;
  onRelink: (copyId: number, targetId: number) => void;
}

/**
 * A short line describing what distinguishes one entry from its twin.
 *
 * **The format leads it**, because a hardback and a paperback are the case
 * this whole feature exists for: two legitimately different ISBNs for one
 * book. Leaving it out left two visually identical rows where the publisher,
 * the year and the ISBN are all empty, and asked somebody to destroy one.
 */
function describe(book: DuplicateMember, t: Translate): string {
  return [
    book.format ? t(FORMAT_LABELS[book.format]) : null,
    book.publisher,
    book.year,
    book.isbn,
  ]
    .filter(Boolean)
    .join(" · ");
}

/**
 * The ids a merge keeping `keepId` sends: the survivor, and every other entry
 * the server would let this member fold away, in the order the card shows
 * them.
 *
 * An entry another member added, or one out on loan, stays out rather than
 * refusing the whole merge, which the server would do with it in: the
 * member's other duplicates still fold together, and that entry stays on the
 * card as a choice of survivor.
 */
function mergedInto(group: DuplicateGroup, keepId: number): number[] {
  return group.books
    .filter((book) => book.id === keepId || book.may_merge_away)
    .map((book) => book.id);
}

/** `book` described for a choice among its group: its title and its line. */
function choice(book: DuplicateMember, t: Translate): string {
  return [book.title, describe(book, t)].filter(Boolean).join(" · ");
}

interface MoveCopyProps {
  book: DuplicateMember;
  others: DuplicateMember[];
  disabled: boolean;
  onRelink: (copyId: number, targetId: number) => void;
}

/**
 * Move this one copy onto another title of the group, the alternative to a
 * merge where the two are different books that matched (owner, Q232).
 *
 * Offered where the member may move it, a copy on loan included, since
 * nothing about it is deleted.
 */
function MoveCopy({ book, others, disabled, onRelink }: MoveCopyProps) {
  const { t } = useTranslation();
  const [targetId, setTargetId] = useState(others[0]!.id);
  const target = others.find((other) => other.id === targetId) ?? others[0]!;

  return (
    <div className="flex items-center gap-2 mt-1">
      <label className="min-w-0 flex-1 flex items-center gap-2 text-xs text-paper-600 dark:text-paper-400">
        <span className="shrink-0">{t("duplicates.moveTo")}</span>
        <select
          className="min-w-0 flex-1 px-2 py-1 rounded-lg border border-paper-200 text-xs dark:border-paper-700"
          value={target.id}
          onChange={(event) => setTargetId(Number(event.target.value))}
        >
          {others.map((other) => (
            <option key={other.id} value={other.id}>
              {choice(other, t)}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        disabled={disabled}
        onClick={() => {
          if (confirm(t("duplicates.moveConfirm", { title: target.title })))
            onRelink(book.id, target.id);
        }}
        className="shrink-0 px-2 py-1 rounded-lg border border-paper-200 text-xs font-medium hover:bg-paper-100 disabled:opacity-40 transition-colors dark:border-paper-700 dark:hover:bg-paper-800"
      >
        {t("duplicates.move")}
      </button>
    </div>
  );
}

/**
 * One suspected duplicate group, with a "keep this one" per entry.
 *
 * The choice is per entry rather than a single merge button, because which
 * copy survives matters: the survivor keeps its own values and only absorbs
 * what it is missing. Beside it, a copy the member may move goes onto another
 * entry's title instead, for twins that are not the same book.
 */
export default function DuplicateCard({
  group,
  isMerging,
  onMerge,
  isRelinking,
  onRelink,
}: DuplicateCardProps) {
  const { t } = useTranslation();

  return (
    <div className="bg-paper-0 border border-paper-200 rounded-2xl p-4 space-y-3 dark:bg-paper-900 dark:border-paper-700">
      <ul className="space-y-2">
        {group.books.map((book) => {
          const bookIds = mergedInto(group, book.id);
          return (
            <li
              key={book.id}
              className="flex items-center gap-3 border border-paper-100 rounded-xl p-2 dark:border-paper-800"
            >
              <CoverImage
                src={book.cover_url}
                alt=""
                className="w-10 h-14 object-cover rounded shrink-0 bg-paper-100 dark:bg-paper-800"
              />

              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-paper-900 truncate dark:text-paper-100">
                  {book.title}
                </p>
                <p className="text-xs text-paper-600 truncate dark:text-paper-400">
                  {describe(book, t)}
                </p>
                {!book.may_merge_away && (
                  <p className="text-xs text-paper-600 dark:text-paper-400">
                    {t(
                      book.on_loan
                        ? "duplicates.onLoan"
                        : "duplicates.notYours",
                    )}
                  </p>
                )}
                {book.may_relink && (
                  <MoveCopy
                    book={book}
                    others={group.books.filter((other) => other !== book)}
                    disabled={isMerging || isRelinking}
                    onRelink={onRelink}
                  />
                )}
              </div>

              <button
                type="button"
                disabled={isMerging || bookIds.length < 2}
                onClick={() => {
                  if (
                    confirm(
                      t("duplicates.confirm", {
                        count: bookIds.length - 1,
                        title: book.title,
                      }),
                    )
                  ) {
                    onMerge(bookIds, book.id);
                  }
                }}
                className="shrink-0 px-3 py-1.5 rounded-lg bg-accent-fill text-on-accent text-xs font-medium hover:bg-accent-fill-hover disabled:opacity-40 transition-colors"
              >
                {isMerging ? t("duplicates.merging") : t("duplicates.keepThis")}
              </button>
            </li>
          );
        })}
      </ul>

      {/* A group larger than one merge may name is shown cut to what a merge
          accepts. Saying so is what stops the card reading as complete: the
          remainder is a second pass, not a loss. */}
      {group.size > group.books.length && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("duplicates.moreInGroup", {
            count: group.size - group.books.length,
          })}
        </p>
      )}
    </div>
  );
}
