/**
 * Today's opening hours, read off the library's table and a date.
 *
 * **The date is the caller's, never read here.** The terminal picks today by
 * its own clock, since it stands in the building, so the caller passes the
 * moment it means and a test passes a fixed one.
 */
import type {
  DatedHours,
  Locale,
  OpeningHours,
  OpeningSpan,
} from "../api/generated/model";
import type { Translate } from "../i18n";
import { wallClock } from "./date";

/** The week as the API keys it, Monday first. */
export const WEEKDAYS = [
  "mon",
  "tue",
  "wed",
  "thu",
  "fri",
  "sat",
  "sun",
] as const;

export type Weekday = (typeof WEEKDAYS)[number];

/** `YYYY-MM-DD` of the day `when` falls on where this browser is. */
export function localDay(when: Date): string {
  const month = String(when.getMonth() + 1).padStart(2, "0");
  const day = String(when.getDate()).padStart(2, "0");
  return `${when.getFullYear()}-${month}-${day}`;
}

/** The key of the weekday `when` falls on where this browser is. */
export function weekdayOf(when: Date): Weekday {
  // `getDay` counts from Sunday; the API's week starts on a Monday. The
  // fallback is unreachable and only answers the indexed access type.
  return WEEKDAYS[(when.getDay() + 6) % 7] ?? "mon";
}

/**
 * The spans the library is open on the day `when` falls on: the dated
 * exception for that day where there is one, the weekday's otherwise. Empty
 * means closed; `null` means no table was entered.
 */
export function hoursOn(
  hours: OpeningHours | null | undefined,
  when: Date,
): readonly OpeningSpan[] | null {
  if (!hours) return null;
  const day = localDay(when);
  const exception = hours.exceptions?.find((each) => each.on === day);
  if (exception) return exception.spans ?? [];
  return hours.week[weekdayOf(when)] ?? [];
}

/**
 * The line a reader sees: "Open today 9:00 AM to 1:00 PM, 2:00 PM to 6:00 PM",
 * or "Closed today". `null` where no table was entered, so the caller hides
 * the line.
 */
export function todayLine(
  hours: OpeningHours | null | undefined,
  when: Date,
  locale: Locale,
  t: Translate,
): string | null {
  const spans = hoursOn(hours, when);
  if (spans === null) return null;
  if (spans.length === 0) return t("openingHours.closedToday");
  const listed = spans
    .map((span) =>
      t("openingHours.span", {
        opens: wallClock(span.opens, locale),
        closes: wallClock(span.closes, locale),
      }),
    )
    .join(", ");
  return t("openingHours.openToday", { spans: listed });
}

/** What is wrong with a day's spans, as a row names it. */
export type SpanFault = "closesFirst" | "overlap";

/**
 * Why the server would refuse one day's spans, as `schemas/library.py` does:
 * a span that closes as or before it opens, or two spans that overlap. `null`
 * where it would not. A courtesy before saving, so the row is marked in the
 * admin's language; the server stays the authority.
 *
 * A time not yet typed is no fault here: the field is `required`, so the form
 * refuses it itself.
 */
export function spanFault(spans: readonly OpeningSpan[]): SpanFault | null {
  const typed = spans.filter((span) => span.opens !== "" && span.closes !== "");
  if (typed.some((span) => span.closes <= span.opens)) return "closesFirst";
  // `HH:MM` on both sides, so comparing as strings compares as times.
  const ordered = typed.toSorted((a, b) => (a.opens < b.opens ? -1 : 1));
  const overlaps = ordered.some(
    (span, at) => at > 0 && span.opens < (ordered[at - 1]?.closes ?? ""),
  );
  return overlaps ? "overlap" : null;
}

/** The dates given to more than one exception, which the server refuses. */
export function repeatedDays(
  exceptions: readonly DatedHours[],
): ReadonlySet<string> {
  const seen = new Set<string>();
  const repeated = new Set<string>();
  for (const exception of exceptions) {
    if (seen.has(exception.on)) repeated.add(exception.on);
    seen.add(exception.on);
  }
  repeated.delete("");
  return repeated;
}

/** Whether the server would refuse the table for a fault a row can show. */
export function refusesTable(hours: OpeningHours | null): boolean {
  if (!hours) return false;
  const exceptions = hours.exceptions ?? [];
  const days = [
    ...WEEKDAYS.map((day) => hours.week[day] ?? []),
    ...exceptions.map((exception) => exception.spans ?? []),
  ];
  return (
    days.some((spans) => spanFault(spans) !== null) ||
    repeatedDays(exceptions).size > 0
  );
}
