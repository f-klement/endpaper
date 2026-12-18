import type {
  RefusedRequestOut,
  RefusedRequestReason,
} from "../../api/generated/model";
import { useTranslation, type MessageKey } from "../../i18n";
import { numericDate } from "../../lib/date";

/** Why each refusal filed nothing, in words that address nobody: the holder and the desk read the same. */
const REFUSAL_TEXT: Record<RefusedRequestReason, MessageKey> = {
  card_expired: "refusedRequests.card_expired",
  patron_blocked: "refusedRequests.patron_blocked",
  fee_blocked: "refusedRequests.fee_blocked",
  request_limit: "refusedRequests.request_limit",
  already_requested: "refusedRequests.already_requested",
  already_has_it: "refusedRequests.already_has_it",
  not_holdable: "refusedRequests.not_holdable",
  no_copy_in: "refusedRequests.no_copy_in",
};

/**
 * The requests a card typed at a Lectern filed nothing for (Q291), newest
 * first as the server sends them: the title, the day, and why. On the
 * holder's card and on the staff record alike; the caller draws the heading.
 * A title the staff viewer's shelf does not show comes with none.
 */
export default function RefusedRequests({
  refused,
}: {
  refused: RefusedRequestOut[];
}) {
  const { t, locale } = useTranslation();
  return (
    <ul className="space-y-1">
      {/* Keyed by what the row says, never its place: a refetch puts a newer
          refusal on top, and an index key would hand each line its neighbour's. */}
      {refused.map((row) => (
        <li
          key={`${row.refused_at}-${row.refusal}-${row.title ?? ""}`}
          className="text-sm"
        >
          <span className="font-medium text-paper-900 dark:text-paper-100">
            {row.title ?? t("refusedRequests.unseen")}
          </span>{" "}
          <span className="text-paper-600 dark:text-paper-400">
            {t("refusedRequests.line", {
              date: numericDate(row.refused_at, locale),
              why: t(REFUSAL_TEXT[row.refusal]),
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}
