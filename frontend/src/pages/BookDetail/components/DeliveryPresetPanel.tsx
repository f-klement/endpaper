import { useState, type FormEvent, type ReactNode } from "react";

import type { CollectionOut } from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation } from "../../../i18n";
import {
  calendarDate,
  NO_PRESET,
  type DeliveryPreset,
} from "../../../lib/carryOver";
import { TEXT_CEILINGS } from "../../../lib/bookBounds";
import { formatMinor, parseMinor } from "../../../lib/money";

interface DeliveryPresetPanelProps {
  preset: DeliveryPreset;
  /** Whether a preset is stored. Clear is offered on this, not on what the
   * summary can name, so a preset holding only a collection no longer offered
   * can still be cleared. */
  isSet: boolean;
  /** The collections this member may file a copy into. */
  collections: CollectionOut[];
  onChange: (preset: DeliveryPreset) => void;
}

/** The form's fields, a blank being an empty field. */
interface Draft {
  collectionId: string;
  purchaseSource: string;
  price: string;
  currency: string;
  purchasedAt: string;
}

function draftOf(preset: DeliveryPreset): Draft {
  return {
    collectionId:
      preset.collectionId === null ? "" : String(preset.collectionId),
    purchaseSource: preset.purchaseSource,
    price: formatMinor(preset.priceMinor),
    currency: preset.currency,
    purchasedAt: preset.purchasedAt,
  };
}

/** The draft as a preset, or undefined while its price is not a price. */
function presetOf(draft: Draft): DeliveryPreset | undefined {
  const priceMinor = parseMinor(draft.price);
  if (priceMinor === undefined) return undefined;
  return {
    collectionId: draft.collectionId === "" ? null : Number(draft.collectionId),
    purchaseSource: draft.purchaseSource.trim(),
    priceMinor,
    currency: draft.currency.trim().toUpperCase(),
    purchasedAt: calendarDate(draft.purchasedAt),
  };
}

/**
 * What every copy added from the panel above is given: a delivery's collection,
 * supplier, price and date, set once for a run of titles.
 *
 * **Stated in words while it is set, with a clear beside it**, because it
 * applies to a press that shows no form: a preset nobody can see is a copy
 * filed somewhere nobody chose. The details are the panel's own, not this
 * copy's: `CopyPanel` above edits those.
 */
export default function DeliveryPresetPanel({
  preset,
  isSet,
  collections,
  onChange,
}: DeliveryPresetPanelProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [priceError, setPriceError] = useState(false);

  if (draft !== null) {
    const submit = (event: FormEvent) => {
      event.preventDefault();
      const next = presetOf(draft);
      setPriceError(next === undefined);
      if (next === undefined) return;
      onChange(next);
      setDraft(null);
    };
    return (
      <PresetForm
        draft={draft}
        collections={collections}
        priceError={priceError}
        onEdit={(field, value) => setDraft({ ...draft, [field]: value })}
        onSubmit={submit}
        onCancel={() => {
          setPriceError(false);
          setDraft(null);
        }}
      />
    );
  }

  const details = summary(preset, collections);
  return (
    <div className="mt-3 text-xs text-paper-600 dark:text-paper-300">
      <p className="mb-1">
        {details === ""
          ? t("copies.preset.none")
          : t("copies.preset.applies", { details })}
      </p>
      <div className="flex gap-2">
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setDraft(draftOf(preset))}
        >
          {details === "" ? t("copies.preset.set") : t("copies.preset.edit")}
        </Button>
        {isSet && (
          <Button variant="ghost" size="sm" onClick={() => onChange(NO_PRESET)}>
            {t("copies.preset.clear")}
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * The preset in one line, `""` for none. Its collection is one the list names:
 * `useBookCopies` takes any other off before the preset reaches this panel.
 */
function summary(
  preset: DeliveryPreset,
  collections: readonly CollectionOut[],
): string {
  const collection = collections.find(
    (each) => each.id === preset.collectionId,
  );
  const price =
    preset.priceMinor === null
      ? ""
      : `${formatMinor(preset.priceMinor)} ${preset.currency}`.trim();
  const parts = [collection?.name ?? "", preset.purchaseSource];
  parts.push(price, preset.purchasedAt);
  return parts.filter((part) => part !== "").join(", ");
}

interface PresetFormProps {
  draft: Draft;
  collections: CollectionOut[];
  priceError: boolean;
  onEdit: (field: keyof Draft, value: string) => void;
  onSubmit: (event: FormEvent) => void;
  onCancel: () => void;
}

function PresetForm({
  draft,
  collections,
  priceError,
  onEdit,
  onSubmit,
  onCancel,
}: PresetFormProps) {
  const { t } = useTranslation();
  return (
    <form onSubmit={onSubmit} className="mt-3 space-y-2">
      <p className="text-sm font-semibold text-paper-700 dark:text-paper-200">
        {t("copies.preset.heading")}
      </p>
      <Field label={t("collections.label")}>
        <select
          value={draft.collectionId}
          onChange={(event) => onEdit("collectionId", event.target.value)}
          className="field"
        >
          <option value="">{t("collections.none")}</option>
          {collections.map((collection) => (
            <option key={collection.id} value={collection.id}>
              {collection.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("copy.purchaseSource")}>
        <input
          type="text"
          value={draft.purchaseSource}
          maxLength={TEXT_CEILINGS.purchase_source}
          onChange={(event) => onEdit("purchaseSource", event.target.value)}
          className="field"
        />
      </Field>
      <Field label={t("copy.price")}>
        <input
          type="text"
          inputMode="decimal"
          value={draft.price}
          onChange={(event) => onEdit("price", event.target.value)}
          placeholder="12.99"
          aria-invalid={priceError}
          className="field"
        />
      </Field>
      <Field label={t("copy.currency")}>
        <input
          type="text"
          value={draft.currency}
          maxLength={3}
          onChange={(event) => onEdit("currency", event.target.value)}
          placeholder="EUR"
          className="field uppercase"
        />
      </Field>
      <Field label={t("copy.purchasedAt")}>
        <input
          type="date"
          value={draft.purchasedAt}
          onChange={(event) => onEdit("purchasedAt", event.target.value)}
          className="field"
        />
      </Field>
      {priceError && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {t("copy.priceInvalid")}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm">
          {t("common.save")}
        </Button>
        <Button variant="ghost" size="sm" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
        {label}
      </span>
      {children}
    </label>
  );
}
