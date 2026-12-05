import {
  StatisticsComparison,
  StatisticsPeriod,
  type StatisticsSpanOut,
} from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import type { PeriodChoice } from "../types";

const PERIODS: { period: StatisticsPeriod; label: MessageKey }[] = [
  { period: StatisticsPeriod.day, label: "libraryStats.period.day" },
  { period: StatisticsPeriod.week, label: "libraryStats.period.week" },
  { period: StatisticsPeriod.month, label: "libraryStats.period.month" },
  { period: StatisticsPeriod.quarter, label: "libraryStats.period.quarter" },
  { period: StatisticsPeriod.year, label: "libraryStats.period.year" },
  { period: StatisticsPeriod.custom, label: "libraryStats.period.custom" },
];

const COMPARISONS: { comparison: StatisticsComparison; label: MessageKey }[] = [
  {
    comparison: StatisticsComparison.previous,
    label: "libraryStats.comparison.previous",
  },
  {
    comparison: StatisticsComparison.last_year,
    label: "libraryStats.comparison.lastYear",
  },
  {
    comparison: StatisticsComparison.none,
    label: "libraryStats.comparison.none",
  },
];

/**
 * The ISO day `days` away from `iso`.
 *
 * Computed at noon UTC, so no zone's offset can carry the day across midnight.
 */
export function dayBeside(iso: string, days: number): string {
  const moved = new Date(`${iso}T12:00:00Z`);
  moved.setUTCDate(moved.getUTCDate() + days);
  return moved.toISOString().slice(0, 10);
}

interface PeriodBarProps {
  choice: PeriodChoice;
  /** The period the server read, once it has answered; steps move from it. */
  span: StatisticsSpanOut | undefined;
  onChange: (choice: PeriodChoice) => void;
}

/**
 * Which span the page reads, and what it is set beside.
 *
 * A calendar period steps back and forward by the day either side of the span
 * the server answered with, since the server is what knows the library's zone
 * and where a week starts. A custom period takes its two days instead.
 */
export default function PeriodBar({ choice, span, onChange }: PeriodBarProps) {
  const { t, locale } = useTranslation();
  const isCustom = choice.period === StatisticsPeriod.custom;
  return (
    <div className="card p-3 mb-6 flex flex-col gap-3">
      <div
        role="group"
        aria-label={t("libraryStats.periodLabel")}
        className="flex flex-wrap gap-1.5"
      >
        {PERIODS.map(({ period, label }) => (
          <Button
            key={period}
            size="sm"
            variant={period === choice.period ? "primary" : "secondary"}
            aria-pressed={period === choice.period}
            onClick={() => onChange({ ...choice, period, on: null })}
          >
            {t(label)}
          </Button>
        ))}
      </div>
      {isCustom ? (
        <CustomDays choice={choice} onChange={onChange} />
      ) : (
        span && (
          <Stepper
            label={`${shortMonthDate(span.start, locale)} ${t("libraryStats.to")} ${shortMonthDate(span.last, locale)}`}
            onBack={() =>
              onChange({ ...choice, on: dayBeside(span.start, -1) })
            }
            onForward={() =>
              onChange({ ...choice, on: dayBeside(span.last, 1) })
            }
          />
        )
      )}
      <label className="flex items-center gap-2 text-sm text-paper-700 dark:text-paper-300">
        {t("libraryStats.comparisonLabel")}
        <select
          className="field w-auto"
          value={choice.comparison}
          onChange={(event) =>
            onChange({
              ...choice,
              comparison: event.target.value as StatisticsComparison,
            })
          }
        >
          {COMPARISONS.map(({ comparison, label }) => (
            <option key={comparison} value={comparison}>
              {t(label)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

interface StepperProps {
  label: string;
  onBack: () => void;
  onForward: () => void;
}

function Stepper({ label, onBack, onForward }: StepperProps) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-2">
      <Button size="sm" variant="ghost" onClick={onBack}>
        {t("libraryStats.earlier")}
      </Button>
      <span className="text-sm font-medium text-paper-800 tabular-nums dark:text-paper-200">
        {label}
      </span>
      <Button size="sm" variant="ghost" onClick={onForward}>
        {t("libraryStats.later")}
      </Button>
    </div>
  );
}

interface CustomDaysProps {
  choice: PeriodChoice;
  onChange: (choice: PeriodChoice) => void;
}

function CustomDays({ choice, onChange }: CustomDaysProps) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm text-paper-700 dark:text-paper-300">
      <label className="flex items-center gap-2">
        {t("libraryStats.from")}
        <input
          type="date"
          className="field w-auto"
          value={choice.start}
          onChange={(event) =>
            onChange({ ...choice, start: event.target.value })
          }
        />
      </label>
      <label className="flex items-center gap-2">
        {t("libraryStats.until")}
        <input
          type="date"
          className="field w-auto"
          value={choice.last}
          onChange={(event) =>
            onChange({ ...choice, last: event.target.value })
          }
        />
      </label>
    </div>
  );
}
