import { useEffect, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { ErrorState, Icon } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { codeInFragment } from "../../lib/codeFragment";
import { MIN_PASSWORD_LENGTH } from "../../lib/patronPassword";
import { LegalFooter } from "../components";
import {
  usePatronJoin,
  type JoinRefusal,
  type UsePatronJoinResult,
} from "./hooks";

/** The page's own sentence for each refusal it can word; `other` shows the server's. */
const REFUSAL_TEXT: Record<Exclude<JoinRefusal, "other">, MessageKey> = {
  badCode: "patronJoin.badCode",
  notOffered: "patronJoin.notOffered",
  taken: "patronJoin.taken",
  tooCommon: "patronJoin.tooCommon",
  isUsername: "patronJoin.isUsername",
  isCardNumber: "patronJoin.isCardNumber",
};

/**
 * Where a patron opens the account the desk invited them to: the code, a
 * username, and a password twice (ticket 826, phase 1).
 *
 * **Reachable signed out**, which is who arrives here, and it **signs nobody
 * in**: the account opens and the page says so. Signing in is phase 2.
 *
 * **The code is read from the link's fragment and then taken off the
 * address**, so it stays out of the address bar and the history once the form
 * holds it. It is never written to storage; it lives in this form's state and
 * in the one request that spends it.
 */
export default function PatronJoinPage() {
  const { t } = useTranslation();
  const join = usePatronJoin();

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0">
      <div className="w-full max-w-sm">
        <div className="text-center mb-6">
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
            {t("patronJoin.title")}
          </h1>
        </div>
        <div className="bg-paper-0 rounded-2xl border border-paper-200 p-5 dark:bg-paper-900 dark:border-paper-700">
          {join.joined === null ? (
            <JoinForm join={join} />
          ) : (
            <p
              role="status"
              className="text-sm text-paper-800 dark:text-paper-200"
            >
              {t("patronJoin.done", { username: join.joined })}
            </p>
          )}
        </div>
        <LegalFooter className="mt-6" />
      </div>
    </div>
  );
}

function JoinForm({ join }: { join: UsePatronJoinResult }) {
  const { t } = useTranslation();
  const { hash, pathname } = useLocation();
  const navigate = useNavigate();
  const [code, setCode] = useState(() => codeInFragment(hash));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");

  // Off the address once read, replacing the entry so Back does not bring it
  // back either.
  useEffect(() => {
    if (hash !== "") void navigate(pathname, { replace: true });
  }, [hash, pathname, navigate]);

  const ready = readyToJoin(code, username, password, again);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!ready) return;
    join.join({
      code: code.trim(),
      username: username.trim(),
      password,
      password_again: again,
    });
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patronJoin.explain")}
      </p>
      <Field
        id="patron-join-code"
        label={t("patronJoin.code")}
        value={code}
        onChange={setCode}
        autoComplete="one-time-code"
      />
      <Field
        id="patron-join-username"
        label={t("patronJoin.username")}
        hint={t("patronJoin.usernameHint")}
        value={username}
        onChange={setUsername}
        autoComplete="username"
      />
      <Field
        id="patron-join-password"
        label={t("patronJoin.password")}
        hint={t("patronJoin.passwordHint", { count: MIN_PASSWORD_LENGTH })}
        value={password}
        onChange={setPassword}
        type="password"
        autoComplete="new-password"
      />
      <Field
        id="patron-join-again"
        label={t("patronJoin.passwordAgain")}
        value={again}
        onChange={setAgain}
        type="password"
        autoComplete="new-password"
      />
      <Mismatch password={password} again={again} />
      <Refusal join={join} />
      <button
        type="submit"
        disabled={!ready || join.isJoining}
        className="w-full py-2.5 bg-accent-fill hover:bg-accent-fill-hover disabled:bg-accent-300 text-on-accent font-semibold rounded-lg transition-colors text-sm"
      >
        {join.isJoining ? t("patronJoin.submitting") : t("patronJoin.submit")}
      </button>
    </form>
  );
}

/** Whether the form holds everything the server would take. */
function readyToJoin(
  code: string,
  username: string,
  password: string,
  again: string,
): boolean {
  return (
    code.trim() !== "" &&
    username.trim() !== "" &&
    password.length >= MIN_PASSWORD_LENGTH &&
    password === again
  );
}

/** Said once the second password is typed and differs from the first. */
function Mismatch({ password, again }: { password: string; again: string }) {
  const { t } = useTranslation();
  if (again === "" || again === password) return null;
  return (
    <p className="text-xs text-danger-600 dark:text-danger-300">
      {t("patronJoin.mismatch")}
    </p>
  );
}

function Field({
  id,
  label,
  hint,
  value,
  onChange,
  type = "text",
  autoComplete,
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "password";
  autoComplete: string;
}) {
  return (
    <div className="space-y-1">
      <label
        htmlFor={id}
        className="block text-xs font-medium text-paper-600 dark:text-paper-300"
      >
        {label}
      </label>
      <input
        id={id}
        type={type}
        autoComplete={autoComplete}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full px-3 py-2.5 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
      />
      {hint && (
        <p className="text-xs text-paper-600 dark:text-paper-400">{hint}</p>
      )}
    </div>
  );
}

/** The refusal in the page's words, or the server's for one it has none for. */
function Refusal({ join }: { join: UsePatronJoinResult }) {
  const { t } = useTranslation();
  if (join.refusal === null) return null;
  if (join.refusal === "other") {
    return (
      <ErrorState error={join.error} fallback={t("patronJoin.couldNotJoin")} />
    );
  }
  return (
    <p role="alert" className="text-sm text-danger-600 dark:text-danger-300">
      {t(REFUSAL_TEXT[join.refusal])}
    </p>
  );
}
