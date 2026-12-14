import { useState, type FormEvent } from "react";

import type {
  PatronBatchEdit,
  PatronBatchOut,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { Button, ErrorState, Modal } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useLibraryMode } from "../../../app/hooks";
import { usePatronCategories } from "../../hooks";
import { usePatronBatchEdit } from "../hooks";

/** The category box: left as it is, no category (`""`), or a category's id. */
const KEEP = "keep";

/** What the expiry box does to every patron selected. */
type ExpiryChoice = "keep" | "set" | "clear";

interface BatchEditDialogProps {
  patronIds: readonly number[];
  onDone: (done: PatronBatchOut) => void;
  onClose: () => void;
}

/**
 * One category and one expiry set on every patron selected (ticket 882).
 * Each box opens on "leave as it is", so only what the admin chose is sent,
 * and the apply is held until one of them is chosen.
 */
export default function BatchEditDialog({
  patronIds,
  onDone,
  onClose,
}: BatchEditDialogProps) {
  const { t } = useTranslation();
  const batch = usePatronBatchEdit();
  // Undefined in a household, where no category box is drawn.
  const categories = usePatronCategories(useLibraryMode());
  const [category, setCategory] = useState(KEEP);
  const [expiry, setExpiry] = useState<ExpiryChoice>("keep");
  const [date, setDate] = useState("");
  const body = batchBody(patronIds, category, expiry, date);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (body === null || batch.isEditing) return;
    batch.edit(body, onDone);
  }

  return (
    <Modal
      title={t("patrons.batch.title", { count: patronIds.length })}
      onClose={onClose}
    >
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("patrons.batch.explain")}
        </p>
        {categories !== undefined && (
          <label className="block text-sm">
            <span className="block text-paper-700 mb-1 dark:text-paper-300">
              {t("patrons.category")}
            </span>
            <select
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
            >
              <option value={KEEP}>{t("patrons.batch.keep")}</option>
              <option value="">{t("patrons.noCategory")}</option>
              {categories.map((one) => (
                <option key={one.id} value={String(one.id)}>
                  {one.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="block text-sm">
          <span className="block text-paper-700 mb-1 dark:text-paper-300">
            {t("patrons.expiresOn")}
          </span>
          <select
            value={expiry}
            onChange={(event) => setExpiry(event.target.value as ExpiryChoice)}
            className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
          >
            <option value="keep">{t("patrons.batch.keep")}</option>
            <option value="set">{t("patrons.batch.setExpiry")}</option>
            <option value="clear">{t("patrons.noExpiry")}</option>
          </select>
        </label>
        {expiry === "set" && (
          <label className="block text-sm">
            <span className="block text-paper-700 mb-1 dark:text-paper-300">
              {t("patrons.batch.newExpiry")}
            </span>
            <input
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
            />
          </label>
        )}
        {batch.error != null && (
          <ErrorState
            error={worded(
              batch.error,
              t("patrons.refused.categoryUnavailable"),
            )}
            fallback={t("patrons.batch.couldNotApply")}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={body === null || batch.isEditing}>
            {batch.isEditing
              ? t("patrons.batch.applying")
              : t("patrons.batch.apply")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/**
 * The request for the boxes as they stand, or null while it would change
 * nothing: neither box chosen, or a date to set with none typed.
 */
function batchBody(
  patronIds: readonly number[],
  category: string,
  expiry: ExpiryChoice,
  date: string,
): PatronBatchEdit | null {
  const body: PatronBatchEdit = { patron_ids: [...patronIds] };
  if (category !== KEEP)
    body.category_id = category === "" ? null : Number(category);
  if (expiry === "clear") body.expires_on = null;
  if (expiry === "set") {
    if (date === "") return null;
    body.expires_on = date;
  }
  return "category_id" in body || "expires_on" in body ? body : null;
}

/** The retired category refusal in the reader's words; any other error as thrown. */
function worded(error: unknown, categoryUnavailable: string): unknown {
  return error instanceof ApiError && error.code === "category_unavailable"
    ? categoryUnavailable
    : error;
}
