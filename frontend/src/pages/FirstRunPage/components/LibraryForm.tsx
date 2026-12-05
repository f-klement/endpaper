import { Button } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import {
  LIBRARY_KINDS,
  LIBRARY_OPTIONS,
  presetOf,
  type LibraryKind,
  type LibraryOption,
  type LibraryOptions,
} from "../../../lib/libraryKinds";
import { SettingsSection } from "../../components";
import ChoiceCard from "./ChoiceCard";

interface LibraryFormProps {
  kind: LibraryKind | null;
  options: LibraryOptions;
  disabled: boolean;
  onChange: (kind: LibraryKind | null, options: LibraryOptions) => void;
  onDone: () => void;
}

const KIND_TITLES: Record<LibraryKind, MessageKey> = {
  public: "firstRun.kind.public",
  school: "firstRun.kind.school",
  archive: "firstRun.kind.archive",
  private: "firstRun.kind.private",
};

const KIND_HINTS: Record<LibraryKind, MessageKey> = {
  public: "firstRun.kind.publicHint",
  school: "firstRun.kind.schoolHint",
  archive: "firstRun.kind.archiveHint",
  private: "firstRun.kind.privateHint",
};

const OPTION_LABELS: Record<LibraryOption, MessageKey> = {
  public_catalogue_enabled: "firstRun.option.public_catalogue_enabled",
  public_availability_enabled: "firstRun.option.public_availability_enabled",
  public_catalogue_indexing_enabled:
    "firstRun.option.public_catalogue_indexing_enabled",
  overdue_patron_mail_enabled: "firstRun.option.overdue_patron_mail_enabled",
};

const OPTION_HINTS: Record<LibraryOption, MessageKey> = {
  public_catalogue_enabled: "firstRun.option.public_catalogue_enabledHint",
  public_availability_enabled:
    "firstRun.option.public_availability_enabledHint",
  public_catalogue_indexing_enabled:
    "firstRun.option.public_catalogue_indexing_enabledHint",
  overdue_patron_mail_enabled:
    "firstRun.option.overdue_patron_mail_enabledHint",
};

/**
 * The kind of library and the switches it presets, on one screen.
 *
 * **Picking a kind fills every switch in; changing a switch keeps the kind
 * highlighted**, because the kind is a starting point and never stored: only
 * the switches are written, so nothing here can disagree with them later.
 */
export default function LibraryForm({
  kind,
  options,
  disabled,
  onChange,
  onDone,
}: LibraryFormProps) {
  const { t } = useTranslation();

  return (
    <>
      <SettingsSection title={t("firstRun.kindTitle")} icon="library">
        <div className="grid gap-3 sm:grid-cols-2">
          {LIBRARY_KINDS.map((each) => (
            <ChoiceCard
              key={each}
              title={t(KIND_TITLES[each])}
              hint={t(KIND_HINTS[each])}
              pressed={kind === each}
              disabled={disabled}
              onChoose={() => onChange(each, presetOf(each))}
            />
          ))}
        </div>
      </SettingsSection>

      <SettingsSection title={t("firstRun.optionsTitle")} icon="settings">
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("firstRun.optionsHint")}
        </p>
        <div className="mt-3 space-y-3">
          {LIBRARY_OPTIONS.map((option) => (
            <label key={option} className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={options[option]}
                disabled={disabled}
                onChange={(event) =>
                  onChange(kind, { ...options, [option]: event.target.checked })
                }
                className="mt-0.5"
              />
              <span>
                <span className="block text-sm text-paper-700 dark:text-paper-200">
                  {t(OPTION_LABELS[option])}
                </span>
                <span className="block text-xs text-paper-600 dark:text-paper-400">
                  {t(OPTION_HINTS[option])}
                </span>
              </span>
            </label>
          ))}
        </div>
      </SettingsSection>

      <div className="flex justify-end">
        <Button isLoading={disabled} disabled={disabled} onClick={onDone}>
          {t("common.done")}
        </Button>
      </div>
    </>
  );
}
