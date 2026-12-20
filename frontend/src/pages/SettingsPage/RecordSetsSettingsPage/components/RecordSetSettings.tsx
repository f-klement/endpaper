import { useState } from "react";

import type { RecordSetOut } from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import ToggleField from "../../components/ToggleField";
import type { UseRecordSetResult } from "../hooks";
import { RECORD_SET_CAPS } from "../types";

const INPUT =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";

interface RecordSetSettingsProps {
  recordSet: RecordSetOut;
  set: UseRecordSetResult;
}

/** A set's name, its three switches and its public note. */
export default function RecordSetSettings({
  recordSet,
  set,
}: RecordSetSettingsProps) {
  return (
    <div className="space-y-4">
      <Switches recordSet={recordSet} set={set} />
      <TextSetting
        labelKey="recordSets.name"
        saved={recordSet.name}
        maxLength={RECORD_SET_CAPS.name}
        required
        isSaving={set.isUpdating}
        onSave={(name) => set.update({ name })}
      />
      <TextSetting
        labelKey="recordSets.note"
        hintKey="recordSets.noteHint"
        saved={recordSet.public_note ?? ""}
        maxLength={RECORD_SET_CAPS.public_note}
        multiline
        isSaving={set.isUpdating}
        onSave={(note) => set.update({ public_note: note || null })}
      />
    </div>
  );
}

/**
 * The catalogue, SRU and OAI switches.
 *
 * **SRU and OAI are a narrowing of the catalogue** (decision D1): the server
 * refuses either on while the catalogue is off, so they are disabled here
 * until it is on, and turning the catalogue off sends all three off in one
 * write. Sending the catalogue alone would be refused while a door is open.
 */
function Switches({ recordSet, set }: RecordSetSettingsProps) {
  const { t } = useTranslation();
  const doorsShut = !recordSet.published || set.isUpdating;
  return (
    <div className="space-y-3">
      <ToggleField
        label={t("recordSets.published")}
        hint={t("recordSets.publishedHint")}
        checked={recordSet.published}
        disabled={set.isUpdating}
        onChange={(published) =>
          set.update(
            published ? { published } : { published, sru: false, oai: false },
          )
        }
      />
      <ToggleField
        label={t("recordSets.sru")}
        checked={recordSet.sru}
        disabled={doorsShut}
        onChange={(sru) => set.update({ sru })}
      />
      <ToggleField
        label={t("recordSets.oai")}
        hint={t("recordSets.doorsHint")}
        checked={recordSet.oai}
        disabled={doorsShut}
        onChange={(oai) => set.update({ oai })}
      />
    </div>
  );
}

interface TextSettingProps {
  labelKey: "recordSets.name" | "recordSets.note";
  hintKey?: "recordSets.noteHint";
  saved: string;
  maxLength: number;
  /** A box of several lines, for a note that runs to a paragraph. */
  multiline?: boolean;
  required?: boolean;
  isSaving: boolean;
  onSave: (value: string) => void;
}

/** One text field and its save, offered once it differs from what is stored. */
function TextSetting({
  labelKey,
  hintKey,
  saved,
  maxLength,
  multiline = false,
  required = false,
  isSaving,
  onSave,
}: TextSettingProps) {
  const { t } = useTranslation();
  const [value, setValue] = useState(saved);
  const trimmed = value.trim();
  const unchanged = trimmed === saved;
  const field = {
    value,
    maxLength,
    className: `${INPUT} mt-1`,
  };
  return (
    <form
      className="space-y-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        onSave(trimmed);
      }}
    >
      <label className="block text-sm text-paper-700 dark:text-paper-200">
        {t(labelKey)}
        {multiline ? (
          <textarea
            {...field}
            rows={3}
            onChange={(event) => setValue(event.target.value)}
          />
        ) : (
          <input
            {...field}
            onChange={(event) => setValue(event.target.value)}
          />
        )}
      </label>
      {hintKey && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t(hintKey)}
        </p>
      )}
      {!unchanged && (
        <Button
          type="submit"
          size="sm"
          isLoading={isSaving}
          disabled={required && trimmed === ""}
        >
          {t("common.save")}
        </Button>
      )}
    </form>
  );
}
