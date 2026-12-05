import { useState, type FormEvent } from "react";

import {
  FeePer,
  type CollectionOut,
  type FeeRuleOut,
  type Locale,
  type PatronCategoryOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import type { MessageKey } from "../../../../i18n/en";
import { numericDate } from "../../../../lib/date";
import {
  decimalSeparator,
  feeExponent,
  formatFee,
} from "../../../../lib/money";
import {
  currentRule,
  fallsThroughTo,
  feeRefusal,
  FREE_TERMS,
  sameKey,
  termsBody,
  termsDraftOf,
  type RuleKey,
  type TermsDraft,
  type TermsProblem,
} from "../fees";
import type { RowCallbacks, UseFeesResult } from "../hooks";

/** The currency every amount on the grid is in, with its decimals. */
interface Money {
  currency: string;
  exponent: number;
  locale: Locale;
}

/** What names a key's two sides: the categories and collections by id. */
interface Names {
  categories: PatronCategoryOut[];
  collections: CollectionOut[];
}

/**
 * A row's heading: every patron, or the category's name. A retired category
 * is still in the list the server sends, so only a history row could miss.
 */
function categoryName(id: number | null, names: Names, t: Translate): string {
  if (id === null) return t("fees.rules.everyPatron");
  return (
    names.categories.find((each) => each.id === id)?.name ??
    t("fees.history.goneCategory")
  );
}

/**
 * A column's heading: every collection, or the collection's name. A deleted
 * collection, or one holding only books this admin may not see, is not in
 * the list, and is named only as gone.
 */
function collectionName(id: number | null, names: Names, t: Translate): string {
  if (id === null) return t("fees.rules.everyCollection");
  return (
    names.collections.find((each) => each.id === id)?.name ??
    t("fees.history.goneCollection")
  );
}

/** A key's row and column together, as a cell and the history name it. */
function keyName(key: RuleKey, names: Names, t: Translate): string {
  return t("fees.rules.key", {
    patrons: categoryName(key.category, names, t),
    collection: collectionName(key.collection, names, t),
  });
}

/** The sentence for each box `termsBody` could not read. */
const UNREADABLE: Record<TermsProblem, MessageKey> = {
  amount: "fees.rules.unreadable.amount",
  grace: "fees.rules.unreadable.grace",
  cap: "fees.rules.unreadable.cap",
};

/** A rule's terms as one phrase: "1.50 EUR a day, 3 days free, at most 10.00 EUR". */
function termsText(rule: FeeRuleOut, money: Money, t: Translate): string {
  if (rule.amount_minor === null) return t("fees.rules.free");
  const amount = (minor: number) =>
    formatFee(minor, money.currency, money.exponent, money.locale);
  const parts = [
    t(rule.per === FeePer.week ? "fees.rules.perWeek" : "fees.rules.perDay", {
      amount: amount(rule.amount_minor),
    }),
  ];
  const grace = rule.grace_days ?? 0;
  if (grace === 1) parts.push(t("fees.rules.graceOne"));
  if (grace > 1) parts.push(t("fees.rules.grace", { count: grace }));
  if (rule.cap_minor !== null) {
    parts.push(t("fees.rules.cap", { amount: amount(rule.cap_minor) }));
  }
  if (rule.skip_closed_days) parts.push(t("fees.rules.skipClosed"));
  return parts.join(", ");
}

/**
 * What a cell says: its own rule's terms, or which rule it falls through to,
 * or that nothing is charged there. The fall through is the point of the
 * grid: an empty cell is not "free", it is charged as the cell named.
 */
function cellText(
  rules: FeeRuleOut[],
  key: RuleKey,
  money: Money,
  names: Names,
  t: Translate,
): string {
  const own = currentRule(rules, key);
  if (own !== undefined) return termsText(own, money, t);
  const next = fallsThroughTo(rules, key);
  if (next === null) return t("fees.rules.nothing");
  return t("fees.rules.fallsThrough", { key: keyName(next, names, t) });
}

/**
 * The overdue rules as a grid of patron categories by collections, the
 * cell editor under it, and the history of replaced rules.
 *
 * **Every amount needs the stored currency's decimals**, so the grid waits
 * for a saved currency rather than guessing them. Rows are the categories in
 * use; a retired one's rules were superseded when it was retired, and the
 * history keeps them.
 */
export default function FeeRuleGrid({ fees }: { fees: UseFeesResult }) {
  const { t, locale } = useTranslation();
  const [editing, setEditing] = useState<RuleKey | null>(null);
  const { settings } = fees;
  if (settings === undefined) return null;
  const exponent = feeExponent(settings.currency_exponent);
  if (settings.currency === null || exponent === null) {
    return (
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.rules.needsCurrency")}
      </p>
    );
  }
  const money: Money = {
    currency: settings.currency,
    exponent,
    locale,
  };
  const names: Names = {
    categories: fees.categories,
    collections: fees.collections,
  };
  const rows: (number | null)[] = [
    null,
    ...fees.categories
      .filter((category) => category.retired_at == null)
      .map((category) => category.id),
  ];
  const columns: (number | null)[] = [
    null,
    ...fees.collections.map((collection) => collection.id),
  ];

  return (
    <div className="space-y-3">
      <h3 className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {t("fees.rules.title")}
      </h3>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.rules.explain")}
      </p>
      <div className="overflow-x-auto">
        <table className="text-sm border-collapse">
          <thead>
            <tr>
              <th />
              {columns.map((collection) => (
                <th
                  key={collection ?? "default"}
                  scope="col"
                  className="px-2 py-1 text-left text-xs font-semibold text-paper-600 dark:text-paper-400"
                >
                  {collectionName(collection, names, t)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((category) => (
              <tr key={category ?? "default"}>
                <th
                  scope="row"
                  className="px-2 py-1 text-left text-xs font-semibold text-paper-600 dark:text-paper-400"
                >
                  {categoryName(category, names, t)}
                </th>
                {columns.map((collection) => {
                  const key = { category, collection };
                  return (
                    <td key={collection ?? "default"} className="p-1 align-top">
                      <Cell
                        text={cellText(fees.rules, key, money, names, t)}
                        label={keyName(key, names, t)}
                        own={currentRule(fees.rules, key) !== undefined}
                        selected={editing !== null && sameKey(editing, key)}
                        onEdit={() => setEditing(key)}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing !== null && (
        <CellEditor
          // Keyed on the cell, so opening another starts from its own rule.
          key={`${editing.category}/${editing.collection}`}
          ruleKey={editing}
          rule={currentRule(fees.rules, editing)}
          title={keyName(editing, names, t)}
          money={money}
          isBusy={fees.isBusy}
          onSet={fees.setRule}
          onRemove={fees.removeRule}
          onClose={() => setEditing(null)}
        />
      )}
      <RuleHistory rules={fees.rules} money={money} names={names} />
    </div>
  );
}

/** One cell: a button reading what it charges, which opens its editor. */
function Cell({
  text,
  label,
  own,
  selected,
  onEdit,
}: {
  text: string;
  label: string;
  own: boolean;
  selected: boolean;
  onEdit: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onEdit}
      aria-pressed={selected}
      aria-label={`${label}: ${text}`}
      className={`w-40 min-h-12 px-2 py-1.5 rounded-lg border text-left text-xs ${
        own
          ? "border-paper-300 text-paper-800 dark:border-paper-600 dark:text-paper-100"
          : "border-dashed border-paper-200 text-paper-600 dark:border-paper-700 dark:text-paper-400"
      } ${selected ? "ring-2 ring-accent-500" : ""}`}
    >
      {text}
    </button>
  );
}

interface CellEditorProps {
  ruleKey: RuleKey;
  rule: FeeRuleOut | undefined;
  title: string;
  money: Money;
  isBusy: boolean;
  onSet: UseFeesResult["setRule"];
  onRemove: UseFeesResult["removeRule"];
  onClose: () => void;
}

/**
 * One cell's rule: its terms, saved as a charging rule, or made free, or
 * removed.
 *
 * **Free and remove are different gestures**, and both are offered: a free
 * rule charges nothing and stops the lookup, so "children pay nothing" holds
 * even on a shelf that charges everybody else; a removed rule lets the cell
 * fall through to the next one.
 */
function CellEditor({
  ruleKey,
  rule,
  title,
  money,
  isBusy,
  onSet,
  onRemove,
  onClose,
}: CellEditorProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<TermsDraft>(() =>
    termsDraftOf(rule, money.exponent, money.locale),
  );
  const [refusal, setRefusal] = useState<unknown>(null);
  const callbacks: RowCallbacks = { onSuccess: onClose, onError: setRefusal };

  const save = (event: FormEvent) => {
    event.preventDefault();
    const body = termsBody(draft, money.exponent, money.locale);
    if (typeof body === "string") {
      setRefusal(
        new Error(
          t(UNREADABLE[body], {
            separator: decimalSeparator(money.locale),
          }),
        ),
      );
      return;
    }
    setRefusal(null);
    onSet(ruleKey, body, callbacks);
  };

  return (
    <form
      onSubmit={save}
      aria-label={title}
      className="space-y-3 rounded-lg border border-paper-200 p-3 dark:border-paper-700"
    >
      <h4 className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {title}
      </h4>
      <TermsFields
        draft={draft}
        currency={money.currency}
        onChange={setDraft}
      />
      {refusal != null && (
        <ErrorState error={feeRefusal(refusal, t, "fees.rules.refused")} />
      )}
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("fees.rules.freeOrRemove")}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={isBusy}>
          {t("fees.rules.save")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          disabled={isBusy}
          onClick={() => onSet(ruleKey, FREE_TERMS, callbacks)}
        >
          {t("fees.rules.makeFree")}
        </Button>
        {rule !== undefined && (
          <Button
            type="button"
            size="sm"
            variant="danger"
            disabled={isBusy}
            onClick={() => onRemove(ruleKey, callbacks)}
          >
            {t("fees.rules.remove")}
          </Button>
        )}
        <Button type="button" size="sm" variant="ghost" onClick={onClose}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

/** The five boxes a charging rule takes. */
function TermsFields({
  draft,
  currency,
  onChange,
}: {
  draft: TermsDraft;
  currency: string;
  onChange: (draft: TermsDraft) => void;
}) {
  const { t } = useTranslation();
  const box =
    "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
  const label = "block text-xs text-paper-600 mb-1 dark:text-paper-400";
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="block">
        <span className={label}>{t("fees.rules.amount", { currency })}</span>
        <input
          type="text"
          inputMode="decimal"
          autoComplete="off"
          value={draft.amount}
          onChange={(event) =>
            onChange({ ...draft, amount: event.target.value })
          }
          className={box}
        />
      </label>
      <label className="block">
        <span className={label}>{t("fees.rules.per")}</span>
        <select
          value={draft.per}
          onChange={(event) =>
            onChange({ ...draft, per: event.target.value as FeePer })
          }
          className={box}
        >
          <option value={FeePer.day}>{t("fees.rules.day")}</option>
          <option value={FeePer.week}>{t("fees.rules.week")}</option>
        </select>
      </label>
      <label className="block">
        <span className={label}>{t("fees.rules.graceDays")}</span>
        <input
          type="text"
          inputMode="numeric"
          autoComplete="off"
          value={draft.grace}
          onChange={(event) =>
            onChange({ ...draft, grace: event.target.value })
          }
          className={box}
        />
      </label>
      <label className="block">
        <span className={label}>{t("fees.rules.capLabel", { currency })}</span>
        <input
          type="text"
          inputMode="decimal"
          autoComplete="off"
          value={draft.cap}
          placeholder={t("fees.rules.capNone")}
          onChange={(event) => onChange({ ...draft, cap: event.target.value })}
          className={box}
        />
      </label>
      <label className="flex items-center gap-2 text-sm sm:col-span-2">
        <input
          type="checkbox"
          checked={draft.skipClosedDays}
          onChange={(event) =>
            onChange({ ...draft, skipClosedDays: event.target.checked })
          }
        />
        <span className="text-paper-700 dark:text-paper-300">
          {t("fees.rules.skipClosedDays")}
        </span>
      </label>
    </div>
  );
}

/**
 * Every rule replaced or removed, newest first: what it charged, for which
 * key, and from when to when. The history is the server's table, so a fee
 * charged under an old rule can always be read against it.
 */
function RuleHistory({
  rules,
  money,
  names,
}: {
  rules: FeeRuleOut[];
  money: Money;
  names: Names;
}) {
  const { t } = useTranslation();
  const past = rules.filter((rule) => rule.superseded_at != null);
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-paper-700 dark:text-paper-200">
        {t("fees.history.title")}
      </summary>
      {past.length === 0 ? (
        <p className="mt-2 text-xs text-paper-600 dark:text-paper-400">
          {t("fees.history.none")}
        </p>
      ) : (
        <ul className="mt-2 space-y-1">
          {past.map((rule) => (
            <li
              key={rule.id}
              className="text-xs text-paper-700 dark:text-paper-300"
            >
              {t("fees.history.row", {
                key: keyName(
                  {
                    category: rule.category_id,
                    collection: rule.collection_id,
                  },
                  names,
                  t,
                ),
                terms: termsText(rule, money, t),
                from: numericDate(rule.created_at, money.locale),
                to: numericDate(rule.superseded_at, money.locale),
              })}
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
