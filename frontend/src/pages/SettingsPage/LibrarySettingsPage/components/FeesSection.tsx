import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type {
  FeeSettingsIn,
  FeeSettingsOut,
  Locale,
  PatronCategoryOut,
} from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import {
  decimalSeparator,
  feeExponent,
  feeForInput,
  parseFee,
} from "../../../../lib/money";
import { SettingsSection } from "../../../components";
import type { RowCallbacks, UseFeesResult } from "../hooks";
import { feeRefusal } from "../fees";
import FeeRuleGrid from "./FeeRuleGrid";

/** Match `PatronCategoryIn.name` in the backend's schemas/fees.py. */
const CATEGORY_NAME_MAX = 40;

/** Match `LOST_AFTER_DAYS_MAX` in the backend's schemas/fees.py. */
const LOST_AFTER_DAYS_MAX = 3650;

/**
 * The library's overdue fees: the switch and what it needs, the patron
 * categories, and the rules, in the order an admin sets them up.
 *
 * Drawn only for an admin in library mode, by the page: every fee route is
 * admin only and answers a household 404, so a household is never shown that
 * fees exist. **What a patron is charged is the server's**; this screen only
 * writes the rules and draws which one a cell falls through to.
 */
export default function FeesSection({ fees }: { fees: UseFeesResult }) {
  const { t } = useTranslation();
  const { settings } = fees;
  return (
    <SettingsSection title={t("fees.title")} icon="library">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.explain")}
      </p>
      {fees.error != null && <ErrorState error={fees.error} />}
      {settings !== undefined && (
        // Keyed on what was stored, so a save's answer starts the draft
        // again from what the server kept.
        <SettingsForm
          key={JSON.stringify(settings)}
          settings={settings}
          isBusy={fees.isBusy}
          onSave={fees.saveSettings}
        />
      )}
      <CategoriesList
        categories={fees.categories}
        isBusy={fees.isBusy}
        onAdd={fees.addCategory}
        onRename={fees.renameCategory}
        onRetire={fees.retireCategory}
      />
      <FeeRuleGrid fees={fees} />
    </SettingsSection>
  );
}

interface SettingsDraft {
  enabled: boolean;
  currency: string;
  blockAt: string;
  /** The lost copy settings (ticket 844): two amounts and a delay in days. */
  replacement: string;
  processing: string;
  lostAfterDays: string;
}

/** A box the draft could not be read from: an amount, or the delay. */
type Unreadable = "amount" | "days";

/** The body the settings are written as, or which kind of box was unreadable. */
function settingsBody(
  draft: SettingsDraft,
  exponent: number | null,
  locale: Locale,
): FeeSettingsIn | Unreadable {
  const amounts = amountsOf(draft, exponent, locale);
  if (amounts === undefined) return "amount";
  const days = daysOf(draft.lostAfterDays);
  if (days === undefined) return "days";
  return {
    enabled: draft.enabled,
    currency: draft.currency.trim().toUpperCase() || null,
    ...amounts,
    lost_after_days: days,
  };
}

type Amounts = Pick<
  FeeSettingsIn,
  "block_at_minor" | "lost_replacement_minor" | "lost_processing_minor"
>;

/**
 * The limit and the two lost amounts at the stored decimals, or `undefined`
 * where one cannot be read. **All three are cleared where they are not
 * offered**, a currency typed and not saved: an amount kept in the old
 * currency would be read in the new one, and the server refuses the change
 * while one stands (`currency_in_use`). This form sends both lost amounts
 * every time, so a change of currency clears them with the limit; the server
 * keeps one a write leaves out (owner, Q255), which this form never does.
 */
function amountsOf(
  draft: SettingsDraft,
  exponent: number | null,
  locale: Locale,
): Amounts | undefined {
  if (exponent === null) {
    return {
      block_at_minor: null,
      lost_replacement_minor: null,
      lost_processing_minor: null,
    };
  }
  const [block, replacement, processing] = [
    draft.blockAt,
    draft.replacement,
    draft.processing,
  ].map((raw) => parseFee(raw, exponent, locale));
  if (block === undefined || replacement === undefined) return undefined;
  if (processing === undefined) return undefined;
  return {
    block_at_minor: block,
    lost_replacement_minor: replacement,
    lost_processing_minor: processing,
  };
}

/**
 * The delay before an automatic declare lost: null for never, `undefined`
 * for anything but a whole number from 1 to `LOST_AFTER_DAYS_MAX`.
 */
function daysOf(raw: string): number | null | undefined {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  const days = Number(trimmed);
  return days >= 1 && days <= LOST_AFTER_DAYS_MAX ? days : undefined;
}

/** What the screen says of a box it could not read. */
function unreadableText(
  unreadable: Unreadable,
  t: Translate,
  locale: Locale,
): string {
  if (unreadable === "days") {
    return t("fees.lost.unreadableDays", { max: LOST_AFTER_DAYS_MAX });
  }
  return t("fees.unreadableAmount", { separator: decimalSeparator(locale) });
}

/**
 * The switch, the currency and the lending limit, saved together. The zone a
 * late day is read in is the library profile's (`LibraryProfileSection`).
 *
 * **The limit is an amount in the stored currency**, so it is offered only
 * once a currency is saved, and read at that currency's decimals. A currency
 * typed and not yet saved has no decimals this screen could trust: the server
 * sends them beside the code it holds.
 */
function SettingsForm({
  settings,
  isBusy,
  onSave,
}: {
  settings: FeeSettingsOut;
  isBusy: boolean;
  onSave: UseFeesResult["saveSettings"];
}) {
  const { t, locale } = useTranslation();
  const exponent = feeExponent(settings.currency_exponent);
  const [draft, setDraft] = useState<SettingsDraft>(() =>
    openingDraft(settings, exponent, locale),
  );
  const [refusal, setRefusal] = useState<unknown>(null);
  const limitExponent = limitExponentOf(settings, exponent, draft.currency);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const body = settingsBody(draft, limitExponent, locale);
    if (typeof body === "string") {
      setRefusal(new Error(unreadableText(body, t, locale)));
      return;
    }
    setRefusal(null);
    onSave(body, { onSuccess: () => {}, onError: setRefusal });
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {t(settings.in_force ? "fees.inForce" : "fees.notInForce")}
      </p>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.enabled}
          onChange={(event) =>
            setDraft({ ...draft, enabled: event.target.checked })
          }
          className="mt-1"
        />
        <span>
          <span className="block text-paper-700 dark:text-paper-300">
            {t("fees.enabled")}
          </span>
          <span className="block text-xs text-paper-600 dark:text-paper-400">
            {t("fees.enabledHint")}
          </span>
        </span>
      </label>
      <TextBox
        label={t("fees.currency")}
        hint={t("fees.currencyHint")}
        value={draft.currency}
        maxLength={3}
        onChange={(currency) => setDraft({ ...draft, currency })}
      />
      <LimitBox
        offered={limitExponent !== null}
        currency={settings.currency}
        value={draft.blockAt}
        onChange={(blockAt) => setDraft({ ...draft, blockAt })}
      />
      <LostSettings
        offered={limitExponent !== null}
        currency={settings.currency}
        draft={draft}
        onChange={setDraft}
      />
      {refusal != null && (
        <ErrorState error={feeRefusal(refusal, t, "fees.refused.settings")} />
      )}
      <Button type="submit" size="sm" disabled={isBusy}>
        {t("common.save")}
      </Button>
    </form>
  );
}

/**
 * The draft the form opens on: what the server stored, and the limit at the
 * stored decimals.
 */
function openingDraft(
  settings: FeeSettingsOut,
  exponent: number | null,
  locale: Locale,
): SettingsDraft {
  const amount = (minor: number | null) =>
    exponent === null ? "" : feeForInput(minor, exponent, locale);
  return {
    enabled: settings.enabled,
    currency: settings.currency ?? "",
    blockAt: amount(settings.block_at_minor),
    replacement: amount(settings.lost_replacement_minor),
    processing: amount(settings.lost_processing_minor),
    lostAfterDays: settings.lost_after_days?.toString() ?? "",
  };
}

/**
 * The decimals the limit is read at, or `null` where the limit is not
 * offered: no currency stored, or the box holds one not yet saved.
 */
function limitExponentOf(
  settings: FeeSettingsOut,
  exponent: number | null,
  currency: string,
): number | null {
  if (exponent === null) return null;
  return currency.trim().toUpperCase() === settings.currency ? exponent : null;
}

/** The limit's box, or the line saying a currency comes first. */
function LimitBox({
  offered,
  currency,
  value,
  onChange,
}: {
  offered: boolean;
  currency: string | null;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  if (!offered) {
    return (
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.blockAtNeedsCurrency")}
      </p>
    );
  }
  return (
    <TextBox
      label={t("fees.blockAt", { currency: currency ?? "" })}
      hint={t("fees.blockAtHint")}
      value={value}
      inputMode="decimal"
      onChange={onChange}
    />
  );
}

/**
 * What a lost copy is charged, and after how long a loan is declared lost
 * on its own (ticket 844). The two amounts are offered only where the limit
 * is, in the stored currency; the delay always, since an automatic declare
 * closes the loan whether or not anything is charged.
 */
function LostSettings({
  offered,
  currency,
  draft,
  onChange,
}: {
  offered: boolean;
  currency: string | null;
  draft: SettingsDraft;
  onChange: (draft: SettingsDraft) => void;
}) {
  const { t } = useTranslation();
  const code = currency ?? "";
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium text-paper-800 dark:text-paper-200">
        {t("fees.lost.title")}
      </legend>
      {offered && (
        <>
          <TextBox
            label={t("fees.lost.replacement", { currency: code })}
            hint={t("fees.lost.replacementHint")}
            value={draft.replacement}
            inputMode="decimal"
            onChange={(replacement) => onChange({ ...draft, replacement })}
          />
          <TextBox
            label={t("fees.lost.processing", { currency: code })}
            hint={t("fees.lost.processingHint")}
            value={draft.processing}
            inputMode="decimal"
            onChange={(processing) => onChange({ ...draft, processing })}
          />
        </>
      )}
      <TextBox
        label={t("fees.lost.after")}
        hint={t("fees.lost.afterHint")}
        value={draft.lostAfterDays}
        inputMode="numeric"
        onChange={(lostAfterDays) => onChange({ ...draft, lostAfterDays })}
      />
    </fieldset>
  );
}

/** One labelled box with its hint under it. */
function TextBox({
  label,
  hint,
  value,
  maxLength,
  inputMode,
  onChange,
}: {
  label: string;
  hint: string;
  value: string;
  maxLength?: number;
  inputMode?: "decimal" | "numeric";
  onChange: (value: string) => void;
}) {
  return (
    <label className="block text-sm">
      <span className="block text-paper-700 mb-1 dark:text-paper-300">
        {label}
      </span>
      <input
        type="text"
        value={value}
        maxLength={maxLength}
        inputMode={inputMode}
        autoComplete="off"
        onChange={(event) => onChange(event.target.value)}
        className="w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
      />
      <span className="block text-xs text-paper-600 mt-1 dark:text-paper-400">
        {hint}
      </span>
    </label>
  );
}

interface CategoriesListProps {
  categories: PatronCategoryOut[];
  isBusy: boolean;
  onAdd: UseFeesResult["addCategory"];
  onRename: UseFeesResult["renameCategory"];
  onRetire: UseFeesResult["retireCategory"];
}

/**
 * The patron categories in use, with rename and retire, and the box that adds
 * one. **Nothing is seeded**: a name in English would be wrong in a German
 * library, and a patron in no category is charged the rules for every
 * patron. A retired category is not listed; the rule history still names it.
 */
function CategoriesList({
  categories,
  isBusy,
  onAdd,
  onRename,
  onRetire,
}: CategoriesListProps) {
  const { t } = useTranslation();
  const current = categories.filter((category) => category.retired_at == null);
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {t("fees.categories.title")}
      </h3>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.categories.explain")}{" "}
        {/* A category's loan terms live with the desk's own rule, which a
            household also has, so they sit under Lending rather than here. */}
        <Link
          to="/settings/lending"
          className="text-accent-700 dark:text-accent-300"
        >
          {t("fees.categories.loanTerms")}
        </Link>
      </p>
      {current.length === 0 ? (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("fees.categories.none")}
        </p>
      ) : (
        <ul className="space-y-1.5">
          {current.map((category) => (
            <CategoryRow
              key={category.id}
              category={category}
              isBusy={isBusy}
              onRename={onRename}
              onRetire={onRetire}
            />
          ))}
        </ul>
      )}
      <AddCategory isBusy={isBusy} onAdd={onAdd} />
    </div>
  );
}

/** How many patrons a category holds, as a phrase. */
function patronCount(count: number, t: Translate): string {
  if (count === 0) return t("fees.categories.patronsNone");
  if (count === 1) return t("fees.categories.patronsOne");
  return t("fees.categories.patrons", { count });
}

/**
 * A refused retire in the reader's language, from the count the server sent:
 * it refuses while any patron is in the category and changes nothing.
 */
function retireRefusal(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || error.code !== "category_in_use") {
    return feeRefusal(error, t, "fees.categories.refused");
  }
  const count = error.count ?? 0;
  return new Error(
    count === 1
      ? t("fees.categories.inUseOne")
      : t("fees.categories.inUse", { count }),
  );
}

/** One category: its name and patron count, or the rename box in their place. */
function CategoryRow({
  category,
  isBusy,
  onRename,
  onRetire,
}: {
  category: PatronCategoryOut;
  isBusy: boolean;
  onRename: UseFeesResult["renameCategory"];
  onRetire: UseFeesResult["retireCategory"];
}) {
  const { t } = useTranslation();
  const [renaming, setRenaming] = useState(false);
  const [refusal, setRefusal] = useState<unknown>(null);
  const callbacks: RowCallbacks = {
    onSuccess: () => setRefusal(null),
    onError: setRefusal,
  };
  const retire = () => {
    if (
      window.confirm(
        t("fees.categories.retireConfirm", { name: category.name }),
      )
    ) {
      onRetire(category.id, callbacks);
    }
  };
  return (
    <li className="text-sm">
      {renaming ? (
        <NameBox
          initial={category.name}
          label={t("fees.categories.renameLabel", { name: category.name })}
          submitLabel={t("common.save")}
          isBusy={isBusy}
          onSubmit={(name, done) => onRename(category.id, name, done)}
          onDone={() => setRenaming(false)}
        />
      ) : (
        <div className="flex items-center gap-2">
          <span className="flex-1 text-paper-700 dark:text-paper-200">
            {category.name}{" "}
            <span className="text-xs text-paper-600 dark:text-paper-400">
              {patronCount(category.patron_count, t)}
            </span>
          </span>
          <Button size="sm" variant="ghost" onClick={() => setRenaming(true)}>
            {t("fees.categories.rename")}
          </Button>
          <Button size="sm" variant="danger" disabled={isBusy} onClick={retire}>
            {t("fees.categories.retire")}
          </Button>
        </div>
      )}
      {refusal != null && (
        <div className="mt-1">
          <ErrorState error={retireRefusal(refusal, t)} />
        </div>
      )}
    </li>
  );
}

/** The box that adds a category, cleared only once the server took it. */
function AddCategory({
  isBusy,
  onAdd,
}: {
  isBusy: boolean;
  onAdd: UseFeesResult["addCategory"];
}) {
  const { t } = useTranslation();
  return (
    <NameBox
      initial=""
      label={t("fees.categories.newLabel")}
      submitLabel={t("fees.categories.add")}
      isBusy={isBusy}
      clearOnDone
      onSubmit={onAdd}
    />
  );
}

/**
 * A category name box and its button, for adding and renaming alike, with a
 * refused name's sentence under it.
 */
function NameBox({
  initial,
  label,
  submitLabel,
  isBusy,
  clearOnDone = false,
  onSubmit,
  onDone,
}: {
  initial: string;
  label: string;
  submitLabel: string;
  isBusy: boolean;
  /** Empty the box once the server kept the name: the add box, not a rename. */
  clearOnDone?: boolean;
  onSubmit: (name: string, callbacks: RowCallbacks) => void;
  /** A rename's way back to the row, offered as Cancel too. */
  onDone?: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState(initial);
  const [refusal, setRefusal] = useState<unknown>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setRefusal(null);
    onSubmit(name.trim(), {
      onSuccess: () => {
        if (clearOnDone) setName("");
        onDone?.();
      },
      onError: setRefusal,
    });
  };
  return (
    <form onSubmit={submit} className="space-y-1">
      <div className="flex items-center gap-2">
        <input
          type="text"
          value={name}
          maxLength={CATEGORY_NAME_MAX}
          aria-label={label}
          placeholder={label}
          autoComplete="off"
          onChange={(event) => setName(event.target.value)}
          className="flex-1 px-3 py-1.5 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
        />
        <Button type="submit" size="sm" disabled={isBusy || !name.trim()}>
          {submitLabel}
        </Button>
        {onDone !== undefined && (
          <Button type="button" size="sm" variant="secondary" onClick={onDone}>
            {t("common.cancel")}
          </Button>
        )}
      </div>
      {refusal != null && (
        <ErrorState error={feeRefusal(refusal, t, "fees.categories.refused")} />
      )}
    </form>
  );
}
