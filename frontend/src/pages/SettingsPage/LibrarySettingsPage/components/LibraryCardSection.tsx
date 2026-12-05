import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import ToggleField from "../../components/ToggleField";

interface LibraryCardSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  saveError: unknown;
  onSave: (data: SettingsUpdate) => void;
}

/**
 * What a printed library card carries beyond the library's name, the
 * patron's name and the number: whether it shows the registration's end
 * date. Off by default, since a card outlives a renewal and a printed date
 * then reads as a lapse.
 *
 * **Saved on its own key** (`card_shows_valid_until`), never through the
 * library profile, whose save replaces the name and the hours whole.
 */
export default function LibraryCardSection({
  settings,
  isSaving,
  saveError,
  onSave,
}: LibraryCardSectionProps) {
  const { t } = useTranslation();
  return (
    <SettingsSection title={t("libraryCard.title")} icon="user">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryCard.explain")}
      </p>
      <div className="mt-4">
        <ToggleField
          label={t("libraryCard.validUntil")}
          hint={t("libraryCard.validUntilHint")}
          checked={settings.card_shows_valid_until ?? false}
          disabled={isSaving}
          onChange={(checked) => onSave({ card_shows_valid_until: checked })}
        />
      </div>
      {saveError != null && (
        <ErrorState
          error={saveError}
          fallback={t("common.somethingWentWrong")}
        />
      )}
    </SettingsSection>
  );
}
