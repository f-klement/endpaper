import { useState } from "react";

import type { LcpPassphraseOut } from "../../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import type { UseLcpPassphraseResult } from "../hooks";

/**
 * The member's Readium LCP passphrase and its hint (experimental), which every
 * licence the reader feed offers them opens with. Drawn only while LCP is
 * configured: elsewhere there is nothing for it to open.
 *
 * **Both fields start empty**: the server never sends the passphrase back, so
 * saving replaces it whole, hint included. Presentational.
 */
export default function LcpPassphrase({
  state,
}: {
  state: UseLcpPassphraseResult;
}) {
  const { t } = useTranslation();
  if (!state.isOffered) return null;

  return (
    <SettingsSection title={t("lcpPassphrase.title")} icon="user">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("lcp.experimental")}
      </p>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("lcpPassphrase.hint")}
      </p>
      {state.isLoading && <Spinner label={t("common.loading")} />}
      {state.error != null && (
        <ErrorState error={state.error} fallback={t("settings.couldNotLoad")} />
      )}
      {state.passphrase && (
        <PassphraseForm state={state} passphrase={state.passphrase} />
      )}
    </SettingsSection>
  );
}

function PassphraseForm({
  state,
  passphrase,
}: {
  state: UseLcpPassphraseResult;
  passphrase: LcpPassphraseOut;
}) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState("");
  const [hint, setHint] = useState("");
  const inputClass =
    "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";
  const labelClass =
    "block text-xs font-medium text-paper-600 dark:text-paper-300";

  return (
    <div className="space-y-3">
      <p role="status" className="text-sm text-paper-800 dark:text-paper-200">
        {passphrase.has_passphrase
          ? t("lcpPassphrase.set", { hint: passphrase.hint ?? "" })
          : t("lcpPassphrase.notSet")}
      </p>
      <label htmlFor="lcp-passphrase" className={labelClass}>
        {t("lcpPassphrase.passphrase")}
      </label>
      <input
        id="lcp-passphrase"
        type="password"
        autoComplete="new-password"
        spellCheck={false}
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
        className={inputClass}
      />
      <label htmlFor="lcp-passphrase-hint" className={labelClass}>
        {t("lcpPassphrase.hintField")}
      </label>
      <input
        id="lcp-passphrase-hint"
        type="text"
        autoComplete="off"
        value={hint}
        onChange={(event) => setHint(event.target.value)}
        aria-describedby="lcp-passphrase-hint-help"
        className={inputClass}
      />
      <p
        id="lcp-passphrase-hint-help"
        className="text-xs text-paper-600 dark:text-paper-400"
      >
        {t("lcpPassphrase.hintFieldHelp")}
      </p>
      {passphrase.has_passphrase && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("lcpPassphrase.replaceNote")}
        </p>
      )}
      <Button
        size="sm"
        onClick={() =>
          state.save(typed, hint.trim(), () => {
            setTyped("");
            setHint("");
          })
        }
        isLoading={state.isSaving}
        disabled={state.isSaving || typed === "" || hint.trim() === ""}
      >
        {passphrase.has_passphrase
          ? t("lcpPassphrase.replace")
          : t("lcpPassphrase.save")}
      </Button>
      {state.saveError != null && (
        <ErrorState
          error={state.saveError}
          fallback={t("lcpPassphrase.couldNotSave")}
        />
      )}
    </div>
  );
}
