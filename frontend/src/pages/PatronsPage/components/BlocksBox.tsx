import { useId, useState } from "react";

import type {
  Locale,
  PatronBlockOut,
  RestrictionOut,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type Translate } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import {
  usePatronBlocks,
  type BlockDraft,
  type UsePatronBlocksResult,
} from "../hooks";

/** The longest reason or message the server keeps (`PATRON_BLOCK_TEXT_MAX`). */
const TEXT_MAX = 500;

const HEADING = "text-xs font-medium text-paper-700 dark:text-paper-300";
const QUIET = "text-xs text-paper-600 dark:text-paper-400";
const FIELD =
  "mt-1 w-full rounded-lg border border-paper-300 bg-paper-0 px-2 py-1 text-sm dark:border-paper-600 dark:bg-paper-900";

interface BlocksBoxProps {
  patronId: number;
  /** The block stopping the patron borrowing now, stored or computed. */
  restriction: RestrictionOut | null;
  /** Every stored block, ended ones included, newest first. */
  blocks: PatronBlockOut[];
  /** Whether the viewer may delete a block off the record, which only an admin may. */
  isAdmin: boolean;
}

/**
 * The blocks on a patron's record (ticket 851, owner Q390): the one in force,
 * each stored block with its reason, the message the patron reads, its last
 * day, who placed it and who lifted it, and a form placing another.
 *
 * **Any member at the record places and lifts one**, as the server allows;
 * a lift ends it and keeps it on the record (Q407). **Only an admin is
 * offered Remove**, which deletes the row, as with notes. The reason is
 * staff's: the field says the patron may ask to read it, as a note's does,
 * since the admin's export carries it. An overdue block is computed and has
 * no row to lift: it ends when a book comes back.
 */
export default function BlocksBox({
  patronId,
  restriction,
  blocks,
  isAdmin,
}: BlocksBoxProps) {
  const { t, locale } = useTranslation();
  const writes = usePatronBlocks(patronId);
  return (
    <section>
      <h3 className={HEADING}>{t("patronBlocks.title")}</h3>
      {restriction !== null && (
        <p role="status" className="text-sm font-medium text-danger-600">
          {inForceText(restriction, t, locale)}
        </p>
      )}
      {blocks.length === 0 ? (
        <p className={QUIET}>{t("patronBlocks.none")}</p>
      ) : (
        <ul className="mt-1 grid gap-2">
          {blocks.map((block) => (
            <Block
              key={block.id}
              block={block}
              writes={writes}
              isAdmin={isAdmin}
            />
          ))}
        </ul>
      )}
      {writes.error != null && (
        <div className="mt-2">
          <ErrorState
            error={writes.error}
            fallback={t("patronBlocks.couldNotSave")}
          />
        </div>
      )}
      <BlockForm writes={writes} />
    </section>
  );
}

/** The sentence for the block in force, by its kind and last day. */
function inForceText(
  restriction: RestrictionOut,
  t: Translate,
  locale: Locale,
): string {
  if (restriction.kind === "overdue") return t("patronBlocks.inForce.overdue");
  if (restriction.ends_on === null) {
    return t("patronBlocks.inForce.untilLifted");
  }
  return t("patronBlocks.inForce.until", {
    date: numericDate(restriction.ends_on, locale),
  });
}

/**
 * Who lifted the block and when. The lifter is null once that member is
 * deleted (`SET NULL`), and "Lifted by , date" would read as a broken sentence.
 */
function liftedText(lifter: string | null, date: string, t: Translate): string {
  if (lifter === null) return t("patronBlocks.liftedOn", { date });
  return t("patronBlocks.lifted", { lifter, date });
}

/**
 * A suspension's reason as the server writes it (`circulation.SUSPENSION_LATE`).
 * Reword both sides together: each tests its own spelling, so a change on one
 * side alone shows every record's line as raw English with no test red.
 */
const LATE_REASON = /^Days late: (\d+)\. Due: (\d{4}-\d{2}-\d{2})\.$/;
/** A declare lost's (`circulation.SUSPENSION_LOST`). */
const LOST_REASON = "Declared lost.";

/**
 * A suspension's reason in the viewer's language. It names no book: the
 * title would show past the viewer's Shelf. A reason in neither shape, which
 * only a restored hand edit could hold, is shown as written.
 */
function suspensionText(reason: string, t: Translate, locale: Locale): string {
  if (reason === LOST_REASON) return t("patronBlocks.declaredLost");
  const [, days, due] = LATE_REASON.exec(reason) ?? [];
  if (days === undefined || due === undefined) return reason;
  return t("patronBlocks.lateBy", {
    days,
    date: numericDate(due, locale),
  });
}

/** One stored block: kind and reach, reason, the patron's message, byline, the lift, and its actions. */
function Block({
  block,
  writes,
  isAdmin,
}: {
  block: PatronBlockOut;
  writes: UsePatronBlocksResult;
  isAdmin: boolean;
}) {
  const { t, locale } = useTranslation();
  const reach =
    block.ends_on === null
      ? t("patronBlocks.untilLifted")
      : t("patronBlocks.through", {
          date: numericDate(block.ends_on, locale),
        });
  return (
    <li className="rounded-xl border border-paper-200 px-3 py-2 dark:border-paper-700">
      <p className="font-medium">
        {`${t(`patronBlocks.kind.${block.kind}`)}, ${reach}`}
        {!block.holds && `. ${t("patronBlocks.ended")}`}
      </p>
      <p className="whitespace-pre-wrap break-words">
        {block.kind === "suspension"
          ? suspensionText(block.reason, t, locale)
          : block.reason}
      </p>
      {block.message !== null && (
        <p className={`${QUIET} whitespace-pre-wrap break-words`}>
          {t("patronBlocks.patronReads", { message: block.message })}
        </p>
      )}
      <p className={`${QUIET} mt-1`}>
        {t("patronBlocks.byline", {
          placer: block.placed_by ?? "",
          date: numericDate(block.placed_at, locale),
        })}
      </p>
      {block.lifted_at !== null && (
        <p className={QUIET}>
          {liftedText(block.lifted_by, numericDate(block.lifted_at, locale), t)}
        </p>
      )}
      <BlockActions block={block} writes={writes} isAdmin={isAdmin} />
    </li>
  );
}

const ACTION =
  "mt-1 mr-3 text-xs text-danger-600 hover:underline disabled:opacity-40 dark:text-danger-300";

/**
 * Lift while the block holds, for any member; Remove, which deletes the row,
 * for an admin alone (Q407). Each asks first.
 */
function BlockActions({
  block,
  writes,
  isAdmin,
}: {
  block: PatronBlockOut;
  writes: UsePatronBlocksResult;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div>
      {block.holds && (
        <button
          type="button"
          disabled={writes.isBusy}
          onClick={() => {
            if (confirm(t("patronBlocks.liftConfirm"))) writes.lift(block.id);
          }}
          className={ACTION}
        >
          {t("patronBlocks.lift")}
        </button>
      )}
      {isAdmin && (
        <button
          type="button"
          disabled={writes.isBusy}
          onClick={() => {
            if (confirm(t("patronBlocks.removeConfirm"))) {
              writes.remove(block.id);
            }
          }}
          className={ACTION}
        >
          {t("patronBlocks.remove")}
        </button>
      )}
    </div>
  );
}

/** The form's boxes as the hook sends them: a blank message or last day is none. */
function draftOf(reason: string, message: string, endsOn: string): BlockDraft {
  const said = message.trim();
  return {
    reason,
    message: said === "" ? null : said,
    endsOn: endsOn === "" ? null : endsOn,
  };
}

/**
 * The reason, the patron's message and the last day, cleared once placed. A
 * blank reason is never sent, which the server would refuse; a blank message
 * and a blank last day are sent as none.
 */
function BlockForm({ writes }: { writes: UsePatronBlocksResult }) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const ids = {
    reason: useId(),
    hint: useId(),
    message: useId(),
    endsOn: useId(),
  };
  const clear = () => {
    setReason("");
    setMessage("");
    setEndsOn("");
  };
  const text = reason.trim();
  return (
    <form
      className="mt-2"
      aria-label={t("patronBlocks.add")}
      onSubmit={(event) => {
        event.preventDefault();
        if (text !== "") writes.place(draftOf(text, message, endsOn), clear);
      }}
    >
      <p className={HEADING}>{t("patronBlocks.add")}</p>
      <label htmlFor={ids.reason} className={`block ${QUIET}`}>
        {t("patronBlocks.reason")}
      </label>
      <p id={ids.hint} className={QUIET}>
        {t("patronNotes.mayAsk")}
      </p>
      <textarea
        id={ids.reason}
        aria-describedby={ids.hint}
        value={reason}
        maxLength={TEXT_MAX}
        rows={2}
        onChange={(event) => setReason(event.target.value)}
        className={FIELD}
      />
      <label htmlFor={ids.message} className={`block ${QUIET}`}>
        {t("patronBlocks.message")}
      </label>
      <input
        id={ids.message}
        value={message}
        maxLength={TEXT_MAX}
        onChange={(event) => setMessage(event.target.value)}
        className={FIELD}
      />
      <label htmlFor={ids.endsOn} className={`block ${QUIET}`}>
        {t("patronBlocks.endsOn")}
      </label>
      <input
        id={ids.endsOn}
        type="date"
        value={endsOn}
        onChange={(event) => setEndsOn(event.target.value)}
        className={FIELD}
      />
      <div className="mt-1">
        <Button size="sm" type="submit" disabled={writes.isBusy || text === ""}>
          {t(writes.isBusy ? "common.saving" : "patronBlocks.place")}
        </Button>
      </div>
    </form>
  );
}
