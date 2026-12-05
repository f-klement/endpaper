import type { FillableHoldOut } from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";

const QUIET = "text-paper-600 dark:text-paper-400";

interface FillRowProps {
  row: FillableHoldOut;
  busy: boolean;
  onFill: (holdId: number) => void;
}

/**
 * One title on To fill (ticket 843): the copy in, where it stands, the first
 * in its queue, and Fill. A copy on a reading room shelf says so, since
 * collected it is lent for the day (ticket 848). **The card is drawn as the
 * server sends it**: its last four for a member or a station, whole for an
 * admin (Q107).
 */
export default function FillRow({ row, busy, onFill }: FillRowProps) {
  const { t, locale } = useTranslation();
  const shelf = row.in_building ? t("loans.readingRoom") : null;
  const where = [row.collection, row.location, shelf]
    .filter(Boolean)
    .join(" · ");
  const names = [row.surname, row.given_names].filter(Boolean).join(", ");
  const card =
    row.card_number != null
      ? t("pickups.card", { card: row.card_number })
      : t("pickups.cardEnding", { digits: row.card_last_four });
  return (
    <li className="space-y-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <p className="font-medium">
        {row.title}
        {row.author && (
          <span className={`font-normal ${QUIET}`}> · {row.author}</span>
        )}
      </p>
      <p className={`text-sm ${QUIET}`}>
        {where || t("pickups.noShelf")}
        {row.accession && (
          <> · {t("pickups.accession", { accession: row.accession })}</>
        )}
      </p>
      <p className="text-sm">
        {names}
        <span className={QUIET}> · {card}</span>
      </p>
      <p className={`text-xs ${QUIET}`}>
        {t("pickups.inLineSince", {
          date: shortMonthDate(row.placed_at, locale),
        })}
      </p>
      <Button
        size="sm"
        variant="secondary"
        disabled={busy}
        onClick={() => onFill(row.hold_id)}
      >
        {t("pickups.verb.fill")}
      </Button>
    </li>
  );
}
