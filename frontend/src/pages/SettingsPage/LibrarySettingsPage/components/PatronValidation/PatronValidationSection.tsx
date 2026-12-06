import { useState, type FormEvent } from "react";

import type {
  ValidationCallerAddedOut,
  ValidationCallerOut,
} from "../../../../../api/generated/model";
import { ApiError } from "../../../../../api/mutator";
import { Button, ErrorState } from "../../../../../components";
import { useTranslation, type Translate } from "../../../../../i18n";
import type { MessageKey } from "../../../../../i18n/en";
import { numericDate } from "../../../../../lib/date";
import { SettingsSection } from "../../../../components";
import ToggleField from "../../../components/ToggleField";
import { usePatronValidation, type UsePatronValidationResult } from "./hooks";

/** `VALIDATION_CALLER_NAME_MAX` in the backend's models.py. A courtesy, not a
 * check: the server is the authority. */
const NAME_MAX = 60;

/**
 * The sentence for each `code` a refused add carries, by `CALLER_NAME_TAKEN`
 * and `TOO_MANY_CALLERS` in the backend's routers/patron_validation.py. A Map,
 * so a code naming an `Object.prototype` member finds nothing.
 */
const REFUSALS: ReadonlyMap<string, MessageKey> = new Map([
  ["caller_name_taken", "patronValidation.nameTaken"],
  ["too_many_callers", "patronValidation.tooMany"],
]);

/**
 * The patron validation door for EZproxy and SIP2: a switch each, the
 * callers that may ask either, and a new caller's secret, shown once.
 *
 * Drawn only once the server has answered with the switch and the list: the
 * page draws it only for an admin in library mode, and the routes refuse
 * anybody else.
 *
 * `webAddress` is the library's own address as stored, empty when unset: the
 * `user.txt` line is built from it, since the browser's origin may be an
 * internal or plain HTTP address EZproxy cannot reach the door at.
 */
export default function PatronValidationSection({
  webAddress,
}: {
  webAddress?: string;
}) {
  const { t } = useTranslation();
  const state = usePatronValidation();
  const { validation } = state;
  if (validation === undefined && state.error == null) return null;

  return (
    <SettingsSection title={t("patronValidation.title")} icon="library">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patronValidation.explain")}
      </p>
      {state.error != null && (
        <ErrorState
          error={state.error}
          fallback={t("patronValidation.couldNotLoad")}
        />
      )}
      {validation !== undefined && (
        <>
          <ToggleField
            label={t("patronValidation.switch")}
            hint={t("patronValidation.switchHint")}
            checked={validation.enabled}
            disabled={state.isSaving}
            onChange={state.setEnabled}
          />
          <ToggleField
            label={t("patronValidation.sip2Switch")}
            hint={t("patronValidation.sip2SwitchHint")}
            checked={validation.sip2_enabled}
            disabled={state.isSaving}
            onChange={state.setSip2Enabled}
          />
          {state.added !== undefined && (
            <SecretShownOnce
              added={state.added}
              checkUrl={doorAddress(webAddress)}
              onDismiss={state.dismiss}
            />
          )}
          <CallerList callers={validation.callers} state={state} />
          <AddCallerForm state={state} />
        </>
      )}
      {state.saveError != null && (
        <ErrorState
          error={inReadersWords(state.saveError, t)}
          fallback={t("patronValidation.couldNotSave")}
        />
      )}
    </SettingsSection>
  );
}

/** The address EZproxy posts its checks to: the library's own, else this page's. */
function doorAddress(webAddress: string | undefined): string {
  return `${webAddress || window.location.origin}/api/patron-validation/check`;
}

/** A refused add in the reader's language; any other error as it came. */
function inReadersWords(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError)) return error;
  const key = REFUSALS.get(error.code ?? "");
  return key === undefined ? error : new Error(t(key));
}

/**
 * The secret a caller was just given, and the line EZproxy's `user.txt` takes
 * with it filled in.
 *
 * **The line keeps `ip=^i`**: the door limits each patron's address apart
 * from the caller, and a proxy that sends no address has the caller's minute
 * alone, which one person typing wrong at the login page can spend.
 */
function SecretShownOnce({
  added,
  checkUrl,
  onDismiss,
}: {
  added: ValidationCallerAddedOut;
  checkUrl: string;
  onDismiss: () => void;
}) {
  const { t } = useTranslation();
  const line = `::external=${checkUrl},post=secret=${added.secret}&user=^u&pass=^p&ip=^i`;

  return (
    <div className="space-y-2 rounded-lg border border-paper-200 p-3 dark:border-paper-700">
      <p role="status" className="text-sm text-paper-800 dark:text-paper-200">
        {t("patronValidation.shownOnce", { name: added.name })}
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-paper-600 dark:text-paper-400">
          {t("patronValidation.secret")}
        </dt>
        <dd className="font-mono break-all">{added.secret}</dd>
        <dt className="text-paper-600 dark:text-paper-400">
          {t("patronValidation.userTxt")}
        </dt>
        <dd className="font-mono break-all">{line}</dd>
      </dl>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patronValidation.keepIp")}
      </p>
      <Button size="sm" variant="secondary" onClick={onDismiss}>
        {t("common.done")}
      </Button>
    </div>
  );
}

/** Every caller, by name, with when it last asked and a way to withdraw it. */
function CallerList({
  callers,
  state,
}: {
  callers: ValidationCallerOut[];
  state: UsePatronValidationResult;
}) {
  const { t } = useTranslation();
  if (callers.length === 0) {
    return (
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patronValidation.none")}
      </p>
    );
  }
  return (
    <ul className="space-y-1.5">
      {callers.map((caller) => (
        <CallerRow key={caller.id} caller={caller} state={state} />
      ))}
    </ul>
  );
}

function CallerRow({
  caller,
  state,
}: {
  caller: ValidationCallerOut;
  state: UsePatronValidationResult;
}) {
  const { t, locale } = useTranslation();
  const asked =
    caller.last_asked_at == null
      ? t("patronValidation.neverAsked")
      : t("patronValidation.lastAsked", {
          date: numericDate(caller.last_asked_at, locale),
        });

  return (
    <li className="flex items-center gap-2 text-sm">
      <span className="flex-1 text-paper-700 dark:text-paper-200">
        {caller.name}{" "}
        <span className="text-xs text-paper-600 dark:text-paper-400">
          {t("patronValidation.added", {
            date: numericDate(caller.created_at, locale),
          })}
          {", "}
          {asked}
        </span>
      </span>
      <Button
        size="sm"
        variant="danger"
        aria-label={t("patronValidation.removeLabel", { name: caller.name })}
        disabled={state.isSaving}
        onClick={() => {
          if (
            window.confirm(
              t("patronValidation.removeConfirm", { name: caller.name }),
            )
          ) {
            state.removeCaller(caller.id);
          }
        }}
      >
        {t("patronValidation.remove")}
      </Button>
    </li>
  );
}

/** A new caller's name, cleared only once the server took it. */
function AddCallerForm({ state }: { state: UsePatronValidationResult }) {
  const { t } = useTranslation();
  const [name, setName] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    state.addCaller(name.trim(), () => setName(""));
  };

  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
      <label className="min-w-40 flex-1">
        <span className="text-xs text-paper-600 dark:text-paper-400">
          {t("patronValidation.nameLabel")}
        </span>
        <input
          type="text"
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={NAME_MAX}
          placeholder="EZproxy"
          className="w-full rounded-lg border border-paper-200 px-3 py-2 text-sm dark:border-paper-700"
        />
      </label>
      <Button type="submit" size="sm" disabled={state.isSaving || !name.trim()}>
        {t("patronValidation.addButton")}
      </Button>
    </form>
  );
}
