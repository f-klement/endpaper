import { useState } from "react";

import type { LoanRuleIn } from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import type {
  CategoryTermsRow,
  TermsCallbacks,
  UseLoanTermsResult,
} from "../hooks";
import RuleFields, { termsRefusal } from "./RuleFields";

/**
 * The loan terms each patron category borrows under, and the category members
 * and admins borrow under.
 *
 * Drawn only for an admin in library mode, by the page: every route behind it
 * answers a household 404. **Which terms apply is the server's**
 * (`CategoryTermsOut.own`); a row draws it. Opting in starts from the default
 * terms the server answered for a category without its own, so its own terms
 * begin as a copy (design Q140), and clearing them deletes that copy.
 */
export default function LoanTermsSection({
  terms,
}: {
  terms: UseLoanTermsResult;
}) {
  const { t } = useTranslation();
  return (
    <SettingsSection title={t("settings.loanTerms.title")} icon="handshake">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("settings.loanTerms.explain")}
      </p>
      {terms.error != null && <ErrorState error={terms.error} />}
      <MemberCategoryPicker terms={terms} />
      {!terms.loaded ? null : terms.rows.length === 0 ? (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("settings.loanTerms.none")}
        </p>
      ) : (
        <ul className="space-y-3" aria-label={t("settings.loanTerms.title")}>
          {terms.rows.map((row) => (
            <TermsRow key={row.category.id} row={row} terms={terms} />
          ))}
        </ul>
      )}
    </SettingsSection>
  );
}

/** The button that opens a row's boxes, or closes them unsaved. */
function editingLabel(editing: boolean, own: boolean, t: Translate): string {
  if (editing) return t("common.cancel");
  return own ? t("settings.loanTerms.edit") : t("settings.loanTerms.optIn");
}

/** A row's own refusal state and the callbacks that set and clear it. */
function useRefusal(onSuccess: () => void = () => {}) {
  const [refusal, setRefusal] = useState<unknown>(null);
  const callbacks: TermsCallbacks = {
    onSuccess: () => {
      setRefusal(null);
      onSuccess();
    },
    onError: setRefusal,
  };
  return { refusal, callbacks };
}

/**
 * The category members and admins borrow under, or the default terms.
 *
 * Offers only the categories not retired, so a retired one cannot be picked;
 * the server refuses one anyway (409 `category_retired`), and that refusal is
 * drawn here.
 */
function MemberCategoryPicker({ terms }: { terms: UseLoanTermsResult }) {
  const { t } = useTranslation();
  const { refusal, callbacks } = useRefusal();
  // Its options are the loaded categories: before them a stored one has no option and the box would claim the default.
  if (terms.memberCategory === undefined || !terms.loaded) return null;
  const chosen = terms.memberCategory.category_id;
  return (
    <div className="space-y-1">
      <label className="block">
        <span className="text-sm">{t("settings.loanTerms.members")}</span>
        <select
          className="w-full rounded-lg border border-paper-300 p-2"
          value={chosen === null ? "" : String(chosen)}
          disabled={terms.isSaving}
          onChange={(event) =>
            terms.nameMemberCategory(
              event.target.value === "" ? null : Number(event.target.value),
              callbacks,
            )
          }
        >
          <option value="">{t("settings.loanTerms.default")}</option>
          {terms.rows.map(({ category }) => (
            <option key={category.id} value={String(category.id)}>
              {category.name}
            </option>
          ))}
        </select>
      </label>
      {refusal != null && <ErrorState error={pickerRefusal(refusal, t)} />}
    </div>
  );
}

/**
 * The picker's refusal in the reader's language. A category gone since the
 * list loaded answers 404 with no code, which `termsRefusal` would pass on in
 * the server's English.
 */
function pickerRefusal(error: unknown, t: Translate): unknown {
  if (error instanceof ApiError && error.status === 404) {
    return new Error(t("settings.loanTerms.categoryGone"));
  }
  return termsRefusal(error, t);
}

/** One category: which terms apply, and the boxes that give or change its own. */
function TermsRow({
  row,
  terms,
}: {
  row: CategoryTermsRow;
  terms: UseLoanTermsResult;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const { refusal, callbacks } = useRefusal(() => setEditing(false));
  const { category } = row;
  const own = row.terms?.own === true;
  const save = (rule: LoanRuleIn) =>
    terms.saveTerms(category.id, rule, callbacks);
  return (
    <li className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex-1 text-paper-700 dark:text-paper-200">
          {category.name}{" "}
          {row.terms !== undefined && (
            <span className="text-xs text-paper-600 dark:text-paper-400">
              {own
                ? t("settings.loanTerms.own")
                : t("settings.loanTerms.default")}
            </span>
          )}
        </span>
        {row.terms !== undefined && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setEditing(!editing)}
          >
            {editingLabel(editing, own, t)}
          </Button>
        )}
        {own && (
          <Button
            size="sm"
            variant="secondary"
            disabled={terms.isSaving}
            onClick={() => terms.clearTerms(category.id, callbacks)}
          >
            {t("settings.loanTerms.clear")}
          </Button>
        )}
      </div>
      {editing && row.terms !== undefined && (
        <RuleFields
          rule={row.terms.rule}
          isSaving={terms.isSaving}
          saveLabel={t("settings.loanTerms.save")}
          onSave={save}
        />
      )}
      {refusal != null && <ErrorState error={termsRefusal(refusal, t)} />}
    </li>
  );
}
