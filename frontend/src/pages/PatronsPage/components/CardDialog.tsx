import { useState } from "react";
import { Link } from "react-router-dom";

import {
  LabelRefusal,
  PrintRole,
  type CardPlanOut,
  type LabelStockOut,
  type PrintSendIn,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { Button, Modal } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import SheetPickers, {
  FRESH_SHEET,
  printErrorText,
  sheetOf,
  type SheetForm,
  type SheetWords,
} from "../../components/SheetPickers";
import SendToLabelPrinter from "../../components/SendToLabelPrinter";
import {
  useCardPrint,
  useCardSheets,
  type CardChoices,
  type CardSheets,
  type UseCardPrintResult,
} from "../../hooks";

interface CardDialogProps {
  /** The patrons to print a card for, in no particular order: the server sorts them. */
  patronIds: readonly number[];
  onClose: () => void;
}

/**
 * Why a patron gets no card, in the reader's words. A card refuses only on
 * its name or on the library's; the copy reasons cannot reach it, and keep
 * the label wording should the server ever send one.
 */
const REFUSAL_LABELS: Record<LabelRefusal, MessageKey> = {
  [LabelRefusal.not_owned]: "labels.refusal.notOwned",
  [LabelRefusal.withdrawn]: "labels.refusal.withdrawn",
  [LabelRefusal.lost]: "labels.refusal.lost",
  [LabelRefusal.no_call_number]: "labels.refusal.noCallNumber",
  [LabelRefusal.no_accession]: "labels.refusal.noAccession",
  [LabelRefusal.does_not_fit]: "cards.refusal.doesNotFit",
  [LabelRefusal.cannot_draw]: "cards.refusal.cannotDraw",
};

/** The sheet and its slots in card words, since a card sheet is no label sheet. */
const CARD_SHEET_WORDS: SheetWords = {
  stock: "cards.stock",
  startAt: "cards.startAt",
  startAtOutOfRange: "cards.startAtOutOfRange",
};

/**
 * The name of the first stock whose label holds a whole ISO/IEC 7810 ID-1
 * card, 85.60 by 53.98 mm, the card `labels._cards_to_cut` lays out; the
 * layout never turns a card, so width is width. The stocks on offer open on
 * the spine sheet, which no card fits, so starting where a label job starts
 * refused every patron. Undefined where none holds one, and the first stock
 * on offer is used.
 */
function firstCardStock(stocks: readonly LabelStockOut[]): string | undefined {
  return stocks.find(
    (one) => one.label_width_mm >= 85.6 && one.label_height_mm >= 53.98,
  )?.name;
}

/** The 409 a card door answers while the library has no name to print. */
const LIBRARY_NAME_MISSING = "library_name_missing";

/**
 * The card print dialog: which sheet, which printer, from which slot on; the
 * patrons who get no card and why; and the PDF.
 *
 * The plan is the server's (`POST /api/patrons/cards/plan`), asked again as
 * the choices change, so the count shown is the sheet that prints. The valid
 * until caption is sent in the reader's language every time, since the
 * server holds no catalogue; it prints only while the library's switch is on.
 */
export default function CardDialog({ patronIds, onClose }: CardDialogProps) {
  const { t } = useTranslation();
  const [form, setForm] = useState<SheetForm>(FRESH_SHEET);
  const sheets = useCardSheets();
  const stocks = sheets.stocks ?? [];
  const profiles = sheets.profiles ?? [];
  const sheet = sheetOf(
    { ...form, stock: form.stock ?? firstCardStock(stocks) },
    stocks,
    profiles,
  );
  const choices: CardChoices | null =
    sheet.stock === undefined || sheet.startAt === null
      ? null
      : {
          stock: sheet.stock.name,
          profile: sheet.profile,
          start_at: sheet.startAt,
          valid_until_caption: t("cards.validUntil"),
        };
  const print = useCardPrint(patronIds, choices);

  return (
    <Modal title={t("cards.title")} onClose={onClose}>
      <SheetPickers
        form={form}
        sheet={sheet}
        stocks={stocks}
        profiles={profiles}
        words={CARD_SHEET_WORDS}
        onChange={(change) => setForm((current) => ({ ...current, ...change }))}
      />
      <div aria-live="polite" aria-busy={print.isPlanning}>
        <PlanState print={print} sheets={sheets} />
      </div>
      <DownloadAction print={print} />
    </Modal>
  );
}

/**
 * The plan panel's one state, inside one live region for the reason
 * `LabelDialog`'s `PlanPanel` gives. Nothing where no job is whole and none
 * is coming: the start field's hint says why.
 */
function PlanState({
  print,
  sheets,
}: {
  print: UseCardPrintResult;
  sheets: CardSheets;
}) {
  const { t } = useTranslation();
  if (sheets.error != null)
    return <Refusal error={sheets.error} fallback="cards.sheetsFailed" />;
  if (print.planError != null && !print.isPlanning)
    return <Refusal error={print.planError} fallback="cards.planFailed" />;
  if (print.plan === undefined)
    return print.isPlanning || sheets.isLoading ? (
      <p>{t("cards.planning")}</p>
    ) : null;
  return <PlanSummary plan={print.plan} />;
}

/**
 * A door's refusal. No library name is worded and linked to where it is set,
 * since a card without its issuer is a number nobody can return.
 */
function Refusal({
  error,
  fallback,
}: {
  error: unknown;
  fallback: MessageKey;
}) {
  const { t } = useTranslation();
  if (error instanceof ApiError && error.code === LIBRARY_NAME_MISSING)
    return (
      <p role="alert" className="text-danger-600 dark:text-danger-300">
        {t("cards.noLibraryName")}{" "}
        <Link
          to="/settings/library"
          className="underline text-accent-700 dark:text-accent-400"
        >
          {t("cards.setLibraryName")}
        </Link>
      </p>
    );
  return (
    <p role="alert" className="text-danger-600 dark:text-danger-300">
      {printErrorText(error, t(fallback), t)}
    </p>
  );
}

/** The count of cards and sheets, and each patron who gets none and why. */
function PlanSummary({ plan }: { plan: CardPlanOut }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2">
      <p className="font-medium text-paper-800 dark:text-paper-100">
        {t("cards.summary", { count: plan.printable, pages: plan.pages })}
      </p>
      {plan.skipped > 0 && (
        <p className="text-xs">{t("cards.skipped", { count: plan.skipped })}</p>
      )}
      {plan.refused.length > 0 && (
        <div>
          <h3 className="font-medium text-paper-700 dark:text-paper-200">
            {t("cards.refusedTitle", { count: plan.refused.length })}
          </h3>
          <ul className="mt-1 max-h-48 overflow-y-auto space-y-1">
            {plan.refused.map((row) => (
              <li key={row.patron_id} className="flex justify-between gap-3">
                <span className="truncate">{row.name}</span>
                <span className="shrink-0 text-xs">
                  {t(REFUSAL_LABELS[row.reason])}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/**
 * The patrons the plan shown places, as one card job; null while the plan is
 * not the one for the choices, or places nobody.
 */
function sendOf(print: UseCardPrintResult): PrintSendIn | null {
  const placed = print.isPlanning ? [] : (print.plan?.cards ?? []);
  if (placed.length === 0) return null;
  return {
    role: PrintRole.library_card,
    patron_ids: [...new Set(placed.map((card) => card.patron_id))],
  };
}

/** Download the PDF, and what became of the last try. */
function DownloadAction({ print }: { print: UseCardPrintResult }) {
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
        <SendToLabelPrinter job={sendOf(print)} />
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
