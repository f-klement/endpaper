import { useEffect, useId, useState, type FormEvent } from "react";

import {
  Acquisition,
  BookCondition,
  BookFormat,
  OwnershipStatus,
  type BookDetailsUpdate,
  type BookOut,
} from "../../../api/generated/model";
import { Button } from "../../../components";
import LabelDialog from "../../components/LabelDialog";
import { useTranslation, type MessageKey } from "../../../i18n";
import {
  existingNumber as numberACopyMayCarry,
  typedCode,
} from "../../../lib/accession";
import { formatMinor, parseMinor } from "../../../lib/money";
import {
  CONDITION_LABELS,
  CONDITION_ORDER,
  FORMAT_LABELS,
  FORMAT_ORDER,
} from "../../types";

interface CopyPanelProps {
  book: BookOut;
  isSaving: boolean;
  onSave: (fields: BookDetailsUpdate) => void;
}

// Built from the shared tables in `pages/types.ts` rather than restated, so the
// card's fold out and the table view cannot end up calling a format something
// this editor does not.
const FORMATS: { value: BookFormat; label: MessageKey }[] = FORMAT_ORDER.map(
  (value) => ({ value, label: FORMAT_LABELS[value] }),
);

const CONDITIONS: { value: BookCondition; label: MessageKey }[] =
  CONDITION_ORDER.map((value) => ({ value, label: CONDITION_LABELS[value] }));

// Here rather than in `pages/types.ts`: this editor is the one place that
// names how a copy came. Typed by the enum so a new member fails to compile.
const ACQUISITION_LABELS: Record<Acquisition, MessageKey> = {
  bought: "copy.acquisition.bought",
  donated: "copy.acquisition.donated",
  exchanged: "copy.acquisition.exchanged",
  deposit: "copy.acquisition.deposit",
  other: "copy.acquisition.other",
};

/**
 * The form's fields as the stored book fills them, an absent value being an
 * empty field. One place, because the panel reads it three times: to seed the
 * form, to reseed it when the book changes underneath, and to tell whether
 * anything was edited.
 */
function copyDraft(book: BookOut) {
  return {
    format: orBlank(book.format),
    condition: orBlank(book.condition),
    price: formatMinor(book.purchase_price_minor),
    currency: orBlank(book.purchase_currency),
    purchasedAt: orBlank(book.purchased_at),
    source: orBlank(book.purchase_source),
    callNumber: orBlank(book.call_number),
    volume: orBlank(book.volume),
    alert: orBlank(book.alert),
    materials: orBlank(book.materials),
    acquisition: orBlank(book.acquisition),
    existingNumber: orBlank(book.existing_number),
  };
}

/**
 * An absent stored value as an empty field. A helper rather than a `??` per
 * field: each `??` counts as a branch, and nine of them put `copyDraft` over
 * the CRAP ratchet.
 */
function orBlank(value: string | null | undefined): string {
  return value ?? "";
}

type CopyDraft = ReturnType<typeof copyDraft>;

/** Whether any field differs from what the stored book fills it with. */
function isEdited(current: CopyDraft, saved: CopyDraft): boolean {
  return (Object.keys(saved) as (keyof CopyDraft)[]).some(
    (field) => current[field] !== saved[field],
  );
}

/**
 * Empty means "clear": the API distinguishes absent from null, and an empty
 * string would be neither.
 */
function emptyAsNull(text: string): string | null {
  return text || null;
}

/** The PATCH a submit sends, the price already parsed. */
function copyUpdate(
  draft: CopyDraft,
  saved: CopyDraft,
  minor: number | null,
): BookDetailsUpdate {
  const update: BookDetailsUpdate = {
    format: emptyAsNull(draft.format) as BookFormat | null,
    condition: emptyAsNull(draft.condition) as BookCondition | null,
    purchase_price_minor: minor,
    purchase_currency: emptyAsNull(draft.currency.trim().toUpperCase()),
    purchased_at: emptyAsNull(draft.purchasedAt),
    purchase_source: emptyAsNull(draft.source.trim()),
    call_number: emptyAsNull(draft.callNumber.trim()),
    volume: emptyAsNull(draft.volume.trim()),
    alert: emptyAsNull(draft.alert.trim()),
    materials: emptyAsNull(draft.materials.trim()),
    acquisition: emptyAsNull(draft.acquisition) as Acquisition | null,
  };
  // Sent only when edited: a merge may have stored a dropped copy's label
  // there, which the server refuses as typed, so resending it would refuse
  // every other change to this copy.
  if (draft.existingNumber !== saved.existingNumber)
    update.existing_number = emptyAsNull(draft.existingNumber.trim());
  return update;
}

/**
 * Why the server would refuse this existing number, or null where it would
 * not: `schemas.book.ExistingNumber` in the backend, asked here first so a
 * typo is named beside the field rather than as the page's error.
 */
function existingNumberProblem(text: string): MessageKey | null {
  if (!text.trim()) return null;
  if (typedCode(text) === null) return "copy.existingNumberShape";
  // A label's, a card's or an ISBN's shape, whatever its check digit: a label
  // mistyped by one digit must never name a copy by its old number.
  if (numberACopyMayCarry(text) === null) return "copy.existingNumberMisread";
  return null;
}

/**
 * Facts about the object on the shelf, rather than about the work.
 *
 * Behind a disclosure on purpose, and that disclosure is now the "Your copies"
 * section rather than a <details> of its own. Nothing here is ever filled in by
 * a lookup and most books will never have any of it, so putting six more inputs
 * in front of everybody to serve the few who care would make the ordinary page
 * worse. Goodreads is criticised in review after review for having nowhere to
 * record condition; this is that, plus what the copy cost.
 */
export default function CopyPanel({ book, isSaving, onSave }: CopyPanelProps) {
  const { t } = useTranslation();
  const saved = copyDraft(book);
  const [format, setFormat] = useState<string>(saved.format);
  const [condition, setCondition] = useState<string>(saved.condition);
  const [price, setPrice] = useState(saved.price);
  const [currency, setCurrency] = useState(saved.currency);
  const [purchasedAt, setPurchasedAt] = useState(saved.purchasedAt);
  const [source, setSource] = useState(saved.source);
  const [callNumber, setCallNumber] = useState(saved.callNumber);
  const [volume, setVolume] = useState(saved.volume);
  const [copyAlert, setCopyAlert] = useState(saved.alert);
  const [materials, setMaterials] = useState(saved.materials);
  const [acquisition, setAcquisition] = useState<string>(saved.acquisition);
  const [existingNumber, setExistingNumber] = useState(saved.existingNumber);
  const [priceError, setPriceError] = useState(false);
  const [numberProblem, setNumberProblem] = useState<MessageKey | null>(null);
  const hintId = useId();
  const alertHintId = useId();

  // Re-seed when the book changes underneath, the same reason ShelfPanel does,
  // and keyed on the draft's own values for the same reason as there.
  useEffect(() => {
    setFormat(saved.format);
    setCondition(saved.condition);
    setPrice(saved.price);
    setCurrency(saved.currency);
    setPurchasedAt(saved.purchasedAt);
    setSource(saved.source);
    setCallNumber(saved.callNumber);
    setVolume(saved.volume);
    setCopyAlert(saved.alert);
    setMaterials(saved.materials);
    setAcquisition(saved.acquisition);
    setExistingNumber(saved.existingNumber);
    setPriceError(false);
    setNumberProblem(null);
  }, [
    saved.format,
    saved.condition,
    saved.price,
    saved.currency,
    saved.purchasedAt,
    saved.source,
    saved.callNumber,
    saved.volume,
    saved.alert,
    saved.materials,
    saved.acquisition,
    saved.existingNumber,
  ]);

  const current = {
    format,
    condition,
    price,
    currency,
    purchasedAt,
    source,
    callNumber,
    volume,
    alert: copyAlert,
    materials,
    acquisition,
    existingNumber,
  };

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const minor = parseMinor(price);
    // Refused rather than stored as zero, which is what a silently dropped
    // typo would become.
    setPriceError(minor === undefined);
    // Asked only of an edited number: a stored one is the server's own.
    const problem =
      existingNumber === saved.existingNumber
        ? null
        : existingNumberProblem(existingNumber);
    setNumberProblem(problem);
    if (minor === undefined || problem) return;
    onSave(copyUpdate(current, saved, minor));
  }

  // No <details> of its own any more. It had one, opened on a copy with
  // something already recorded, and the collapsible section around this panel
  // now does that job: two disclosures nested inside each other put these
  // fields two clicks deep and swallowed the inner one's signal entirely.
  //
  // The label is an h3 and not the bold <p> six other panels use, because it
  // was a <summary> before that removal: focusable and announced. A <p> is
  // announced as nothing, so dropping the wrapper would have traded a
  // redundant disclosure for a lost landmark, and "Your copies" would have
  // been the one section holding no heading at all.
  return (
    <div>
      <h3 className="text-sm font-medium text-paper-700 dark:text-paper-200">
        {t("copy.title")}
      </h3>
      <p className="text-xs text-paper-600 mt-1 mb-3 dark:text-paper-400">
        {t("copy.hint")}
      </p>
      {/* Read only: the server mints it from the row when the copy comes to
          be owned. Normal size here; library mode also draws it large at the
          top of the page (`AccessionNumber`). */}
      {book.accession && (
        <dl className="mb-3 flex gap-2 text-sm">
          <dt className="font-medium text-paper-700 dark:text-paper-200">
            {t("accession.label")}
          </dt>
          <dd className="font-mono tabular-nums text-paper-800 dark:text-paper-100">
            {book.accession}
          </dd>
        </dl>
      )}
      {/* Only an owned copy gets a label: the doors refuse any other, and a
          dialog whose one row is refused is no use. */}
      {book.ownership === OwnershipStatus.owned && (
        <PrintLabel bookId={book.id} />
      )}

      <form onSubmit={submit} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.format")}
            </span>
            <select
              value={format}
              onChange={(event) => setFormat(event.target.value)}
              className="field"
            >
              <option value="">{t("copy.format.unset")}</option>
              {FORMATS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.label)}
                </option>
              ))}
            </select>
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.condition")}
            </span>
            <select
              value={condition}
              onChange={(event) => setCondition(event.target.value)}
              className="field"
            >
              <option value="">{t("copy.condition.unset")}</option>
              {CONDITIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.label)}
                </option>
              ))}
            </select>
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.price")}
            </span>
            <input
              type="text"
              inputMode="decimal"
              value={price}
              onChange={(event) => setPrice(event.target.value)}
              placeholder="12.99"
              aria-invalid={priceError}
              className="field"
            />
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.currency")}
            </span>
            <input
              type="text"
              value={currency}
              maxLength={3}
              onChange={(event) => setCurrency(event.target.value)}
              placeholder="EUR"
              className="field uppercase"
            />
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.purchasedAt")}
            </span>
            <input
              type="date"
              value={purchasedAt}
              onChange={(event) => setPurchasedAt(event.target.value)}
              className="field"
            />
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.purchaseSource")}
            </span>
            <input
              type="text"
              value={source}
              maxLength={120}
              onChange={(event) => setSource(event.target.value)}
              placeholder={t("copy.purchaseSourcePlaceholder")}
              className="field"
            />
          </label>

          {/* Which volume or part of the title this object is, so two
              volumes on one record are told apart in the copy list. */}
          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.volume")}
            </span>
            <input
              type="text"
              value={volume}
              maxLength={60}
              onChange={(event) => setVolume(event.target.value)}
              placeholder={t("copy.volumePlaceholder")}
              className="field"
            />
          </label>

          {/* Shown with the copy at every desk scan, a station's included,
              so written for whoever stands there, and the hint tells whoever
              types it (ticket 853, owner Q409). */}
          <div className="text-sm">
            <label className="block">
              <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
                {t("copy.alert")}
              </span>
              <input
                type="text"
                value={copyAlert}
                maxLength={200}
                onChange={(event) => setCopyAlert(event.target.value)}
                placeholder={t("copy.alertPlaceholder")}
                aria-describedby={alertHintId}
                className="field"
              />
            </label>
            <p
              id={alertHintId}
              className="mt-1 text-xs text-paper-600 dark:text-paper-400"
            >
              {t("copy.alertHint")}
            </p>
          </div>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.materials")}
            </span>
            <input
              type="text"
              value={materials}
              maxLength={200}
              onChange={(event) => setMaterials(event.target.value)}
              placeholder={t("copy.materialsPlaceholder")}
              className="field"
            />
          </label>

          {/* The one copy shelved apart from its title: its labels and the
              call number column show this in place of the title's class
              numbers. Empty shows the title's. */}
          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.callNumber")}
            </span>
            <input
              type="text"
              value={callNumber}
              maxLength={120}
              onChange={(event) => setCallNumber(event.target.value)}
              placeholder={t("copy.callNumberPlaceholder")}
              className="field font-mono"
            />
          </label>

          <label className="block text-sm">
            <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
              {t("copy.acquisition")}
            </span>
            <select
              value={acquisition}
              onChange={(event) => setAcquisition(event.target.value)}
              className="field"
            >
              <option value="">{t("copy.acquisition.unset")}</option>
              {Object.values(Acquisition).map((value) => (
                <option key={value} value={value}>
                  {t(ACQUISITION_LABELS[value])}
                </option>
              ))}
            </select>
          </label>

          {/* Both modes, at normal size (owner, Q46): a household rarely
              has one, and library mode also shows it beside the large
              accession number. */}
          <div className="text-sm">
            <label className="block">
              <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
                {t("copy.existingNumber")}
              </span>
              <input
                type="text"
                value={existingNumber}
                onChange={(event) => setExistingNumber(event.target.value)}
                aria-invalid={numberProblem !== null}
                aria-describedby={hintId}
                className="field font-mono uppercase"
              />
            </label>
            <p
              id={hintId}
              className="mt-1 text-xs text-paper-600 dark:text-paper-400"
            >
              {t("copy.existingNumberHint")}
            </p>
          </div>
        </div>

        {priceError && (
          <p
            role="alert"
            className="text-xs text-danger-600 dark:text-danger-300"
          >
            {t("copy.priceInvalid")}
          </p>
        )}
        {numberProblem && (
          <p
            role="alert"
            className="text-xs text-danger-600 dark:text-danger-300"
          >
            {t(numberProblem)}
          </p>
        )}

        {/* Named rather than a bare "Save": three panels on this page each
            have one, and "Save" alone says nothing about which. */}
        <Button
          type="submit"
          size="sm"
          disabled={!isEdited(current, saved)}
          isLoading={isSaving}
          aria-label={t("copy.save")}
        >
          {t("common.save")}
        </Button>
      </form>
    </div>
  );
}

/**
 * A spine or item label for this one copy: the same dialog the library's
 * selection opens, with one id.
 */
function PrintLabel({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <div className="mb-3">
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
        {t("labels.printOne")}
      </Button>
      {open && (
        <LabelDialog bookIds={[bookId]} onClose={() => setOpen(false)} />
      )}
    </div>
  );
}
