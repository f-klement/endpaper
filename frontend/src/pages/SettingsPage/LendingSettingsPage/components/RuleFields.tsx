import { useState } from "react";

import type { LoanRuleIn, ShelfTermsIn } from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button } from "../../../../components";
import {
  useTranslation,
  type MessageKey,
  type Translate,
} from "../../../../i18n";
import { endOfDayInstant } from "../../../../lib/date";

/** A whole number field read as null when blank, which the rule reads as "none". */
export function asCount(text: string): number | null {
  const trimmed = text.trim();
  return trimmed === "" ? null : Number(trimmed);
}

export function asText(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

export function NumberField({
  label,
  value,
  onChange,
  min = 0,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  min?: number;
}) {
  return (
    <label className="block">
      <span className="text-sm">{label}</span>
      <input
        type="number"
        min={min}
        step={1}
        className="w-full rounded-lg border border-paper-300 p-2"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

/** The `detail.code` of each terms refusal these cards word, from routers/loans.py. */
const REFUSALS: Partial<Record<string, MessageKey>> = {
  category_retired: "fees.categories.retired",
  terms_changed_meanwhile: "settings.loanTerms.changedMeanwhile",
};

/**
 * A terms write's refusal in the reader's language where its code is known,
 * else as it came. One home for the terms per category and per collection, so
 * a code worded for one is worded for both.
 */
export function termsRefusal(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || error.code === undefined) return error;
  const known = REFUSALS[error.code];
  return known === undefined ? error : new Error(t(known));
}

/** The boxes as typed. */
interface Boxes {
  period: string;
  renewals: string;
  wait: string;
  limit: string;
  requests: string;
  hardDue: string;
  overdueBlock: string;
  suspendRate: string;
  suspendCap: string;
}

/**
 * The boxes as the server takes them: the item half, and the borrower half's
 * two limits, hard due date, overdue block and automatic renewal.
 */
interface Read {
  item: ShelfTermsIn;
  limit: number | null;
  requests: number | null;
  hardDue: string | null;
  overdueBlock: number | null;
  suspendRate: number | null;
  suspendCap: number | null;
  autoRenews: boolean;
}

/** A box as a whole number of at least `least`, null when blank, undefined when neither. */
function readCount(text: string, least: number): number | null | undefined {
  const value = asCount(text);
  if (value === null) return null;
  return Number.isInteger(value) && value >= least ? value : undefined;
}

/**
 * The boxes read, or null where one holds what the server refuses: a period
 * a wait or a limit under 1, renewals under 0, or a fraction. Refused here so
 * the reader gets a sentence in their language rather than pydantic's English
 * 422. Blank renewals read as none; a blank wait, hard due date or overdue
 * block as off. The date box hands over a full date or nothing, so it needs
 * no reading.
 */
function readBoxes(boxes: Boxes, autoRenews: boolean): Read | null {
  const period = readCount(boxes.period, 1);
  const renewals = readCount(boxes.renewals, 0);
  const wait = readCount(boxes.wait, 1);
  const limit = readCount(boxes.limit, 1);
  const requests = readCount(boxes.requests, 1);
  const overdueBlock = readCount(boxes.overdueBlock, 1);
  const suspendRate = readCount(boxes.suspendRate, 1);
  const suspendCap = readCount(boxes.suspendCap, 1);
  const counts = [
    period,
    renewals,
    wait,
    limit,
    requests,
    overdueBlock,
    suspendRate,
    suspendCap,
  ];
  if (counts.includes(undefined) || halfASuspension(suspendRate, suspendCap)) {
    return null;
  }
  return {
    item: {
      loan_period_days: settled(period),
      renewals_allowed: renewals ?? 0,
      renew_not_before_days: wait ?? null,
    },
    limit: settled(limit),
    requests: settled(requests),
    hardDue: boxes.hardDue === "" ? null : boxes.hardDue,
    overdueBlock: settled(overdueBlock),
    suspendRate: settled(suspendRate),
    suspendCap: settled(suspendCap),
    autoRenews,
  };
}

/**
 * Whether one of the suspension's two boxes is filled and the other blank:
 * the server takes the days per day late and their cap together or neither.
 */
function halfASuspension(
  rate: number | null | undefined,
  cap: number | null | undefined,
): boolean {
  return (rate === null) !== (cap === null);
}

/** A box already read as sound: its count, or null where it was blank. */
function settled(count: number | null | undefined): number | null {
  return count ?? null;
}

/**
 * Whether a hard due date typed in the box ended before now: the server caps
 * nothing with one, so a date left from last term would read as in force.
 */
function hasPassed(day: string): boolean {
  const end = endOfDayInstant(day);
  return end !== null && Date.parse(end) < Date.now();
}

/**
 * The item half's boxes (period, renewals, the wait before a renewal), and the
 * borrower half's (two limits, the hard due date, the overdue count that
 * blocks, the automatic renewal) where `withBorrower`, started from `rule` and
 * saved whole once every box reads. One home for how a box is read, so the
 * terms per category and per collection cannot read one apart.
 */
function TermsBoxes({
  rule,
  withBorrower,
  isSaving,
  saveLabel,
  onSave,
}: {
  rule: ShelfTermsIn & {
    max_concurrent_loans?: number | null;
    max_open_requests?: number | null;
    hard_due_on?: string | null;
    overdue_block_at?: number | null;
    suspension_days_per_late_day?: number | null;
    suspension_max_days?: number | null;
    auto_renews?: boolean;
  };
  withBorrower: boolean;
  isSaving: boolean;
  saveLabel: string;
  onSave: (read: Read) => void;
}) {
  const { t } = useTranslation();
  const [boxes, setBoxes] = useState<Boxes>({
    period: asText(rule.loan_period_days),
    renewals: asText(rule.renewals_allowed),
    wait: asText(rule.renew_not_before_days),
    limit: asText(rule.max_concurrent_loans),
    requests: asText(rule.max_open_requests),
    hardDue: rule.hard_due_on ?? "",
    overdueBlock: asText(rule.overdue_block_at),
    suspendRate: asText(rule.suspension_days_per_late_day),
    suspendCap: asText(rule.suspension_max_days),
  });
  const [autoRenews, setAutoRenews] = useState(rule.auto_renews ?? false);
  const [unreadable, setUnreadable] = useState(false);
  const box = (name: keyof Boxes) => (value: string) =>
    setBoxes({ ...boxes, [name]: value });

  function save() {
    const read = readBoxes(boxes, autoRenews);
    setUnreadable(read === null);
    if (read !== null) onSave(read);
  }

  return (
    <div className="space-y-2">
      <NumberField
        label={t("settings.circulation.period")}
        value={boxes.period}
        onChange={box("period")}
        min={1}
      />
      <NumberField
        label={t("settings.circulation.renewals")}
        value={boxes.renewals}
        onChange={box("renewals")}
      />
      <NumberField
        label={t("settings.circulation.renewWait")}
        value={boxes.wait}
        onChange={box("wait")}
        min={1}
      />
      {withBorrower && (
        <>
          <NumberField
            label={t("settings.circulation.limit")}
            value={boxes.limit}
            onChange={box("limit")}
            min={1}
          />
          <NumberField
            label={t("settings.circulation.requestLimit")}
            value={boxes.requests}
            onChange={box("requests")}
            min={1}
          />
          <NumberField
            label={t("settings.circulation.overdueBlock")}
            value={boxes.overdueBlock}
            onChange={box("overdueBlock")}
            min={1}
          />
          <NumberField
            label={t("settings.circulation.suspendRate")}
            value={boxes.suspendRate}
            onChange={box("suspendRate")}
            min={1}
          />
          <NumberField
            label={t("settings.circulation.suspendCap")}
            value={boxes.suspendCap}
            onChange={box("suspendCap")}
            min={1}
          />
          {boxes.suspendRate.trim() !== "" && (
            <p className="text-sm text-paper-600 dark:text-paper-400">
              {t("settings.circulation.suspendsInstead")}
            </p>
          )}
          <label className="block">
            <span className="text-sm">{t("settings.circulation.hardDue")}</span>
            <input
              type="date"
              className="w-full rounded-lg border border-paper-300 p-2"
              value={boxes.hardDue}
              onChange={(event) => box("hardDue")(event.target.value)}
            />
          </label>
          {hasPassed(boxes.hardDue) && (
            <p className="text-sm text-paper-600 dark:text-paper-400">
              {t("settings.circulation.hardDuePassed")}
            </p>
          )}
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={autoRenews}
              onChange={(event) => setAutoRenews(event.target.checked)}
              className="mt-0.5"
            />
            <span>{t("settings.circulation.autoRenews")}</span>
          </label>
        </>
      )}
      <Button disabled={isSaving} onClick={save}>
        {saveLabel}
      </Button>
      {unreadable && (
        <p role="alert" className="text-sm text-danger-600">
          {t("settings.loanTerms.unreadable")}
        </p>
      )}
    </div>
  );
}

/**
 * One set of loan terms as boxes, started from `rule` and saved whole.
 *
 * Shared by the default terms and a category's own, so the two read and send
 * a rule the same way. `pickup_hold_days` has no box yet and is sent back as
 * read, so a save keeps it.
 */
export default function RuleFields({
  rule,
  isSaving,
  saveLabel,
  onSave,
}: {
  rule: LoanRuleIn;
  isSaving: boolean;
  saveLabel: string;
  onSave: (rule: LoanRuleIn) => void;
}) {
  return (
    <TermsBoxes
      rule={rule}
      withBorrower
      isSaving={isSaving}
      saveLabel={saveLabel}
      onSave={({
        item,
        limit,
        requests,
        hardDue,
        overdueBlock,
        suspendRate,
        suspendCap,
        autoRenews,
      }) =>
        onSave({
          ...item,
          max_concurrent_loans: limit,
          max_open_requests: requests,
          hard_due_on: hardDue,
          overdue_block_at: overdueBlock,
          suspension_days_per_late_day: suspendRate,
          suspension_max_days: suspendCap,
          auto_renews: autoRenews,
          pickup_hold_days: rule.pickup_hold_days,
        })
      }
    />
  );
}

/**
 * A collection's or a cell's terms as boxes: the item half only, as
 * a row naming a collection carries no limit (Q194) and no hard due date (Q318).
 */
export function ShelfRuleFields({
  rule,
  isSaving,
  saveLabel,
  onSave,
}: {
  rule: ShelfTermsIn;
  isSaving: boolean;
  saveLabel: string;
  onSave: (rule: ShelfTermsIn) => void;
}) {
  return (
    <TermsBoxes
      rule={rule}
      withBorrower={false}
      isSaving={isSaving}
      saveLabel={saveLabel}
      onSave={({ item }) => onSave(item)}
    />
  );
}
