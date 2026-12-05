import { useState } from "react";

import type { PatronFoundOut } from "../../../api/generated/model";
import { EmptyState, ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { SearchBar } from "../../components";
import { hasExpired, patronListName } from "../../types";
import { useDeskPatronSearch } from "../../hooks";
import PatronRecord from "./PatronRecord";

/**
 * A member's search for the patron in front of them (Q138), in library mode.
 *
 * **Narrower than the admin's register on purpose**: the name, the whole card
 * or its last four, never an email, and a row shows the card's tail alone. The
 * server decides all of it; this draws what it sends. There is no next page:
 * a capped answer says to narrow the term. A match's name opens its staff
 * record, which a member reads and adds a note to.
 */
export default function DeskSearch() {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const [opened, setOpened] = useState<PatronFoundOut | null>(null);
  const search = useDeskPatronSearch(term);

  return (
    <>
      <p className="text-sm text-paper-600 mb-4 dark:text-paper-400">
        {t("patrons.desk.explain")}
      </p>
      <div className="mb-4">
        <SearchBar
          onSearch={setTerm}
          label={t("patrons.search")}
          placeholder={t("patrons.desk.searchPlaceholder")}
        />
      </div>
      <Found search={search} onOpen={setOpened} />
      {opened !== null && (
        <PatronRecord
          patronId={opened.id}
          name={patronListName(opened)}
          isAdmin={false}
          onClose={() => setOpened(null)}
        />
      )}
    </>
  );
}

/** The hint before a search, the load error, no match, or a row per patron. */
function Found({
  search,
  onOpen,
}: {
  search: ReturnType<typeof useDeskPatronSearch>;
  onOpen: (patron: PatronFoundOut) => void;
}) {
  const { t } = useTranslation();
  if (!search.hasTerm) {
    return <EmptyState icon="search" title={t("patrons.desk.searchHint")} />;
  }
  if (search.isLoading) return <Spinner label={t("common.loading")} />;
  if (search.error != null) {
    return (
      <ErrorState
        error={search.error}
        fallback={t("patrons.couldNotLoad")}
        onRetry={search.refetch}
      />
    );
  }
  if (search.patrons.length === 0) {
    return <EmptyState icon="search" title={t("patrons.noMatch")} />;
  }
  return (
    <>
      <ul className="grid gap-2">
        {search.patrons.map((patron) => (
          <FoundRow
            key={patron.id}
            patron={patron}
            today={search.today}
            onOpen={() => onOpen(patron)}
          />
        ))}
      </ul>
      {search.more && (
        <p className="text-xs text-paper-600 mt-3 dark:text-paper-400">
          {t("patrons.desk.more")}
        </p>
      )}
    </>
  );
}

/**
 * One match: the name, the card's tail and whether the registration holds, in
 * words rather than by colour alone.

 *
 * **The name is a button, not a link**: the record opens over the search, so
 * the term and its matches are still there once it closes.
 */
function FoundRow({
  patron,
  today,
  onOpen,
}: {
  patron: PatronFoundOut;
  today: string;
  onOpen: () => void;
}) {
  const { t, locale } = useTranslation();
  const expired = hasExpired(patron, today);
  return (
    <li className="bg-paper-0 border border-paper-200 rounded-2xl px-4 py-3 dark:bg-paper-900 dark:border-paper-700">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <button
          type="button"
          onClick={onOpen}
          aria-label={t("patronRecord.openFor", {
            name: patronListName(patron),
          })}
          className="font-semibold text-left text-paper-900 hover:underline dark:text-paper-100"
        >
          {patronListName(patron)}
        </button>
        <span className="text-xs font-mono text-paper-600 dark:text-paper-400">
          {t("patrons.desk.cardTail", { digits: patron.card_last_four })}
        </span>
      </div>
      <p
        className={
          expired
            ? "text-xs font-medium text-danger-600 mt-1 dark:text-danger-300"
            : "text-xs text-paper-600 mt-1 dark:text-paper-400"
        }
      >
        {patron.expires_on == null
          ? t("patrons.noExpiry")
          : t(expired ? "patrons.expiredOn" : "patrons.validUntil", {
              date: numericDate(patron.expires_on, locale),
            })}
      </p>
    </li>
  );
}
