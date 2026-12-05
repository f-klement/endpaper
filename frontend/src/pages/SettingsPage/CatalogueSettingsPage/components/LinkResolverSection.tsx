import { useState } from "react";

import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";

interface LinkResolverSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  onSave: (patch: SettingsUpdate) => void;
}

/**
 * The library's OpenURL link resolver, which a book page links out to as
 * "find it at my library".
 *
 * The server refuses an address that is not http or https, so a refusal
 * arrives as the save's error like any other. Empty means no book page shows
 * the link. A draft saved by its own button, like the open access address.
 */
export default function LinkResolverSection({
  settings,
  isSaving,
  onSave,
}: LinkResolverSectionProps) {
  const { t } = useTranslation();
  const stored = settings.link_resolver_url ?? "";
  const [address, setAddress] = useState(stored);

  return (
    <SettingsSection title={t("settings.linkResolver.title")} icon="link">
      <div className="space-y-1.5">
        <label
          htmlFor="link-resolver-url"
          className="block text-xs font-medium text-paper-600 dark:text-paper-300"
        >
          {t("settings.linkResolver.addressLabel")}
        </label>
        <input
          id="link-resolver-url"
          type="url"
          autoComplete="off"
          placeholder="https://"
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        />
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("settings.linkResolver.addressHint")}
        </p>
        {address.trim() !== stored && (
          <Button
            size="sm"
            disabled={isSaving}
            onClick={() => onSave({ link_resolver_url: address.trim() })}
          >
            {t("settings.linkResolver.addressSave")}
          </Button>
        )}
      </div>
    </SettingsSection>
  );
}
