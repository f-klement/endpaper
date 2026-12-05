import { useState } from "react";

import type {
  LcpServerVersion,
  LcpSettingsIn,
  LcpSettingsOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import SecretField from "../../components/SecretField";
import type { UseLcpSettingsResult } from "../hooks";

const OUTCOME: Record<
  NonNullable<UseLcpSettingsResult["outcome"]>,
  MessageKey
> = {
  answered: "lcp.outcome.answered",
  refused: "lcp.outcome.refused",
  unreachable: "lcp.outcome.unreachable",
  unexpected: "lcp.outcome.unexpected",
};

const INPUT =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";
const LABEL = "block text-xs font-medium text-paper-600 dark:text-paper-300";
const HINT = "text-xs text-paper-600 dark:text-paper-400";

/**
 * The library's Readium LCP servers: the settings, whether they are complete,
 * and a test of them. Experimental: verified against the test profile only.
 *
 * Drawn in library mode alone, by the page. The server checks every field and
 * answers 422 with what is wrong, so this form checks nothing itself. **The
 * password is `SecretField`'s**, never read back, with its own Save and Remove;
 * each sends it beside the drafted settings, and the card's Save keeps it, so
 * an admin who only changes an address does not clear it.
 */
export default function LcpSection({ lcp }: { lcp: UseLcpSettingsResult }) {
  const { t } = useTranslation();
  const stored = lcp.settings;
  // A refused read still draws the card, so its error is seen rather than
  // the card vanishing.
  if (stored === undefined && lcp.error == null) return null;

  return (
    <SettingsSection title={t("lcp.title")} icon="lock">
      <p className={HINT}>{t("lcp.experimental")}</p>
      <p className={HINT}>{t("lcp.explain")}</p>
      {stored !== undefined && <StoredSettings lcp={lcp} stored={stored} />}
      {lcp.error != null && (
        <ErrorState
          error={lcp.error}
          fallback={t("common.somethingWentWrong")}
        />
      )}
    </SettingsSection>
  );
}

function StoredSettings({
  lcp,
  stored,
}: {
  lcp: UseLcpSettingsResult;
  stored: LcpSettingsOut;
}) {
  const { t } = useTranslation();
  return (
    <>
      {/* Keyed on what is stored, so the draft starts again from each save;
          a draft held past one would offer to save over it. */}
      <LcpDraft
        key={JSON.stringify(stored)}
        stored={stored}
        isSaving={lcp.isSaving}
        onSave={lcp.save}
      />
      <p className={HINT}>
        {t(stored.configured ? "lcp.configured" : "lcp.notConfigured")}
      </p>
      {stored.configured && (
        <Button
          size="sm"
          variant="secondary"
          disabled={lcp.isTesting}
          onClick={lcp.test}
        >
          {t("lcp.test")}
        </Button>
      )}
      {lcp.outcome !== null && (
        <p role="status" className={HINT}>
          {t(OUTCOME[lcp.outcome])}
        </p>
      )}
    </>
  );
}

interface LcpDraftProps {
  stored: LcpSettingsOut;
  isSaving: boolean;
  onSave: (data: LcpSettingsIn) => void;
}

function LcpDraft({ stored, isSaving, onSave }: LcpDraftProps) {
  const { t } = useTranslation();
  const [version, setVersion] = useState<LcpServerVersion | "">(
    stored.version ?? "",
  );
  const [license, setLicense] = useState(stored.license_server_url);
  const [statusServer, setStatusServer] = useState(stored.status_server_url);
  const [username, setUsername] = useState(stored.username);
  const [provider, setProvider] = useState(stored.provider_uri);

  // Absent keeps the stored password, and "" clears it. The password goes
  // with the drafted addresses, since the server sends a stored one only to
  // the addresses it was entered with.
  const save = (password?: string) =>
    onSave({
      version: version === "" ? null : version,
      license_server_url: license.trim(),
      // A v2 server answers status at its own address, and the server refuses one.
      status_server_url: version === "v2" ? "" : statusServer.trim(),
      username: username.trim(),
      provider_uri: provider.trim(),
      ...(password === undefined ? {} : { password }),
    });

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <label htmlFor="lcp-version" className={LABEL}>
          {t("lcp.version")}
        </label>
        <select
          id="lcp-version"
          value={version}
          onChange={(event) =>
            setVersion(event.target.value as LcpServerVersion | "")
          }
          className={INPUT}
        >
          <option value="">{t("lcp.versionChoose")}</option>
          <option value="v1">{t("lcp.versionV1")}</option>
          <option value="v2">{t("lcp.versionV2")}</option>
        </select>
      </div>
      <TextField
        id="lcp-license-server"
        label={t("lcp.licenseServer")}
        value={license}
        onChange={setLicense}
        type="url"
      />
      {version === "v2" ? (
        <p className={HINT}>{t("lcp.statusServerV2")}</p>
      ) : (
        <TextField
          id="lcp-status-server"
          label={t("lcp.statusServer")}
          value={statusServer}
          onChange={setStatusServer}
          type="url"
        />
      )}
      <p className={HINT}>{t("lcp.addressHint")}</p>
      <TextField
        id="lcp-username"
        label={t("lcp.username")}
        value={username}
        onChange={setUsername}
      />
      <SecretField
        id="lcp-password"
        label={t("lcp.password")}
        placeholder={t("lcp.passwordPlaceholder")}
        showLabel={t("lcp.passwordShow")}
        hideLabel={t("lcp.passwordHide")}
        status={t(
          stored.has_password ? "lcp.passwordStored" : "lcp.passwordNone",
        )}
        saveLabel={t("lcp.passwordSave")}
        clearLabel={t("lcp.passwordRemove")}
        hasStored={stored.has_password}
        unreadable={stored.password_unreadable}
        isSaving={isSaving}
        onSave={save}
        onClear={() => save("")}
      />
      <TextField
        id="lcp-provider"
        label={t("lcp.provider")}
        value={provider}
        onChange={setProvider}
      />
      <p className={HINT}>{t("lcp.providerHint")}</p>
      <Button size="sm" disabled={isSaving} onClick={() => save()}>
        {t("lcp.save")}
      </Button>
    </div>
  );
}

interface TextFieldProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: "url" | "text";
}

function TextField({
  id,
  label,
  value,
  onChange,
  type = "text",
}: TextFieldProps) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        type={type}
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={INPUT}
      />
    </div>
  );
}
