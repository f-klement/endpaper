import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { useTranslation } from "../../../../i18n";
import ToggleField from "../../components/ToggleField";

interface AutomaticPrintSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  onSave: (data: SettingsUpdate) => void;
}

/**
 * The three switches that queue print jobs without anybody asking: a spine
 * and an item label when a copy is given its accession number, a library card
 * when a card number is issued, and a letter for an overdue patron the notice
 * cannot email. All off by default, since a library without a printer would
 * otherwise collect jobs nobody prints.
 *
 * Each saves on its own key; the save banner of the page says how it went.
 */
export default function AutomaticPrintSection({
  settings,
  isSaving,
  onSave,
}: AutomaticPrintSectionProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      <ToggleField
        label={t("print.automatic.labels")}
        hint={t("print.automatic.labelsHint")}
        checked={settings.print_labels_at_accession ?? false}
        disabled={isSaving}
        onChange={(checked) => onSave({ print_labels_at_accession: checked })}
      />
      <ToggleField
        label={t("print.automatic.card")}
        hint={t("print.automatic.cardHint")}
        checked={settings.print_card_at_issue ?? false}
        disabled={isSaving}
        onChange={(checked) => onSave({ print_card_at_issue: checked })}
      />
      <ToggleField
        label={t("print.automatic.notices")}
        hint={t("print.automatic.noticesHint")}
        checked={settings.print_overdue_notices ?? false}
        disabled={isSaving}
        onChange={(checked) => onSave({ print_overdue_notices: checked })}
      />
    </div>
  );
}
