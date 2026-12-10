import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import {
  ReturnSheet,
  type StatisticsReturnOut,
} from "../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { toCsv } from "../../lib/csv";
import { Page, PageHeader } from "../components";
import MappingsForm from "./components/MappingsForm";
import ReturnTable from "./components/ReturnTable";
import {
  saveCsv,
  useReturnMappings,
  useYearlyReturn,
  type UseYearlyReturnResult,
} from "./hooks";
import { csvRows } from "./types";

/**
 * One year's return, for an admin in library mode: the German library
 * statistics (DBS) in the edition of the form the year files, and the ISO 2789
 * core sheet, each line with the value the system computed or the one typed
 * in over it. The page prints, and downloads as CSV, in the forms' order.
 *
 * **The year is in the address** (`?year=`), since the yearly report mail
 * links here for the year it closed; without one, last year.
 */
export default function YearlyReturnPage() {
  const { t, locale } = useTranslation();
  const [params, setParams] = useSearchParams();
  // Read once: a clock read in render is impure, and the year moves once a year.
  const [lastYear] = useState(() => new Date().getFullYear() - 1);
  const year = yearOf(params.get("year")) ?? lastYear;
  const found = useYearlyReturn(year);
  const download = () => {
    if (found.found) {
      saveCsv(
        toCsv(csvRows(found.found, t), locale),
        `yearly-return-${found.found.year}.csv`,
      );
    }
  };
  return (
    <Page width="wide">
      <PageHeader
        icon="chart"
        title={t("yearlyReturn.title", { year: String(year) })}
        actions={
          <div className="flex gap-2 print:hidden">
            <Button size="sm" variant="secondary" onClick={download}>
              {t("yearlyReturn.download")}
            </Button>
            <Button size="sm" onClick={() => window.print()}>
              {t("yearlyReturn.print")}
            </Button>
          </div>
        }
      />
      <div className="flex flex-wrap items-center gap-3 text-sm text-paper-700 dark:text-paper-300 print:hidden">
        <Link to="/statistics" className="text-accent-600 dark:text-accent-400">
          {t("yearlyReturn.back")}
        </Link>
        <YearField
          year={year}
          onYear={(chosen) => setParams({ year: String(chosen) })}
        />
      </div>
      <Body {...found} />
      <MappingsForm />
    </Page>
  );
}

/**
 * The year, typed. **The field holds what is typed until it reads as a year**:
 * bound to the address alone, clearing it or deleting a digit would leave a
 * value that is no year, so the field would snap back and only the arrows
 * would move it.
 * A year the address takes from elsewhere replaces the draft.
 */
function YearField({
  year,
  onYear,
}: {
  year: number;
  onYear: (year: number) => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(String(year));
  const [shown, setShown] = useState(year);
  if (shown !== year) {
    setShown(year);
    setDraft(String(year));
  }
  return (
    <label className="flex items-center gap-2">
      {t("yearlyReturn.year")}
      <input
        type="number"
        className="field w-24"
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
          const chosen = yearOf(event.target.value);
          if (chosen !== null) onYear(chosen);
        }}
      />
    </label>
  );
}

/** A year typed or linked, or null for anything that is not four digits. */
function yearOf(text: string | null): number | null {
  return text && /^\d{4}$/.test(text) ? Number(text) : null;
}

function Body(found: UseYearlyReturnResult) {
  const { t } = useTranslation();
  if (found.isLoading) return <Spinner label={t("yearlyReturn.loading")} />;
  if (found.error || !found.found) {
    return (
      <ErrorState
        error={found.error}
        fallback={t("yearlyReturn.couldNotLoad")}
        onRetry={found.refetch}
      />
    );
  }
  return <Sheets {...found} found={found.found} />;
}

function Sheets({
  found,
  enter,
  remove,
  refused,
  isSaving,
}: UseYearlyReturnResult & { found: StatisticsReturnOut }) {
  const { t } = useTranslation();
  const writes = { enter, remove, isSaving };
  return (
    <>
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("yearlyReturn.edition", {
          edition: String(found.edition),
        })}
        {found.ended ? "" : ` ${t("yearlyReturn.draft")}`}
      </p>
      {refused ? (
        <ErrorState error={refused} fallback={t("yearlyReturn.refused")} />
      ) : null}
      <Unmarked ids={found.unmarked} />
      <ReturnTable
        title={t("yearlyReturn.sheet.dbs")}
        lines={found.lines.filter((line) => line.sheet === ReturnSheet.dbs)}
        currency={found.currency}
        {...writes}
      />
      <ReturnTable
        title={t("yearlyReturn.sheet.iso")}
        lines={found.lines.filter((line) => line.sheet === ReturnSheet.iso)}
        currency={found.currency}
        {...writes}
      />
    </>
  );
}

/**
 * The collections nobody has marked children's or not, which leave DBS 24 and
 * 25 partial (owner, Q346), named so the admin marks them before filing. The
 * return carries ids and the mappings the names, through the same listing the
 * form below marks them in. An id the mappings do not list is a collection
 * deleted since, which no form can mark any more.
 */
function Unmarked({ ids }: { ids: number[] }) {
  const { t } = useTranslation();
  const { mappings } = useReturnMappings();
  if (ids.length === 0) return null;
  const names = new Map(
    mappings?.collections.map(({ id, name }) => [id, name] as const),
  );
  return (
    <div className="rounded-lg border border-paper-300 p-3 text-sm dark:border-paper-700">
      <p>{t("yearlyReturn.unmarked.title")}</p>
      {mappings ? (
        <ul className="list-disc pl-5">
          {ids.map((id) => (
            <li key={id}>
              {names.get(id) ?? t("yearlyReturn.unmarked.deleted")}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
