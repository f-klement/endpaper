import { Link, useSearchParams } from "react-router-dom";

import type {
  PublicNumberOut,
  PublicNumbersOut,
} from "../../api/generated/model";
import { useFeatureFlagsState, usePublicNumbersShown } from "../../app/hooks";
import { EmptyState, Spinner } from "../../components";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";
import { Page, PageHeader } from "../components";
import PublicShell from "./components/PublicShell";
import { usePublicNumbers } from "./hooks";

/**
 * "The library in numbers", `/catalogue/numbers` (ticket 930): an ended
 * year's totals from its yearly return, read by anybody while an admin has
 * switched it on. The year is in the address (`?year=`); without one, the
 * newest the server lists. Switched off, an unknown year and a failed read are
 * one "not published", as a public record's kinds of missing are.
 */
export default function NumbersPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const asked = yearOf(params.get("year"));
  const shown = usePublicNumbersShown();
  const { isResolved } = useFeatureFlagsState();
  const read = usePublicNumbers(shown, asked);

  return (
    <PublicShell>
      <Page width="narrow">
        {(isResolved && !shown) || read.isMissing ? (
          <Unpublished />
        ) : read.years === undefined ? (
          <Spinner label={t("common.loading")} />
        ) : read.year === undefined ? (
          <EmptyState icon="chart" title={t("public.numbers.noYear")} />
        ) : (
          <>
            <PageHeader
              icon="chart"
              title={t("public.numbers.title", { year: String(read.year) })}
            />
            <Years
              years={read.years}
              chosen={read.year}
              onYear={(year) => setParams({ year: String(year) })}
            />
            {read.numbers === undefined ? (
              <Spinner label={t("common.loading")} />
            ) : (
              <Totals numbers={read.numbers} />
            )}
          </>
        )}
      </Page>
    </PublicShell>
  );
}

/** A year from the address, or undefined for anything that is not four digits. */
function yearOf(text: string | null): number | undefined {
  return text && /^\d{4}$/.test(text) ? Number(text) : undefined;
}

function Years({
  years,
  chosen,
  onYear,
}: {
  years: number[];
  chosen: number;
  onYear: (year: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <nav
      aria-label={t("public.numbers.years")}
      className="mb-4 flex flex-wrap gap-2 text-sm"
    >
      {years.map((year) => (
        <button
          key={year}
          type="button"
          aria-current={year === chosen ? "page" : undefined}
          onClick={() => onYear(year)}
          className="rounded-lg px-3 py-1 border border-paper-200 aria-[current=page]:bg-accent-100 dark:border-paper-700 dark:aria-[current=page]:bg-accent-900"
        >
          {year}
        </button>
      ))}
    </nav>
  );
}

/** What each published line is called, by the server's key; a key not here is not drawn. */
const LABELS: Readonly<Partial<Record<string, MessageKey>>> = {
  loans: "public.numbers.loans",
  renewals: "public.numbers.renewals",
  active_users: "public.numbers.activeUsers",
  visits: "public.numbers.visits",
  in_house_use: "public.numbers.inHouseUse",
  additions: "public.numbers.additions",
  withdrawals: "public.numbers.withdrawals",
  stock: "public.numbers.stock",
};

function Totals({ numbers }: { numbers: PublicNumbersOut }) {
  const { t, locale } = useTranslation();
  const format = new Intl.NumberFormat(locale);
  const lines = numbers.lines.flatMap((line) => {
    const label = LABELS[line.key];
    return label === undefined ? [] : [{ ...line, label }];
  });
  if (lines.length === 0) {
    return <EmptyState icon="chart" title={t("public.numbers.nothing")} />;
  }
  return (
    <>
      <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-2">
        {lines.map((line) => (
          <div key={line.key} className="contents">
            <dt className="text-paper-700 dark:text-paper-300">
              {t(line.label)}
            </dt>
            <dd className="text-right font-semibold tabular-nums">
              {figure(line, format, t)}
            </dd>
          </div>
        ))}
      </dl>
      {lines.some((line) => !line.complete && line.fewer_than === null) && (
        <p className="mt-4 text-sm text-paper-600 dark:text-paper-400">
          {t("public.numbers.partialHint")}
        </p>
      )}
    </>
  );
}

/**
 * A line's figure: "fewer than N" where it counts too few patrons to show
 * (the server sends `value` 0 then, meaning nothing), a floor where the
 * counting missed part of the year, else the value.
 */
function figure(
  line: PublicNumberOut,
  format: Intl.NumberFormat,
  t: Translate,
): string {
  if (line.fewer_than !== null) {
    return t("public.numbers.fewerThan", {
      value: format.format(line.fewer_than),
    });
  }
  return line.complete
    ? format.format(line.value)
    : t("public.numbers.atLeast", { value: format.format(line.value) });
}

function Unpublished() {
  const { t } = useTranslation();
  return (
    <EmptyState
      icon="chart"
      title={t("public.numbers.unpublished")}
      hint={
        <Link to="/catalogue" className="text-accent-700 dark:text-accent-300">
          {t("public.backToCatalogue")}
        </Link>
      }
    />
  );
}
