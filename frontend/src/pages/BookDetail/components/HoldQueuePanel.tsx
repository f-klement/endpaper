import { useState } from "react";

import type { HoldQueueEntryOut } from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { inReadersWords } from "../../refusals";
import { patronListName } from "../../types";
import type { UseBookQueueResult } from "../hooks";

const QUIET = "text-xs text-paper-600 dark:text-paper-400";

/** The refusals a cancel answers, by the `code` the server sent (`lending.HoldRefused`). */
const CANCEL_REFUSALS = { not_waiting: "holds.refused.notWaiting" } as const;

/**
 * The patrons waiting for this title, in order (ticket 843), each with a
 * cancel. **The card is drawn as the server sends it**: its last four for a
 * member, the whole number for an admin (Q107); this never widens a tail.
 * Nothing while nobody waits. Used only by BookDetail.
 */
export default function HoldQueuePanel({
  queue,
}: {
  queue: UseBookQueueResult;
}) {
  const { t } = useTranslation();
  if (
    queue.entries.length === 0 &&
    queue.error == null &&
    queue.cancelError == null
  )
    return null;
  return (
    <section className="mb-3 space-y-1" aria-label={t("holds.queue.title")}>
      <h3 className="text-sm font-semibold text-paper-700 dark:text-paper-200">
        {t("holds.queue.title")}
      </h3>
      {queue.error != null && (
        <ErrorState
          error={queue.error}
          fallback={t("holds.queue.couldNotLoad")}
        />
      )}
      {queue.cancelError != null && (
        <ErrorState
          error={inReadersWords(queue.cancelError, t, CANCEL_REFUSALS)}
          fallback={t("holds.queue.couldNotCancel")}
        />
      )}
      <ol className="space-y-1 text-sm">
        {queue.entries.map((entry) => (
          <QueueRow key={entry.id} entry={entry} queue={queue} />
        ))}
      </ol>
    </section>
  );
}

/** One place in line, and its cancel behind a second tap. */
function QueueRow({
  entry,
  queue,
}: {
  entry: HoldQueueEntryOut;
  queue: UseBookQueueResult;
}) {
  const { t, locale } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const card =
    entry.card_number ??
    t("patrons.desk.cardTail", { digits: entry.card_last_four });
  return (
    <li className="flex flex-wrap items-center justify-between gap-2">
      <span>
        {t("holds.queue.entry", {
          position: entry.position,
          name: patronListName(entry),
          card,
        })}{" "}
        <span className={QUIET}>
          {t("holds.queue.placed", {
            date: numericDate(entry.placed_at, locale),
          })}
        </span>
      </span>
      <Button
        size="sm"
        variant={confirming ? "danger" : "secondary"}
        disabled={queue.cancellingId === entry.id}
        onClick={() =>
          confirming ? queue.cancel(entry.id) : setConfirming(true)
        }
      >
        {t(confirming ? "holds.queue.confirmCancel" : "holds.queue.cancel")}
      </Button>
    </li>
  );
}
