import {
  InboxTab,
  PickupState,
  type PickupInboxEntryOut,
} from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import type { InboxVerb } from "../types";

/** The verbs each list offers, by the pickup's state; the server refuses any other. */
function verbsFor(tab: InboxTab, state: PickupState): InboxVerb[] {
  if (tab === InboxTab.to_put_back) return ["putBack"];
  if (tab === InboxTab.on_the_counter) return ["cancel"];
  const fetching = state === PickupState.fetching;
  return fetching
    ? ["ready", "notFound", "cancel"]
    : ["fetch", "ready", "notFound", "cancel"];
}

const VERB_LABEL: Record<InboxVerb, MessageKey> = {
  fetch: "pickups.verb.fetch",
  ready: "pickups.verb.ready",
  notFound: "pickups.verb.notFound",
  cancel: "pickups.verb.cancel",
  putBack: "pickups.verb.putBack",
};

/**
 * Who the copy is for, by Q107: a patron's names and card (its last four for
 * a member, whole for an admin), a member's username, or a typed name.
 */
function Borrower({ row }: { row: PickupInboxEntryOut }) {
  const { t } = useTranslation();
  if (row.surname != null) {
    const names = [row.surname, row.given_names].filter(Boolean).join(", ");
    const card =
      row.card_number != null
        ? t("pickups.card", { card: row.card_number })
        : row.card_last_four != null
          ? t("pickups.cardEnding", { digits: row.card_last_four })
          : null;
    return (
      <span>
        {names}
        {card && (
          <span className="text-paper-600 dark:text-paper-400"> · {card}</span>
        )}
      </span>
    );
  }
  return <span>{row.username ?? row.name ?? ""}</span>;
}

interface PickupRowProps {
  row: PickupInboxEntryOut;
  tab: InboxTab;
  busy: boolean;
  onAct: (verb: InboxVerb, pickupId: number) => void;
}

/** One copy on a list: what it is, where it stands, who it is for, and what may be done. */
export default function PickupRow({ row, tab, busy, onAct }: PickupRowProps) {
  const { t, locale } = useTranslation();
  const where = [row.collection, row.location].filter(Boolean).join(" · ");
  return (
    <li className="space-y-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-medium">
          {row.title}
          {row.author && (
            <span className="font-normal text-paper-600 dark:text-paper-400">
              {" "}
              · {row.author}
            </span>
          )}
        </p>
        {row.state === PickupState.fetching && (
          <span className="text-sm text-accent-700 dark:text-accent-200">
            {t("pickups.beingFetched")}
          </span>
        )}
      </div>
      <p className="text-sm text-paper-600 dark:text-paper-300">
        {where || t("pickups.noShelf")}
        {row.accession && (
          <> · {t("pickups.accession", { accession: row.accession })}</>
        )}
      </p>
      <p className="text-sm">
        <Borrower row={row} />
      </p>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {row.expires_at != null && tab === InboxTab.on_the_counter
          ? t("pickups.readyUntil", {
              date: shortMonthDate(row.expires_at, locale),
            })
          : t("pickups.requestedOn", {
              date: shortMonthDate(row.requested_at, locale),
            })}
      </p>
      <div className="flex flex-wrap gap-2">
        {verbsFor(tab, row.state).map((verb) => (
          <Button
            key={verb}
            size="sm"
            variant={verb === "cancel" ? "ghost" : "secondary"}
            disabled={busy}
            onClick={() => onAct(verb, row.id)}
          >
            {t(VERB_LABEL[verb])}
          </Button>
        ))}
      </div>
    </li>
  );
}
