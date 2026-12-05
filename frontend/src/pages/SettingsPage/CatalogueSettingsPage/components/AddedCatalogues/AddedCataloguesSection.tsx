import { ErrorState } from "../../../../../components";
import { useTranslation } from "../../../../../i18n";
import { SettingsSection } from "../../../../components";
import AddCatalogueForm from "./AddCatalogueForm";
import AddedCatalogueRow from "./AddedCatalogueRow";
import { useAddedCatalogues } from "./hooks";
import { inReadersWords } from "./refusal";

/**
 * Catalogues an admin typed in by address, which this build has never heard of.
 *
 * **Drawn only once the server has answered with the list.** While it loads
 * and while it answers 404, which is how a deployment without the flag or
 * outside library mode says it offers none, there is no section at all, so a
 * library that cannot use it is never shown a door it cannot open.
 */
export default function AddedCataloguesSection() {
  const { t } = useTranslation();
  const { catalogues, setEnabled, remove, isWorking, error } =
    useAddedCatalogues();
  if (catalogues === undefined && error == null) return null;

  return (
    <SettingsSection title={t("catalogues.added.title")} icon="search">
      <p className="mb-3 text-sm text-paper-600 dark:text-paper-400">
        {t("catalogues.added.hint")}
      </p>
      {error != null && (
        <ErrorState
          error={inReadersWords(error, t)}
          fallback={t("catalogues.added.failed")}
        />
      )}
      {catalogues?.length === 0 && (
        <p className="mb-3 text-sm text-paper-600 dark:text-paper-400">
          {t("catalogues.added.empty")}
        </p>
      )}
      <ul className="space-y-3">
        {catalogues?.map((catalogue) => (
          <AddedCatalogueRow
            key={catalogue.key}
            catalogue={catalogue}
            isWorking={isWorking}
            onSwitch={setEnabled}
            onRemove={remove}
          />
        ))}
      </ul>
      <AddCatalogueForm />
    </SettingsSection>
  );
}
