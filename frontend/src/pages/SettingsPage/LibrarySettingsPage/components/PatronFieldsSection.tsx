import { useState, type FormEvent } from "react";

import type { PatronFieldOut } from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import type { RenameCallbacks } from "../hooks";

/** Matches `PATRON_FIELD_NAME_MAX` in the backend's models.py. A courtesy, not
 * a check: the server is the authority. */
const NAME_MAX = 40;

interface PatronFieldsSectionProps {
  fields: PatronFieldOut[];
  isBusy: boolean;
  error: unknown;
  onDefine: (name: string) => void;
  onRename: (fieldId: number, name: string, callbacks: RenameCallbacks) => void;
  onRemove: (fieldId: number) => void;
}

/**
 * The details an admin keeps on every patron record beyond the columns
 * Endpaper has (ticket 880), each one line of text filled in on the patron
 * form. Admin only, as every patron route is.
 *
 * **A refused rename keeps the row open with the name typed**, and its
 * sentence beside that row, for `CustomFieldsSection`'s reason: the 409 for a
 * name already taken is answered by editing what was typed.
 */
export default function PatronFieldsSection({
  fields,
  isBusy,
  error,
  onDefine,
  onRename,
  onRemove,
}: PatronFieldsSectionProps) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [renamingId, setRenamingId] = useState<number | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [renameError, setRenameError] = useState<unknown>(null);

  function stopRenaming() {
    setRenamingId(null);
    setRenameError(null);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    onDefine(trimmed);
    setName("");
  }

  /** Rename, closing the row only once the server has said yes. */
  function saveRename(fieldId: number) {
    const trimmed = renameDraft.trim();
    if (!trimmed) return;
    setRenameError(null);
    onRename(fieldId, trimmed, {
      onSuccess: stopRenaming,
      onError: setRenameError,
    });
  }

  return (
    <SettingsSection title={t("patronFields.title")} icon="user">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patronFields.explain")}
      </p>

      <Refusal error={error} />

      {fields.length === 0 ? (
        <p className="text-sm text-paper-600 italic dark:text-paper-400">
          {t("patronFields.none")}
        </p>
      ) : (
        <ul className="space-y-2">
          {fields.map((field) => (
            <li key={field.id} className="text-sm">
              {renamingId === field.id ? (
                <RenameRow
                  field={field}
                  draft={renameDraft}
                  error={renameError}
                  isBusy={isBusy}
                  onDraft={setRenameDraft}
                  onSave={() => saveRename(field.id)}
                  onCancel={stopRenaming}
                />
              ) : (
                <FieldSummary
                  field={field}
                  isBusy={isBusy}
                  onStartRename={() => {
                    setRenamingId(field.id);
                    setRenameDraft(field.name);
                    setRenameError(null);
                  }}
                  onRemove={onRemove}
                />
              )}
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={submit} className="flex flex-wrap gap-2 items-end">
        <label className="flex-1 min-w-40">
          <span className="text-xs text-paper-600 dark:text-paper-400">
            {t("patronFields.nameLabel")}
          </span>
          <input
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={NAME_MAX}
            placeholder={t("patronFields.namePlaceholder")}
            className="w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
          />
        </label>
        <Button type="submit" size="sm" disabled={isBusy || !name.trim()}>
          {t("patronFields.addButton")}
        </Button>
      </form>
    </SettingsSection>
  );
}

interface RenameRowProps {
  field: PatronFieldOut;
  draft: string;
  error: unknown;
  isBusy: boolean;
  onDraft: (draft: string) => void;
  onSave: () => void;
  onCancel: () => void;
}

/** The rename box, and a refused rename's sentence under it. */
function RenameRow({
  field,
  draft,
  error,
  isBusy,
  onDraft,
  onSave,
  onCancel,
}: RenameRowProps) {
  const { t } = useTranslation();
  return (
    <>
      <div className="flex items-center gap-2">
        <input
          type="text"
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          maxLength={NAME_MAX}
          aria-label={t("patronFields.renameLabel", { name: field.name })}
          className="flex-1 px-3 py-1.5 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
        />
        <Button size="sm" onClick={onSave} disabled={isBusy}>
          {t("common.save")}
        </Button>
        <Button size="sm" variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
      {error != null && (
        <div className="mt-1">
          <Refusal error={error} />
        </div>
      )}
    </>
  );
}

/** A field's name with its edit and delete. */
function FieldSummary({
  field,
  isBusy,
  onStartRename,
  onRemove,
}: {
  field: PatronFieldOut;
  isBusy: boolean;
  onStartRename: () => void;
  onRemove: (fieldId: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-2">
      <span className="flex-1 text-paper-700 dark:text-paper-200">
        {field.name}
      </span>
      <Button size="sm" variant="ghost" onClick={onStartRename}>
        {t("common.edit")}
      </Button>
      <Button
        size="sm"
        variant="danger"
        disabled={isBusy}
        onClick={() => {
          // A confirm, since a delete takes every patron's value with it
          // and there is no undo.
          if (
            window.confirm(
              t("patronFields.deleteConfirm", { name: field.name }),
            )
          ) {
            onRemove(field.id);
          }
        }}
      >
        {t("common.delete")}
      </Button>
    </div>
  );
}

/** The refusals this section words itself, by the `code` the server sent. */
const REFUSALS: Partial<Record<string, MessageKey>> = {
  field_name_taken: "patronFields.refused.nameTaken",
  fields_full: "patronFields.refused.full",
};

/** A refusal, worded in the reader's language where its code is known; nothing before one. */
function Refusal({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (error == null) return null;
  const key =
    error instanceof ApiError && error.code !== undefined
      ? REFUSALS[error.code]
      : undefined;
  return <ErrorState error={key === undefined ? error : t(key)} />;
}
