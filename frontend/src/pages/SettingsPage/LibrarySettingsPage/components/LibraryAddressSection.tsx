import { useState } from "react";

import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";

interface LibraryAddressSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  saveError: unknown;
  onSave: (data: SettingsUpdate) => void;
}

/**
 * The library's own web address, which a patron's invite link is built from
 * (owner, Q49).
 *
 * **Typed by an admin, because a link built from the address a request came
 * in on could be forged by whoever sent the request.** The server checks it
 * is https with no query or fragment and answers 400 otherwise, so this field
 * checks nothing itself. An empty save clears it.
 */
export default function LibraryAddressSection({
  settings,
  isSaving,
  saveError,
  onSave,
}: LibraryAddressSectionProps) {
  const { t } = useTranslation();
  const stored = settings.library_web_address ?? "";

  return (
    <SettingsSection title={t("libraryAddress.title")} icon="library">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryAddress.explain")}
      </p>
      {/* Keyed on the stored address, so the draft starts again from it
          whenever it changes; a draft held past that would offer to save over
          the newer address. */}
      <AddressDraft
        key={stored}
        stored={stored}
        isSaving={isSaving}
        onSave={onSave}
      />
      {saveError != null && (
        <ErrorState
          error={saveError}
          fallback={t("common.somethingWentWrong")}
        />
      )}
    </SettingsSection>
  );
}

interface AddressDraftProps {
  stored: string;
  isSaving: boolean;
  onSave: (data: SettingsUpdate) => void;
}

function AddressDraft({ stored, isSaving, onSave }: AddressDraftProps) {
  const { t } = useTranslation();
  const [address, setAddress] = useState(stored);
  const draft = address.trim();

  return (
    <div className="mt-4 space-y-1.5">
      <label
        htmlFor="library-web-address"
        className="block text-xs font-medium text-paper-600 dark:text-paper-300"
      >
        {t("libraryAddress.label")}
      </label>
      <input
        id="library-web-address"
        type="url"
        autoComplete="off"
        value={address}
        onChange={(event) => setAddress(event.target.value)}
        className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
      />
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryAddress.hint")}
      </p>
      {draft !== stored && (
        <Button
          size="sm"
          disabled={isSaving}
          onClick={() => onSave({ library_web_address: draft })}
        >
          {t("libraryAddress.save")}
        </Button>
      )}
    </div>
  );
}
