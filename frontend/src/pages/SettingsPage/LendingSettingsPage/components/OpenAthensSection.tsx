import { useState } from "react";

import type { OpenAthensSettingsOut } from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import SecretField from "../../components/SecretField";
import type { UseOpenAthensSettingsResult } from "../hooks";

const INPUT =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";
const LABEL = "block text-xs font-medium text-paper-600 dark:text-paper-300";
const HINT = "text-xs text-paper-600 dark:text-paper-400";

/** Where OpenAthens sends a patron with no session: the patron page that signs them in. */
const CALLBACK_PATH = "/patron/openathens";

/**
 * The library's OpenAthens connector: the settings, the callback address to
 * enter at OpenAthens, and what is sent there about a patron. Experimental:
 * verified against OpenAthens' documentation only.
 *
 * Drawn in library mode alone, by the page. The server checks every field and
 * answers 422 with what is wrong. **The API key is `SecretField`'s**, never
 * read back, as `LcpSection`'s password is.
 */
export default function OpenAthensSection({
  openAthens,
}: {
  openAthens: UseOpenAthensSettingsResult;
}) {
  const { t } = useTranslation();
  const stored = openAthens.settings;
  if (stored === undefined && openAthens.error == null) return null;

  return (
    <SettingsSection title={t("openathens.title")} icon="lock">
      <p className={HINT}>{t("openathens.experimental")}</p>
      <p className={HINT}>
        {t("openathens.explain", {
          callback: `${window.location.origin}${CALLBACK_PATH}`,
        })}
      </p>
      <p className={HINT}>{t("openathens.privacy")}</p>
      {stored !== undefined && (
        <>
          {/* Before the save that would draw a new key and give every patron a new account. */}
          {stored.pseudonym_key_unreadable && (
            <p
              role="alert"
              className="text-sm text-danger-600 dark:text-danger-300"
            >
              {t("openathens.pseudonymKeyUnreadable")}
            </p>
          )}
          {/* Keyed on what is stored, so the draft starts again from each save. */}
          <Draft
            key={JSON.stringify(stored)}
            stored={stored}
            openAthens={openAthens}
          />
          <p className={HINT}>
            {t(
              stored.configured
                ? "openathens.configured"
                : "openathens.notConfigured",
            )}
          </p>
        </>
      )}
      {openAthens.error != null && (
        <ErrorState
          error={openAthens.error}
          fallback={t("common.somethingWentWrong")}
        />
      )}
    </SettingsSection>
  );
}

function Draft({
  stored,
  openAthens,
}: {
  stored: OpenAthensSettingsOut;
  openAthens: UseOpenAthensSettingsResult;
}) {
  const { t } = useTranslation();
  const [uri, setUri] = useState(stored.connection_uri);
  const [connectionId, setConnectionId] = useState(stored.connection_id);

  // Absent keeps the stored key, and "" clears it.
  const save = (apiKey?: string) =>
    openAthens.save({
      connection_uri: uri.trim(),
      connection_id: connectionId.trim(),
      ...(apiKey === undefined ? {} : { api_key: apiKey }),
    });

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <label htmlFor="openathens-uri" className={LABEL}>
          {t("openathens.connectionUri")}
        </label>
        <input
          id="openathens-uri"
          type="url"
          autoComplete="off"
          value={uri}
          onChange={(event) => setUri(event.target.value)}
          className={INPUT}
        />
        <p className={HINT}>{t("openathens.connectionUriHint")}</p>
      </div>
      <div className="space-y-1.5">
        <label htmlFor="openathens-connection-id" className={LABEL}>
          {t("openathens.connectionId")}
        </label>
        <input
          id="openathens-connection-id"
          autoComplete="off"
          value={connectionId}
          onChange={(event) => setConnectionId(event.target.value)}
          className={INPUT}
        />
      </div>
      <SecretField
        id="openathens-api-key"
        label={t("openathens.apiKey")}
        placeholder={t("openathens.apiKeyPlaceholder")}
        showLabel={t("openathens.apiKeyShow")}
        hideLabel={t("openathens.apiKeyHide")}
        status={t(
          stored.has_api_key
            ? "openathens.apiKeyStored"
            : "openathens.apiKeyNone",
        )}
        saveLabel={t("openathens.apiKeySave")}
        clearLabel={t("openathens.apiKeyRemove")}
        hasStored={stored.has_api_key}
        unreadable={stored.api_key_unreadable}
        isSaving={openAthens.isSaving}
        onSave={save}
        onClear={() => save("")}
      />
      <Button size="sm" disabled={openAthens.isSaving} onClick={() => save()}>
        {t("openathens.save")}
      </Button>
    </div>
  );
}
