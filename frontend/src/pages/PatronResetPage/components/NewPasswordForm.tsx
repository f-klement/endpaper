import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { MIN_PASSWORD_LENGTH } from "../../../lib/patronPassword";
import { useNewPassword, type ResetRefusal } from "../hooks";
import Field from "./Field";

const REFUSAL_TEXT: Record<Exclude<ResetRefusal, "other">, MessageKey> = {
  badCode: "patronReset.badCode",
  tooMany: "patronReset.tooMany",
  notOffered: "patronReset.notOffered",
  tooCommon: "patronJoin.tooCommon",
  isUsername: "patronJoin.isUsername",
  isCardNumber: "patronJoin.isCardNumber",
};

/**
 * Spend a reset code on a new password, typed twice. The same rules as the
 * join's, judged by the server; the page holds back a short one and a
 * mismatch only.
 *
 * **Both password fields are emptied on any refusal**, and success signs
 * nobody in: the patron is pointed at the sign in form.
 */
export default function NewPasswordForm({
  initialCode,
  onAskForCode,
}: {
  initialCode: string;
  onAskForCode: () => void;
}) {
  const { t } = useTranslation();
  const reset = useNewPassword();
  const [code, setCode] = useState(initialCode);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");

  if (reset.done) {
    return (
      <div className="space-y-3">
        <p role="status" className="text-sm text-paper-800 dark:text-paper-200">
          {t("patronReset.done")}
        </p>
        <Link
          to="/patron"
          className="block text-center text-sm font-semibold text-accent-700 hover:underline dark:text-accent-300"
        >
          {t("patronReset.toSignIn")}
        </Link>
      </div>
    );
  }

  const ready =
    code.trim() !== "" &&
    password.length >= MIN_PASSWORD_LENGTH &&
    password === again;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!ready) return;
    reset.setPassword(
      { code: code.trim(), password, password_again: again },
      () => {
        setPassword("");
        setAgain("");
      },
    );
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patronReset.resetExplain")}
      </p>
      <Field
        id="patron-reset-code"
        label={t("patronReset.code")}
        value={code}
        onChange={setCode}
        autoComplete="one-time-code"
      />
      <Field
        id="patron-reset-password"
        label={t("patronReset.password")}
        hint={t("patronJoin.passwordHint", { count: MIN_PASSWORD_LENGTH })}
        value={password}
        onChange={setPassword}
        type="password"
        autoComplete="new-password"
      />
      <Field
        id="patron-reset-again"
        label={t("patronJoin.passwordAgain")}
        value={again}
        onChange={setAgain}
        type="password"
        autoComplete="new-password"
      />
      {again !== "" && again !== password && (
        <p className="text-xs text-danger-600 dark:text-danger-300">
          {t("patronJoin.mismatch")}
        </p>
      )}
      <Refusal refusal={reset.refusal} error={reset.error} />
      <button
        type="submit"
        disabled={!ready || reset.isSetting}
        className="w-full py-2.5 bg-accent-fill hover:bg-accent-fill-hover disabled:bg-accent-300 text-on-accent font-semibold rounded-lg transition-colors text-sm"
      >
        {reset.isSetting ? t("patronReset.setting") : t("patronReset.set")}
      </button>
      <button
        type="button"
        onClick={onAskForCode}
        className="w-full text-sm text-paper-600 hover:underline dark:text-paper-400"
      >
        {t("patronReset.askForCode")}
      </button>
    </form>
  );
}

function Refusal({
  refusal,
  error,
}: {
  refusal: ResetRefusal | null;
  error: unknown;
}) {
  const { t } = useTranslation();
  if (refusal === null) return null;
  if (refusal === "other") {
    return <ErrorState error={error} fallback={t("patronReset.couldNotSet")} />;
  }
  return (
    <p role="alert" className="text-sm text-danger-600 dark:text-danger-300">
      {t(REFUSAL_TEXT[refusal])}
    </p>
  );
}
