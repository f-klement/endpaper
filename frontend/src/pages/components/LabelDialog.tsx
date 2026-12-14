import { useState } from "react";
import { Link } from "react-router-dom";

import {
  LabelKind,
  LabelRefusal,
  PrintRole,
  type ClassificationSchemeOut,
  type LabelPlanOut,
  type LabelStockOut,
  type PrintSendIn,
  type PrinterProfileOut,
} from "../../api/generated/model";
import { Button, Modal } from "../../components";
import { errorText } from "../../components/ErrorState";
import { useTranslation, type MessageKey } from "../../i18n";
import {
  useLabelPrint,
  useLabelSheets,
  type DownloadedLabels,
  type LabelChoices,
  type LabelSheets,
  type UseLabelPrintResult,
} from "../hooks";
import SheetPickers, {
  Choice,
  FRESH_SHEET,
  LABEL_SHEET_WORDS,
  printErrorText,
  sheetOf,
  type Sheet,
  type SheetForm,
} from "./SheetPickers";
import SendToLabelPrinter from "./SendToLabelPrinter";

interface LabelDialogProps {
  /** The copies to label, in no particular order: the server sorts them. */
  bookIds: readonly number[];
  onClose: () => void;
}

/** Why a copy gets no label, in the reader's words. */
const REFUSAL_LABELS: Record<LabelRefusal, MessageKey> = {
  [LabelRefusal.not_owned]: "labels.refusal.notOwned",
  [LabelRefusal.withdrawn]: "labels.refusal.withdrawn",
  [LabelRefusal.lost]: "labels.refusal.lost",
  [LabelRefusal.no_call_number]: "labels.refusal.noCallNumber",
  [LabelRefusal.no_accession]: "labels.refusal.noAccession",
  [LabelRefusal.does_not_fit]: "labels.refusal.doesNotFit",
  [LabelRefusal.cannot_draw]: "labels.refusal.cannotDraw",
};

/** The scheme a sheet starts on: Dewey where the library has it. */
const PREFERRED_SCHEME = "ddc";

/** What the reader has set. A scheme left unset is the default one. */
interface Form extends SheetForm {
  kind: LabelKind;
  scheme?: string;
  authorMark: boolean;
  callNumber: boolean;
  location: boolean;
}

const FRESH: Form = {
  ...FRESH_SHEET,
  kind: LabelKind.spine,
  authorMark: true,
  callNumber: false,
  location: false,
};

/** The form read against what is on offer. */
interface Job {
  sheet: Sheet;
  scheme: string | undefined;
  /** Null until the form names a whole job. */
  choices: LabelChoices | null;
}

/**
 * The print dialog: what to print, on which sheet, from which label on; the
 * copies that will get none and why; the PDF; and, once it is saved, which of
 * its labels came out of the printer.
 *
 * The plan is the server's (`POST /api/labels/plan`), asked for again as the
 * choices change, so the count shown is the sheet that prints.
 */
export default function LabelDialog({ bookIds, onClose }: LabelDialogProps) {
  const { t } = useTranslation();
  const [form, setForm] = useState<Form>(FRESH);
  const sheets = useLabelSheets();
  const stocks = sheets.stocks ?? [];
  const schemes = sheets.schemes ?? [];
  const profiles = sheets.profiles ?? [];
  const job = jobOf(form, stocks, schemes, profiles);
  const print = useLabelPrint(bookIds, job.choices);
  const set = (change: Partial<Form>) =>
    setForm((current) => ({ ...current, ...change }));

  return (
    <Modal title={t("labels.title")} onClose={onClose}>
      <KindFields form={form} job={job} schemes={schemes} onChange={set} />
      <SheetPickers
        form={form}
        sheet={job.sheet}
        stocks={stocks}
        profiles={profiles}
        words={LABEL_SHEET_WORDS}
        onChange={set}
      />
      <OptionToggles form={form} onChange={set} />
      <PlanPanel print={print} sheets={sheets} />
      <DownloadAction print={print} job={sendOf(form.kind, print)} />
      <ConfirmPrinted print={print} />
    </Modal>
  );
}

/** The form read against the sheets and schemes on offer. */
function jobOf(
  form: Form,
  stocks: readonly LabelStockOut[],
  schemes: readonly ClassificationSchemeOut[],
  profiles: readonly PrinterProfileOut[],
): Job {
  const sheet = sheetOf(form, stocks, profiles);
  const { stock, startAt } = sheet;
  const scheme = form.scheme ?? defaultScheme(schemes);
  const whole = stock !== undefined && scheme !== undefined && startAt !== null;
  return {
    sheet,
    scheme,
    choices: whole
      ? {
          kind: form.kind,
          stock: stock.name,
          scheme,
          profile: sheet.profile,
          start_at: startAt,
          author_mark: form.authorMark,
          call_number: form.callNumber,
          location: form.location,
        }
      : null,
  };
}

/** The scheme a new dialog starts on, or undefined before any has loaded. */
function defaultScheme(
  schemes: readonly ClassificationSchemeOut[],
): string | undefined {
  const preferred = schemes.find((one) => one.scheme === PREFERRED_SCHEME);
  return (preferred ?? schemes[0])?.scheme;
}

/** Kind and scheme: what a label says, before the sheet it goes on. */
function KindFields({
  form,
  job,
  schemes,
  onChange,
}: {
  form: Form;
  job: Job;
  schemes: readonly ClassificationSchemeOut[];
  onChange: (change: Partial<Form>) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Choice label={t("labels.kind")}>
        <select
          value={form.kind}
          onChange={(event) =>
            onChange({ kind: event.target.value as LabelKind })
          }
          className="field"
        >
          <option value={LabelKind.spine}>{t("labels.kind.spine")}</option>
          <option value={LabelKind.item}>{t("labels.kind.item")}</option>
        </select>
      </Choice>
      <Choice label={t("labels.scheme")}>
        <select
          value={job.scheme ?? ""}
          onChange={(event) => onChange({ scheme: event.target.value })}
          className="field"
        >
          {schemes.map((one) => (
            <option key={one.scheme} value={one.scheme}>
              {one.name}
            </option>
          ))}
        </select>
      </Choice>
    </div>
  );
}

/** What a label carries beyond its kind's one required text. */
function OptionToggles({
  form,
  onChange,
}: {
  form: Form;
  onChange: (change: Partial<Form>) => void;
}) {
  const { t } = useTranslation();
  if (form.kind === LabelKind.spine)
    return (
      <Toggle
        label={t("labels.authorMark")}
        checked={form.authorMark}
        onChange={(authorMark) => onChange({ authorMark })}
      />
    );
  return (
    <>
      <Toggle
        label={t("labels.callNumber")}
        checked={form.callNumber}
        onChange={(callNumber) => onChange({ callNumber })}
      />
      <Toggle
        label={t("labels.location")}
        checked={form.location}
        onChange={(location) => onChange({ location })}
      />
    </>
  );
}

function Toggle({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      {label}
    </label>
  );
}

/**
 * What the sheets will hold, and each copy that gets no label and why.
 *
 * One live region for every state, so a summary replacing the planning line
 * is announced: a region mounted already holding its text often is not.
 */
function PlanPanel({
  print,
  sheets,
}: {
  print: UseLabelPrintResult;
  sheets: LabelSheets;
}) {
  return (
    <div aria-live="polite" aria-busy={print.isPlanning}>
      <PlanState print={print} sheets={sheets} />
    </div>
  );
}

/**
 * The plan panel's one state. Nothing at all where no job is whole and none
 * is coming, such as a start position past the sheet: the field's hint says
 * why, and a planning line would wait for good.
 */
function PlanState({
  print,
  sheets,
}: {
  print: UseLabelPrintResult;
  sheets: LabelSheets;
}) {
  const { t } = useTranslation();
  const { plan, isPlanning } = print;
  const failure = failureOf(print, sheets);
  if (failure !== null)
    return (
      <p role="alert" className="text-danger-600 dark:text-danger-300">
        {printErrorText(failure.error, t(failure.fallback), t)}
      </p>
    );
  if (plan === undefined)
    return isPlanning || sheets.isLoading ? (
      <p>{t("labels.planning")}</p>
    ) : null;
  return <PlanSummary plan={plan} print={print} />;
}

/**
 * The refusal the panel shows, if any. The sheets' comes first: without them
 * no plan is asked. A plan's is held back while the next one is on its way.
 */
function failureOf(
  print: UseLabelPrintResult,
  sheets: LabelSheets,
): { error: unknown; fallback: MessageKey } | null {
  if (sheets.error != null)
    return { error: sheets.error, fallback: "labels.sheetsFailed" };
  if (print.planError != null && !print.isPlanning)
    return { error: print.planError, fallback: "labels.planFailed" };
  return null;
}

/** The count of labels and sheets, and each copy that gets none. */
function PlanSummary({
  plan,
  print,
}: {
  plan: LabelPlanOut;
  print: UseLabelPrintResult;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2">
      <p className="font-medium text-paper-800 dark:text-paper-100">
        {t("labels.summary", { count: plan.printable, pages: plan.pages })}
      </p>
      {plan.skipped > 0 && (
        <p className="text-xs">
          {t("labels.skipped", { count: plan.skipped })}
        </p>
      )}
      {plan.refused.length > 0 && <RefusedList plan={plan} print={print} />}
    </div>
  );
}

/** The copies refused, each with its reason, and the one action that helps. */
function RefusedList({
  plan,
  print,
}: {
  plan: LabelPlanOut;
  print: UseLabelPrintResult;
}) {
  const { t } = useTranslation();
  const unnumbered = plan.refused.some(
    (row) => row.reason === LabelRefusal.no_accession,
  );
  return (
    <div>
      <h3 className="font-medium text-paper-700 dark:text-paper-200">
        {t("labels.refusedTitle", { count: plan.refused.length })}
      </h3>
      <ul className="mt-1 max-h-48 overflow-y-auto space-y-1">
        {plan.refused.map((row) => (
          <li key={row.book_id} className="flex justify-between gap-3">
            <Link
              to={`/book/${row.book_id}`}
              className="truncate text-accent-700 hover:underline dark:text-accent-400"
            >
              {row.title}
            </Link>
            <span className="shrink-0 text-xs">
              {t(REFUSAL_LABELS[row.reason])}
            </span>
          </li>
        ))}
      </ul>
      {unnumbered && (
        <Button
          variant="secondary"
          size="sm"
          className="mt-2"
          isLoading={print.isAssigning}
          onClick={print.assign}
        >
          {t("accession.assign")}
        </Button>
      )}
      {print.assignError != null && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {errorText(print.assignError, t("labels.assignFailed"), t)}
        </p>
      )}
    </div>
  );
}

/**
 * The copies the plan shown places, as one job of their kind's role; null
 * while the plan is not the one for the choices, or places nothing. The role
 * prints on its own stock, so the sheet chosen here does not travel with it.
 */
function sendOf(
  kind: LabelKind,
  print: UseLabelPrintResult,
): PrintSendIn | null {
  const placed = print.isPlanning ? [] : (print.plan?.labels ?? []);
  if (placed.length === 0) return null;
  return {
    role:
      kind === LabelKind.spine ? PrintRole.spine_label : PrintRole.item_label,
    book_ids: [...new Set(placed.map((label) => label.book_id))],
  };
}

/** Download the PDF or send the job to the queue, and what became of the last try. */
function DownloadAction({
  print,
  job,
}: {
  print: UseLabelPrintResult;
  job: PrintSendIn | null;
}) {
  const { t } = useTranslation();
  const ready =
    !print.isPlanning &&
    !print.isFetchingFile &&
    (print.plan?.printable ?? 0) > 0;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button
          disabled={!ready}
          isLoading={print.isFetchingFile}
          onClick={print.download}
        >
          {t("labels.download")}
        </Button>
        <SendToLabelPrinter job={job} />
      </div>
      {print.fileError != null && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {printErrorText(print.fileError, t("labels.printFailed"), t)}
        </p>
      )}
    </>
  );
}

/**
 * Which labels of the saved PDF came out, and the one action that records it.
 *
 * **Stamped on the member's word, never on the download** (owner, Q7): a jam
 * or a half used sheet leaves copies unlabelled, and only the member saw the
 * sheet. Keyed by the download, so a second PDF starts its list all ticked.
 */
function ConfirmPrinted({ print }: { print: UseLabelPrintResult }) {
  const { t } = useTranslation();
  if (print.confirmed !== undefined)
    return (
      <div role="status" className="text-xs">
        <p>{t("labels.markedPrinted", { count: print.confirmed.stamped })}</p>
        {print.confirmed.skipped > 0 && (
          <p>{t("labels.notMarked", { count: print.confirmed.skipped })}</p>
        )}
      </div>
    );
  if (print.downloaded === null || print.downloaded.labels.length === 0)
    return null;
  return (
    <PrintedChecklist
      key={print.downloaded.job}
      downloaded={print.downloaded}
      print={print}
    />
  );
}

/** Every downloaded label, ticked, with the copy's title and its place on the sheet. */
function PrintedChecklist({
  downloaded,
  print,
}: {
  downloaded: DownloadedLabels;
  print: UseLabelPrintResult;
}) {
  const { t } = useTranslation();
  const [unticked, setUnticked] = useState<ReadonlySet<number>>(new Set());
  const ticked = downloaded.labels
    .map((label) => label.book_id)
    .filter((id) => !unticked.has(id));
  const toggle = (id: number, on: boolean) =>
    setUnticked((current) => {
      const next = new Set(current);
      if (on) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <fieldset className="space-y-2 border-t border-paper-200 pt-3 dark:border-paper-700">
      <legend className="font-medium text-paper-700 dark:text-paper-200">
        {t("labels.confirmTitle")}
      </legend>
      <p className="text-xs">{t("labels.confirmHint")}</p>
      <ul className="max-h-48 overflow-y-auto space-y-1">
        {downloaded.labels.map((label) => (
          <li key={`${label.book_id}-${label.page}-${label.slot}`}>
            <Toggle
              label={t("labels.printedOne", {
                title: label.title,
                page: label.page + 1,
                slot: label.slot + 1,
              })}
              checked={!unticked.has(label.book_id)}
              onChange={(on) => toggle(label.book_id, on)}
            />
          </li>
        ))}
      </ul>
      <Button
        variant="secondary"
        disabled={ticked.length === 0}
        isLoading={print.isConfirming}
        onClick={() => print.confirm(ticked)}
      >
        {t("labels.markPrinted", { count: ticked.length })}
      </Button>
      {print.confirmError != null && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {errorText(print.confirmError, t("labels.confirmFailed"), t)}
        </p>
      )}
    </fieldset>
  );
}
