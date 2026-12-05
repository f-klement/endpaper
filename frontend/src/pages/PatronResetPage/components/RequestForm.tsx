import { useState, type FormEvent } from "react";

import { ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { useResetRequest, type RequestRefusal } from "../hooks";
import Field from "./Field";

const REFUSAL_TEXT: Record<Exclude<RequestRefusal, "other">, MessageKey> = {
  tooMany: "patronReset.tooMany",
  notOffered: "patronReset.notOffered",
};

/**
 * Ask for a reset code by username or email address.
 *
 * **One answer whatever the name**, because the server gives one: an
 * existing name, an unknown one and an account without an address draw the
 * same sentence, the same button and the same nothing else. Nothing here may
 * branch on what was typed, or the page tells what the server will not.
 */
export default function RequestForm({
  onHaveCode,
}: {
  onHaveCode: () => void;
}) {
  const { t } = useTranslation();
  const request = useResetRequest();
  const [name, setName] = useState("");
  const ready = name.trim() !== "";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready) request.ask(name.trim());
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patronReset.requestExplain")}
      </p>
      <Field
        id="patron-reset-name"
        label={t("patronReset.name")}
        value={name}
        onChange={setName}
        autoComplete="username"
      />
      {request.answered && (
        <p role="status" className="text-sm text-paper-800 dark:text-paper-200">
          {t("patronReset.answer")}
        </p>
      )}
      <Refusal refusal={request.refusal} error={request.error} />
      <button
        type="submit"
        disabled={!ready || request.isAsking}
        className="w-full py-2.5 bg-accent-fill hover:bg-accent-fill-hover disabled:bg-accent-300 text-on-accent font-semibold rounded-lg transition-colors text-sm"
      >
        {request.isAsking ? t("patronReset.asking") : t("patronReset.ask")}
      </button>
      <button
        type="button"
        onClick={onHaveCode}
        className="w-full text-sm text-paper-600 hover:underline dark:text-paper-400"
      >
        {t("patronReset.haveCode")}
      </button>
    </form>
  );
}

function Refusal({
  refusal,
  error,
}: {
  refusal: RequestRefusal | null;
  error: unknown;
}) {
  const { t } = useTranslation();
  if (refusal === null) return null;
  if (refusal === "other") {
    return <ErrorState error={error} fallback={t("patronReset.couldNotAsk")} />;
  }
  return (
    <p role="alert" className="text-sm text-danger-600 dark:text-danger-300">
      {t(REFUSAL_TEXT[refusal])}
    </p>
  );
}
