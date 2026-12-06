import { useState, type FormEvent } from "react";
import { ApiError } from "../../../api/mutator";
import type { StatisticsVisitMonthOut } from "../../../api/generated/model";
import { Button, ErrorState, Spinner, errorText } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { monthName, numericDate } from "../../../lib/date";
import { useVisits } from "../hooks";

/** The refusals the server names by code, each in the reader's language. */
const REFUSALS: ReadonlyMap<string, MessageKey> = new Map<string, MessageKey>([
  ["month_counted_whole", "libraryStats.visits.countedWhole"],
  ["month_counted_by_day", "libraryStats.visits.countedByDay"],
]);

/**
 * The hours tab's hand entry, an admin's alone: the visits counted at the
 * door, typed in per day or per whole month, or read from a door counter's
 * file. **A month is counted one way**: the server refuses a day in a month
 * typed in whole, and a whole total for a month holding days, and the
 * refusal is shown by its code.
 */
export default function VisitsEntry({ thisYear }: { thisYear: number }) {
  const { t } = useTranslation();
  const [year, setYear] = useState(thisYear);
  const visits = useVisits(year);
  return (
    <section className="flex flex-col gap-3 text-sm">
      <h2 className="font-medium">{t("libraryStats.visits.title")}</h2>
      <label className="flex items-center gap-2">
        {t("libraryStats.visits.year")}
        <input
          type="number"
          className="field w-24"
          min={1900}
          max={thisYear}
          value={year}
          onChange={(event) => {
            const chosen = Number(event.target.value);
            if (Number.isInteger(chosen) && chosen >= 1900) setYear(chosen);
          }}
        />
      </label>
      <Months visits={visits} />
      <DayForm visits={visits} />
      <MonthForm visits={visits} />
      <ImportForm visits={visits} />
      <Outcome visits={visits} />
    </section>
  );
}

type Visits = ReturnType<typeof useVisits>;

function Months({ visits }: { visits: Visits }) {
  const { t, locale } = useTranslation();
  if (visits.isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (visits.error || !visits.year) {
    return (
      <ErrorState
        error={visits.error}
        fallback={t("libraryStats.couldNotLoad")}
      />
    );
  }
  const written = new Intl.NumberFormat(locale);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left">
        <thead>
          <tr>
            <th className="px-2">{t("libraryStats.visits.month")}</th>
            <th className="px-2 text-right">
              {t("libraryStats.visits.whole")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.visits.daysCounted")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.visits.counted")}
            </th>
            <th className="px-2" />
          </tr>
        </thead>
        <tbody>
          {visits.year.months.map((entry) => (
            <MonthRow
              key={entry.month}
              entry={entry}
              name={monthName(entry.month, locale)}
              written={written}
              onRemove={() => visits.removeMonth(entry.month)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MonthRow({
  entry,
  name,
  written,
  onRemove,
}: {
  entry: StatisticsVisitMonthOut;
  name: string;
  written: Intl.NumberFormat;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  // Written above the child, as in `Outcome`: `days` is a count here.
  const dayCount = written.format(entry.days);
  return (
    <tr>
      <td className="px-2">{name}</td>
      <td className="px-2 text-right tabular-nums">
        {entry.whole === null
          ? t("libraryStats.visits.notWhole")
          : written.format(entry.whole)}
      </td>
      <td className="px-2 text-right tabular-nums">{dayCount}</td>
      <td className="px-2 text-right tabular-nums">
        {written.format(entry.counted)}
      </td>
      <td className="px-2">
        {entry.whole !== null && (
          <Button
            variant="secondary"
            size="sm"
            aria-label={t("libraryStats.visits.removeMonth", { month: name })}
            onClick={onRemove}
          >
            {t("libraryStats.visits.remove")}
          </Button>
        )}
      </td>
    </tr>
  );
}

/** A count typed into a field, or null where it is not a whole number. */
function countIn(text: string): number | null {
  return /^\d+$/.test(text.trim()) ? Number(text.trim()) : null;
}

function DayForm({ visits }: { visits: Visits }) {
  const { t } = useTranslation();
  const [day, setDay] = useState("");
  const [count, setCount] = useState("");
  const typed = countIn(count);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (day && typed !== null) visits.enterDay(day, typed);
  };
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={submit}>
      <fieldset className="contents">
        <legend className="w-full">{t("libraryStats.visits.dayForm")}</legend>
        <label className="flex flex-col gap-1">
          {t("libraryStats.visits.day")}
          <input
            type="date"
            className="field w-auto"
            value={day}
            onChange={(event) => setDay(event.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1">
          {t("libraryStats.visits.count")}
          <input
            inputMode="numeric"
            className="field w-28"
            value={count}
            onChange={(event) => setCount(event.target.value)}
          />
        </label>
        <Button
          type="submit"
          disabled={!day || typed === null || visits.isSaving}
        >
          {t("libraryStats.visits.save")}
        </Button>
        <Button
          variant="secondary"
          disabled={!day || visits.isSaving}
          onClick={() => visits.removeDay(day)}
        >
          {t("libraryStats.visits.removeDay")}
        </Button>
      </fieldset>
    </form>
  );
}

function MonthForm({ visits }: { visits: Visits }) {
  const { t, locale } = useTranslation();
  const [month, setMonth] = useState(1);
  const [count, setCount] = useState("");
  const typed = countIn(count);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (typed !== null) visits.enterMonth(month, typed);
  };
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={submit}>
      <fieldset className="contents">
        <legend className="w-full">{t("libraryStats.visits.monthForm")}</legend>
        <label className="flex flex-col gap-1">
          {t("libraryStats.visits.month")}
          <select
            className="field w-auto"
            value={month}
            onChange={(event) => setMonth(Number(event.target.value))}
          >
            {Array.from({ length: 12 }, (_, index) => (
              <option key={index} value={index + 1}>
                {monthName(index + 1, locale)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          {t("libraryStats.visits.count")}
          <input
            inputMode="numeric"
            className="field w-28"
            value={count}
            onChange={(event) => setCount(event.target.value)}
          />
        </label>
        <Button type="submit" disabled={typed === null || visits.isSaving}>
          {t("libraryStats.visits.save")}
        </Button>
      </fieldset>
    </form>
  );
}

function ImportForm({ visits }: { visits: Visits }) {
  const { t } = useTranslation();
  return (
    <label className="flex flex-col gap-1">
      {t("libraryStats.visits.import")}
      <span className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryStats.visits.importHint")}
      </span>
      <input
        type="file"
        accept=".csv,.txt,text/csv,text/plain"
        disabled={visits.isSaving}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) visits.importFile(file);
          event.target.value = "";
        }}
      />
    </label>
  );
}

/** What the last write did: a file's days set, or why it was refused. */
function Outcome({ visits }: { visits: Visits }) {
  const { t, locale } = useTranslation();
  if (visits.refused) {
    const code =
      visits.refused instanceof ApiError ? visits.refused.code : undefined;
    const known = code === undefined ? undefined : REFUSALS.get(code);
    return (
      <p role="alert" className="text-danger-700 dark:text-danger-300">
        {known
          ? t(known)
          : errorText(visits.refused, t("libraryStats.visits.couldNotSave"), t)}
      </p>
    );
  }
  const imported = visits.imported;
  if (!imported) return null;
  // Written above the child: `days` is a count here, and the house rule reads
  // the name as the dated field it is elsewhere in the schema (ClosedDaysOut).
  const count = new Intl.NumberFormat(locale).format(imported.days);
  return (
    <p role="status">
      {t("libraryStats.visits.imported", {
        days: count,
        first: numericDate(imported.first, locale),
        last: numericDate(imported.last, locale),
      })}
    </p>
  );
}
