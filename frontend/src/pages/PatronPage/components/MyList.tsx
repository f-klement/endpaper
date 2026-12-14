import type { PatronListedOut } from "../../../api/generated/model";
import { ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import { usePatronOwnList, type UsePatronListResult } from "../hooks";

const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-paper-600 dark:text-paper-400";
const QUIET = "text-sm text-paper-600 dark:text-paper-400";

/**
 * The signed in patron's own private list (ticket 886): each title kept, its
 * author and the day it was kept, with a button taking it off. **Title and
 * author only**, which is all the server sends: never which copy named it.
 * Drawn once the list is in, as the waiting list is.
 */
export default function MyList({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const list = usePatronOwnList(signedIn);
  if (list.titles === undefined) {
    return list.error != null ? (
      <ErrorState error={list.error} fallback={t("patron.list.couldNotLoad")} />
    ) : null;
  }
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.list.title")}</h3>
      {list.titles.length === 0 ? (
        <p className={QUIET}>{t("patron.list.none")}</p>
      ) : (
        <ul className="space-y-3">
          {list.titles.map((entry) => (
            <Kept key={entry.id} list={list} entry={entry} />
          ))}
        </ul>
      )}
    </section>
  );
}

/**
 * One title on the list. Taking it off is one tap: the record in the
 * catalogue puts it back as easily.
 */
function Kept({
  list,
  entry,
}: {
  list: UsePatronListResult;
  entry: PatronListedOut;
}) {
  const { t, locale } = useTranslation();
  return (
    <li className="space-y-1">
      <p className="text-sm">
        <span className="font-semibold text-paper-900 dark:text-paper-100">
          {entry.title}
        </span>
        {entry.author && (
          <span className="block text-paper-700 dark:text-paper-300">
            {entry.author}
          </span>
        )}
      </p>
      <p className={QUIET}>
        {t("patron.list.kept", {
          date: longMonthDate(entry.added_at, locale),
        })}
      </p>
      <button
        type="button"
        onClick={() => list.remove(entry.id)}
        disabled={list.removingId !== null}
        aria-label={t("patron.list.removeTitle", { title: entry.title })}
        className="px-3 py-1.5 rounded-lg border border-paper-200 text-sm font-semibold text-paper-800 hover:bg-paper-50 dark:border-paper-700 dark:text-paper-100 dark:hover:bg-paper-800"
      >
        {list.removingId === entry.id
          ? t("patron.list.removing")
          : t("patron.list.remove")}
      </button>
      {list.removeFailedId === entry.id && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t("patron.list.couldNotRemove")}
        </p>
      )}
    </li>
  );
}
