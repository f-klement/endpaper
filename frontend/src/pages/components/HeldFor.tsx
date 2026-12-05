import type { HeldForOut, Locale } from "../../api/generated/model";
import { Button, ErrorState } from "../../components";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";
import { shortMonthDate } from "../../lib/date";
import { useMakeReady } from "../hooks";
import { inReadersWords } from "../refusals";
import { heldForText } from "../types";

/** The refusals Ready answers, by the `code` the server sent (`lending.PickupRefused`). */
const REFUSALS: Readonly<Record<string, MessageKey>> = {
  not_to_fetch: "pickups.refused.notToFetch",
  not_live: "pickups.refused.notLive",
};

/**
 * A copy put aside for the first in its title's queue (ticket 843), as the
 * desk return, the inbox's put back and its Fill all answer it: "held for
 * SURNAME, I.", with that it is read in the room for a copy on a reading room
 * shelf (ticket 848), and Ready, since the copy is in hand already and need not be
 * walked to the inbox to go on the counter. Ready goes once it answered, and
 * the date it waits until takes its place.
 *
 * The caller keys it by `pickup_id`, so a second copy held drops the first
 * one's Ready rather than carrying its answer over.
 */
export default function HeldFor({ held }: { held: HeldForOut }) {
  const { t, locale } = useTranslation();
  const made = useMakeReady(held.pickup_id);
  return (
    <div className="space-y-2">
      <p role="status">{heldText(held, t, locale)}</p>
      {made.readyUntil === null ? (
        <Button size="sm" disabled={made.isPending} onClick={made.ready}>
          {t("pickups.verb.ready")}
        </Button>
      ) : (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("pickups.readyUntil", {
            date: shortMonthDate(made.readyUntil, locale),
          })}
        </p>
      )}
      {made.error != null && (
        <ErrorState
          error={inReadersWords(made.error, t, REFUSALS)}
          fallback={t("pickups.actionFailed")}
        />
      )}
    </div>
  );
}

/**
 * Who the copy is held for, and, for a copy on a reading room shelf, that it
 * is read in the room: collected, it is lent for the day (ticket 848). Two
 * whole sentences, so neither language's word order is assumed.
 */
function heldText(held: HeldForOut, t: Translate, locale: Locale): string {
  const whom = heldForText(held, t, locale);
  return held.in_building ? `${whom} ${t("desk.heldReadingRoom")}` : whom;
}
