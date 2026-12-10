import {
  ReturnMark,
  ReturnSheet,
  ReturnUnit,
  ReturnWhy,
  type StatisticsReturnLineOut,
  type StatisticsReturnOut,
} from "../../api/generated/model";
import { en, type MessageKey, type Translate } from "../../i18n";
import type { CsvCell } from "../../lib/csv";

export const MARK_NAMES: Record<ReturnMark, MessageKey> = {
  [ReturnMark.computed]: "yearlyReturn.mark.computed",
  [ReturnMark.entered]: "yearlyReturn.mark.entered",
  [ReturnMark.not_available]: "yearlyReturn.mark.notAvailable",
};

export const WHY_NAMES: Record<ReturnWhy, MessageKey> = {
  [ReturnWhy.by_hand]: "yearlyReturn.why.byHand",
  [ReturnWhy.no_year_end]: "yearlyReturn.why.noYearEnd",
  [ReturnWhy.not_counted]: "yearlyReturn.why.notCounted",
};

export const UNIT_NAMES: Record<ReturnUnit, MessageKey> = {
  [ReturnUnit.count]: "yearlyReturn.unit.count",
  [ReturnUnit.hours]: "yearlyReturn.unit.hours",
  [ReturnUnit.money]: "yearlyReturn.unit.money",
  [ReturnUnit.square_metres]: "yearlyReturn.unit.squareMetres",
  [ReturnUnit.fte]: "yearlyReturn.unit.fte",
  [ReturnUnit.yes_no]: "yearlyReturn.unit.yesNo",
};

export const SHEET_NAMES: Record<ReturnSheet, MessageKey> = {
  [ReturnSheet.dbs]: "yearlyReturn.sheet.dbs",
  [ReturnSheet.iso]: "yearlyReturn.sheet.iso",
};

/** The DBS form's sections, by the numeral the server sends. */
const SECTION_NAMES: Record<string, MessageKey> = {
  I: "yearlyReturn.section.I",
  II: "yearlyReturn.section.II",
  III: "yearlyReturn.section.III",
  IV: "yearlyReturn.section.IV",
  V: "yearlyReturn.section.V",
  VI: "yearlyReturn.section.VI",
};

function isMessageKey(key: string): key is MessageKey {
  return Object.hasOwn(en, key);
}

/**
 * A line's name. The server sends what a line counts as a label, and an edition
 * of the form newer than this page names a line it has no message for: that
 * line shows its label rather than nothing.
 */
export function lineName(label: string, t: Translate): string {
  const key = `yearlyReturn.line.${label}`;
  return isMessageKey(key) ? t(key) : label;
}

/** A section's heading, or the numeral where a newer edition adds one. */
export function sectionName(section: string, t: Translate): string {
  const key = SECTION_NAMES[section];
  return key ? `${section}. ${t(key)}` : section;
}

/** Hundredths: a full time equivalent of 2.5 is sent and typed in as 250. */
const FTE_SCALE = 100;

/** A value as the screen shows it, in its line's unit. */
export function shownValue(
  value: number,
  unit: ReturnUnit,
  locale: string,
  currency: string | null,
  t: Translate,
): string {
  if (unit === ReturnUnit.yes_no) {
    return t(value ? "yearlyReturn.yes" : "yearlyReturn.no");
  }
  if (unit === ReturnUnit.fte) {
    return new Intl.NumberFormat(locale, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value / FTE_SCALE);
  }
  if (unit === ReturnUnit.money && currency) {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
      minimumFractionDigits: 0,
    }).format(value);
  }
  return new Intl.NumberFormat(locale).format(value);
}

/**
 * What an admin typed, in the unit the server counts, or null for nothing a
 * line takes: a whole number, a full time equivalent to two places with a
 * point or a comma, or 1 or 0 for yes or no.
 */
export function typedValue(text: string, unit: ReturnUnit): number | null {
  const trimmed = text.trim();
  if (unit === ReturnUnit.fte) {
    if (!/^\d+([.,]\d{1,2})?$/.test(trimmed)) return null;
    return Math.round(Number(trimmed.replace(",", ".")) * FTE_SCALE);
  }
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (unit === ReturnUnit.yes_no && value > 1) return null;
  return Number.isSafeInteger(value) ? value : null;
}

/** What a line's mark says: how its value came, and why none came. */
export function markText(line: StatisticsReturnLineOut, t: Translate): string {
  if (line.mark === ReturnMark.not_available && line.why) {
    return t(WHY_NAMES[line.why]);
  }
  const mark = t(MARK_NAMES[line.mark]);
  return line.mark === ReturnMark.computed && !line.complete
    ? `${mark}, ${t("yearlyReturn.partial")}`
    : mark;
}

/**
 * The return as CSV rows in the forms' order, the header first: each value as
 * a number in its unit, a full time equivalent in whole posts, yes and no in
 * words, an empty cell where the line holds no value yet.
 */
export function csvRows(found: StatisticsReturnOut, t: Translate): CsvCell[][] {
  const header = [
    t("yearlyReturn.csv.sheet"),
    t("yearlyReturn.position"),
    t("yearlyReturn.line"),
    t("yearlyReturn.value"),
    t("yearlyReturn.unit"),
    t("yearlyReturn.mark"),
  ];
  const rows = found.lines.map((line): CsvCell[] => [
    t(SHEET_NAMES[line.sheet]),
    line.sheet === ReturnSheet.dbs ? line.key : "",
    lineName(line.label, t),
    csvValue(line, t),
    line.unit === ReturnUnit.money && found.currency
      ? found.currency
      : t(UNIT_NAMES[line.unit]),
    markText(line, t),
  ]);
  return [header, ...rows];
}

function csvValue(line: StatisticsReturnLineOut, t: Translate): CsvCell {
  if (line.value === null) return null;
  if (line.unit === ReturnUnit.yes_no) {
    return t(line.value ? "yearlyReturn.yes" : "yearlyReturn.no");
  }
  return line.unit === ReturnUnit.fte ? line.value / FTE_SCALE : line.value;
}
