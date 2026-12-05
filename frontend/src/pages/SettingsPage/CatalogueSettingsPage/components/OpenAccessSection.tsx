import { useState } from "react";

import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";

interface OpenAccessSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  onSave: (patch: SettingsUpdate) => void;
}

/**
 * The contact address an open access lookup sends Unpaywall and Crossref.
 *
 * **An admin's address, never a member's**: Unpaywall refuses a caller
 * without one, and it leaves this server with every lookup, so the hint asks
 * for a role address. Empty means a book page asks Crossref alone. A draft
 * saved by its own button, like the OAI-PMH contact address.
 */
export default function OpenAccessSection({
  settings,
  isSaving,
  onSave,
}: OpenAccessSectionProps) {
  const { t } = useTranslation();
  const stored = settings.open_access_email ?? "";
  const [address, setAddress] = useState(stored);

  return (
    <SettingsSection title={t("settings.openAccess.title")} icon="book">
      <div className="space-y-1.5">
        <label
          htmlFor="open-access-email"
          className="block text-xs font-medium text-paper-600 dark:text-paper-300"
        >
          {t("settings.openAccess.addressLabel")}
        </label>
        <input
          id="open-access-email"
          type="email"
          autoComplete="off"
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        />
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("settings.openAccess.addressHint")}
        </p>
        {address.trim() !== stored && (
          <Button
            size="sm"
            disabled={isSaving}
            onClick={() => onSave({ open_access_email: address.trim() })}
          >
            {t("settings.openAccess.addressSave")}
          </Button>
        )}
      </div>
    </SettingsSection>
  );
}
