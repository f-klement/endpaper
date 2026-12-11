import { useEffect, useId, useRef, useState } from "react";

import type {
  ShelfTermsIn,
  ShelfTermsOut,
  TermsKeyOut,
} from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import {
  useShelfKey,
  type ShelfKey,
  type TermsCallbacks,
  type UseShelfTermsResult,
} from "../hooks";
import { ShelfRuleFields, termsRefusal } from "./RuleFields";

/** What names a key's two sides, by id. */
interface Names {
  collections: UseShelfTermsResult["collections"];
  categories: UseShelfTermsResult["categories"];
}

/**
 * The loan period and renewals a collection lends under, for every borrower
 * and per patron category on it (848).
 *
 * Drawn only for an admin in library mode, by the page, as the terms per
 * category. Rows are collections, columns are every borrower and then each
 * category, as the fees grid lays out its keys. Every cell says what a loan
 * under it reads and where that comes from (`useShelfTerms`); an opened key
 * draws the server's own answer. A collection's terms carry no limit (owner,
 * Q194), so the editor has no limit box.
 *
 * Opening a key moves focus into its editor, and closing it returns focus to
 * the cell that opened it: the editor is drawn below the grid, off screen on
 * a long one, and a control that unmounts while focused drops focus to the
 * page.
 */
export default function ShelfTermsSection({
  terms,
}: {
  terms: UseShelfTermsResult;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<ShelfKey | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const editorId = useId();
  const names: Names = {
    collections: terms.collections,
    categories: terms.categories,
  };
  const close = () => {
    setEditing(null);
    opener.current?.focus();
  };
  return (
    <SettingsSection title={t("settings.shelfTerms.title")} icon="handshake">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("settings.shelfTerms.order")}
      </p>
      {terms.error != null && <ErrorState error={terms.error} />}
      {!terms.loaded ? null : terms.collections.length === 0 ? (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("settings.shelfTerms.none")}
        </p>
      ) : (
        <ShelfGrid
          terms={terms}
          names={names}
          editing={editing}
          editorId={editorId}
          onEdit={(key, cell) => {
            opener.current = cell;
            setEditing(key);
          }}
        />
      )}
      {editing !== null && (
        <ShelfEditor
          // Keyed on the key, so opening another starts from its own answer.
          key={`${editing.collectionId}/${editing.categoryId}`}
          id={editorId}
          shelfKey={editing}
          terms={terms}
          names={names}
          onClose={close}
        />
      )}
    </SettingsSection>
  );
}

/** One set of terms in words. */
function termsText(rule: ShelfTermsIn, t: Translate): string {
  const renewals = rule.renewals_allowed;
  if (rule.loan_period_days === null) {
    return t("settings.shelfTerms.noDueDate", { renewals });
  }
  if (rule.loan_period_days === 1) {
    return t("settings.shelfTerms.oneDay", { renewals });
  }
  return t("settings.shelfTerms.days", {
    days: rule.loan_period_days,
    renewals,
  });
}

function categoryName(id: number, names: Names, t: Translate): string {
  return (
    names.categories.find((each) => each.id === id)?.name ??
    t("fees.history.goneCategory")
  );
}

function collectionName(id: number, names: Names, t: Translate): string {
  return (
    names.collections.find((each) => each.id === id)?.name ??
    t("fees.history.goneCollection")
  );
}

/** The key a fallback came from, in words; null is the built in terms. */
function sourceText(
  source: TermsKeyOut | null,
  names: Names,
  t: Translate,
): string {
  if (source === null) return t("settings.shelfTerms.from.builtIn");
  const { category_id: category, collection_id: collection } = source;
  if (collection === null) {
    return category === null
      ? t("settings.shelfTerms.from.default")
      : t("settings.shelfTerms.from.category", {
          category: categoryName(category, names, t),
        });
  }
  return t("settings.shelfTerms.from.collection", {
    collection: collectionName(collection, names, t),
  });
}

/** What a key reads: its own terms, or its fallback and where that came from. */
function answerText(answer: ShelfTermsOut, names: Names, t: Translate): string {
  if (answer.own) return termsText(answer.rule, t);
  return t("settings.shelfTerms.fallsBack", {
    source: sourceText(answer.source, names, t),
    terms: termsText(answer.rule, t),
  });
}

/** A column's heading: every borrower, or the category. */
function whoName(categoryId: number | null, names: Names, t: Translate) {
  return categoryId === null
    ? t("settings.shelfTerms.everyBorrower")
    : categoryName(categoryId, names, t);
}

/** A key's heading: the collection, then every borrower or the category. */
function keyName(key: ShelfKey, names: Names, t: Translate): string {
  return t("settings.shelfTerms.key", {
    collection: collectionName(key.collectionId, names, t),
    who: whoName(key.categoryId, names, t),
  });
}

function sameKey(a: ShelfKey | null, b: ShelfKey): boolean {
  return (
    a !== null &&
    a.collectionId === b.collectionId &&
    a.categoryId === b.categoryId
  );
}

const OWN_CELL =
  "border-paper-300 text-paper-800 dark:border-paper-600 dark:text-paper-100";
const FALLBACK_CELL =
  "border-dashed border-paper-200 text-paper-600 dark:border-paper-700 dark:text-paper-400";

/**
 * One key's button. `aria-expanded` and `aria-controls` rather than
 * `aria-pressed`: it opens the editor, it does not toggle a state.
 */
function ShelfCell({
  shelfKey,
  answer,
  names,
  open,
  editorId,
  onEdit,
}: {
  shelfKey: ShelfKey;
  answer: ShelfTermsOut | undefined;
  names: Names;
  open: boolean;
  editorId: string;
  onEdit: (key: ShelfKey, cell: HTMLElement) => void;
}) {
  const { t } = useTranslation();
  const text = answer === undefined ? "" : answerText(answer, names, t);
  return (
    <button
      type="button"
      onClick={(event) => onEdit(shelfKey, event.currentTarget)}
      aria-expanded={open}
      aria-controls={open ? editorId : undefined}
      aria-label={`${keyName(shelfKey, names, t)}: ${text}`}
      className={`w-40 min-h-12 px-2 py-1.5 rounded-lg border text-left text-xs ${
        answer?.own === true ? OWN_CELL : FALLBACK_CELL
      } ${open ? "ring-2 ring-accent-500" : ""}`}
    >
      {text}
    </button>
  );
}

function ShelfGrid({
  terms,
  names,
  editing,
  editorId,
  onEdit,
}: {
  terms: UseShelfTermsResult;
  names: Names;
  editing: ShelfKey | null;
  editorId: string;
  onEdit: (key: ShelfKey, cell: HTMLElement) => void;
}) {
  const { t } = useTranslation();
  const columns: (number | null)[] = [
    null,
    ...terms.categories.map((category) => category.id),
  ];
  const heading =
    "px-2 py-1 text-left text-xs font-semibold text-paper-600 dark:text-paper-400";
  return (
    <div className="overflow-x-auto">
      <table
        className="text-sm border-collapse"
        aria-label={t("settings.shelfTerms.title")}
      >
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">
                {t("settings.shelfTerms.collection")}
              </span>
            </th>
            {columns.map((category) => (
              <th key={category ?? "every"} scope="col" className={heading}>
                {whoName(category, names, t)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {terms.collections.map((collection) => (
            <tr key={collection.id}>
              <th scope="row" className={heading}>
                {collection.name}
              </th>
              {columns.map((category) => {
                const key = {
                  collectionId: collection.id,
                  categoryId: category,
                };
                return (
                  <td key={category ?? "every"} className="p-1 align-top">
                    <ShelfCell
                      shelfKey={key}
                      answer={terms.answer(key)}
                      names={names}
                      open={sameKey(editing, key)}
                      editorId={editorId}
                      onEdit={onEdit}
                    />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The editor's own GET failed: worded where the server answered (the key's
 * collection deleted, or withheld since the list was read), and an unreachable
 * server as `ErrorState` words it.
 */
function readFailure(error: unknown, t: Translate): unknown {
  return error instanceof ApiError
    ? new Error(t("settings.shelfTerms.unreadable"))
    : error;
}

/**
 * One key: what it reads and where from, the boxes that give or change its own
 * terms, prefilled from the server's answer, and the clear that returns it to
 * its fallback.
 */
function ShelfEditor({
  id,
  shelfKey,
  terms,
  names,
  onClose,
}: {
  id: string;
  shelfKey: ShelfKey;
  terms: UseShelfTermsResult;
  names: Names;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { answer, error } = useShelfKey(shelfKey);
  const [refusal, setRefusal] = useState<unknown>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);
  const callbacks: TermsCallbacks = {
    onSuccess: onClose,
    onError: setRefusal,
  };
  const title = keyName(shelfKey, names, t);
  return (
    <section id={id} aria-label={title} className="space-y-2 text-sm">
      <h3
        ref={heading}
        tabIndex={-1}
        className="font-semibold text-paper-900 dark:text-paper-100"
      >
        {title}
      </h3>
      {error != null && <ErrorState error={readFailure(error, t)} />}
      {answer !== undefined && (
        <>
          <p className="text-xs text-paper-600 dark:text-paper-400">
            {answer.own
              ? t("settings.loanTerms.own")
              : answerText(answer, names, t)}
          </p>
          <ShelfRuleFields
            // Keyed on the answer, so one read again after a lost write
            // reaches the boxes rather than the first answer staying in them.
            key={`${answer.own}/${answer.rule.loan_period_days}/${answer.rule.renewals_allowed}/${answer.rule.renew_not_before_days}`}
            rule={answer.rule}
            isSaving={terms.isSaving}
            saveLabel={t("settings.loanTerms.save")}
            onSave={(rule) => terms.saveTerms(shelfKey, rule, callbacks)}
          />
        </>
      )}
      <div className="flex flex-wrap gap-2">
        {answer?.own === true && (
          <Button
            size="sm"
            variant="secondary"
            disabled={terms.isSaving}
            onClick={() => terms.clearTerms(shelfKey, callbacks)}
          >
            {t("settings.shelfTerms.clear")}
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={onClose}>
          {t("common.close")}
        </Button>
      </div>
      {refusal != null && <ErrorState error={termsRefusal(refusal, t)} />}
    </section>
  );
}
