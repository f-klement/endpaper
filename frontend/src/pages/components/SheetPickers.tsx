import { useId, type ReactNode } from "react";

import type {
  LabelStockOut,
  PrinterProfileOut,
} from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import { errorText } from "../../components/ErrorState";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";

/**
 * What the reader has set of the sheet: which one, which printer, and where
 * on it to start. A stock left unset is the first on offer.
 */
export interface SheetForm {
  stock?: string;
  /** A printer profile's name; empty or unset prints where the sheet says. */
  profile?: string;
  /** As typed: the slot to start from, counted from one. */
  position: string;
}

export const FRESH_SHEET: SheetForm = { position: "1" };

/** The sheet form read against what is on offer. */
export interface Sheet {
  stock: LabelStockOut | undefined;
  /** Null where no profile is chosen, or the chosen one is gone. */
  profile: string | null;
  /** Null where the typed position names no slot on the sheet. */
  startAt: number | null;
}

/** The sheet form read against the stocks and profiles on offer. */
export function sheetOf(
  form: SheetForm,
  stocks: readonly LabelStockOut[],
  profiles: readonly PrinterProfileOut[],
): Sheet {
  const stock = stocks.find((one) => one.name === form.stock) ?? stocks[0];
  return {
    stock,
    profile: profiles.find((one) => one.name === form.profile)?.name ?? null,
    startAt: slotOf(form.position, stock),
  };
}

/**
 * The zero based slot a typed start position names, or null where it names
 * none on this sheet. The reader counts from one, as a sheet is counted.
 */
function slotOf(
  typed: string,
  stock: LabelStockOut | undefined,
): number | null {
  if (stock === undefined || !/^\d+$/.test(typed.trim())) return null;
  const position = Number(typed);
  return position >= 1 && position <= stock.per_sheet ? position - 1 : null;
}

/** A typed start position that names no slot on the chosen sheet. */
function outOfRange(sheet: Sheet): boolean {
  return sheet.stock !== undefined && sheet.startAt === null;
}

/**
 * What the pickers call the sheet and the slots on it, which a job names for
 * what it prints: a sheet of cards to cut is no label sheet to the reader.
 */
export interface SheetWords {
  stock: MessageKey;
  startAt: MessageKey;
  /** Takes `{count}`, the slots on the sheet. */
  startAtOutOfRange: MessageKey;
}

export const LABEL_SHEET_WORDS: SheetWords = {
  stock: "labels.stock",
  startAt: "labels.startAt",
  startAtOutOfRange: "labels.startAtOutOfRange",
};

interface SheetPickersProps {
  form: SheetForm;
  sheet: Sheet;
  stocks: readonly LabelStockOut[];
  profiles: readonly PrinterProfileOut[];
  words: SheetWords;
  onChange: (change: Partial<SheetForm>) => void;
}

/**
 * The sheet, the printer and the start position: the three choices every
 * print job here makes, a label job and a card job alike, since both doors
 * take the same stocks, profiles and start rule (`routers.labels.sheet`).
 */
export default function SheetPickers({
  form,
  sheet,
  stocks,
  profiles,
  words,
  onChange,
}: SheetPickersProps) {
  const { t } = useTranslation();
  // Its own id, so the hint names the field it belongs to wherever it is drawn.
  const hintId = useId();
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <Choice label={t(words.stock)}>
          <select
            value={sheet.stock?.name ?? ""}
            onChange={(event) => onChange({ stock: event.target.value })}
            className="field"
          >
            {stocks.map((one) => (
              <option key={one.name} value={one.name}>
                {t("labels.stockOption", {
                  name: one.name,
                  count: one.per_sheet,
                  width: one.label_width_mm,
                  height: one.label_height_mm,
                })}
              </option>
            ))}
          </select>
        </Choice>
        <ProfileChoice
          profiles={profiles}
          chosen={form.profile}
          onChange={onChange}
        />
        <Choice label={t(words.startAt)}>
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={sheet.stock?.per_sheet}
            value={form.position}
            onChange={(event) => onChange({ position: event.target.value })}
            aria-invalid={outOfRange(sheet)}
            aria-describedby={hintId}
            className="field"
          />
        </Choice>
      </div>
      <p id={hintId} className="text-xs">
        {outOfRange(sheet)
          ? t(words.startAtOutOfRange, {
              count: sheet.stock?.per_sheet ?? 0,
            })
          : t("labels.startAtHint")}
      </p>
    </>
  );
}

/** The printer to correct for; not drawn where the library keeps no profile. */
function ProfileChoice({
  profiles,
  chosen,
  onChange,
}: {
  profiles: readonly PrinterProfileOut[];
  chosen: string | undefined;
  onChange: (change: Partial<SheetForm>) => void;
}) {
  const { t } = useTranslation();
  if (profiles.length === 0) return null;
  return (
    <Choice label={t("labels.profile")}>
      <select
        value={chosen ?? ""}
        onChange={(event) => onChange({ profile: event.target.value })}
        className="field"
      >
        <option value="">{t("labels.noProfile")}</option>
        {profiles.map((one) => (
          <option key={one.name} value={one.name}>
            {one.name}
          </option>
        ))}
      </select>
    </Choice>
  );
}

/** One labelled field of a print dialog. */
export function Choice({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
        {label}
      </span>
      {children}
    </label>
  );
}

/**
 * A print door's refusal in the reader's language. A 429 says when to try
 * again, from its `Retry-After`; anything else is the house error text.
 */
export function printErrorText(
  error: unknown,
  fallback: string,
  t: Translate,
): string {
  if (error instanceof ApiError && error.status === 429)
    return t("labels.tooMany", { seconds: error.retryAfter ?? 60 });
  return errorText(error, fallback, t);
}
