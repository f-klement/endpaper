import type { SettingsOut } from "../../../api/generated/model";
import { useLibraryMode } from "../../../app/hooks";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { SettingsSection } from "../../components";
import AdminSettings from "../components/AdminSettings";
import SettingsSubPage from "../components/SettingsSubPage";
import ToggleField from "../components/ToggleField";
import { useSettings, type UseSettingsResult } from "../hooks";
import CreateRecordSet from "./components/CreateRecordSet";
import RecordSetCard from "./components/RecordSetCard";
import { useRecordSets } from "./hooks";

/**
 * A library's vendor record sets (ticket 896): the ebook packages a vendor
 * supplies as MARC records, each loaded, published and withdrawn as one.
 *
 * **Admin only and library mode only**, as every record set route is; the
 * gate is `AdminSettings`, and the sets are asked for only behind it, so a
 * member who is not an admin sends no request that is bound to be refused.
 */
export default function RecordSetsSettingsPage() {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  const state = useSettings();

  return (
    <SettingsSubPage icon="library" title={t("recordSets.title")}>
      {libraryMode ? (
        <AdminSettings state={state}>
          {(settings: SettingsOut) => (
            <>
              <HomeListingSection settings={settings} state={state} />
              <RecordSets />
            </>
          )}
        </AdminSettings>
      ) : (
        <p className="text-sm text-paper-600 text-center dark:text-paper-400">
          {t("recordSets.libraryModeOnly")}
        </p>
      )}
    </SettingsSubPage>
  );
}

/** Whether Home's unfiltered list shows the sets' Books (owner Q383). */
function HomeListingSection({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();
  return (
    <SettingsSection title={t("recordSets.homeTitle")} icon="list">
      <ToggleField
        label={t("recordSets.homeLabel")}
        hint={t("recordSets.homeHint")}
        checked={settings.home_lists_record_sets ?? false}
        disabled={state.isSaving}
        onChange={(checked) => state.save({ home_lists_record_sets: checked })}
      />
    </SettingsSection>
  );
}

/** The sets, each in its own card, and the form that makes another. */
function RecordSets() {
  const { t } = useTranslation();
  const sets = useRecordSets();

  if (sets.isLoading) return <Spinner label={t("common.loading")} />;
  if (sets.error != null)
    return (
      <ErrorState error={sets.error} fallback={t("recordSets.couldNotLoad")} />
    );
  return (
    <>
      {sets.sets.length === 0 && (
        <p className="text-sm text-paper-600 text-center dark:text-paper-400">
          {t("recordSets.empty")}
        </p>
      )}
      {sets.sets.map((recordSet) => (
        <RecordSetCard
          key={recordSet.id}
          recordSet={recordSet}
          folderFiles={sets.folderFiles}
        />
      ))}
      <CreateRecordSet
        isCreating={sets.isCreating}
        error={sets.createError}
        onCreate={sets.create}
      />
    </>
  );
}
