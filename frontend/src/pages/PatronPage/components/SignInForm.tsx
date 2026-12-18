import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import type { SignInRefusal, UsePatronResult } from "../hooks";

/** The page's sentence for each refusal it words; `other` falls back to the server's. */
const REFUSAL_TEXT: Record<Exclude<SignInRefusal, "other">, MessageKey> = {
  notRecognised: "patron.notRecognised",
  tooMany: "patron.tooMany",
  notOffered: "patron.notOffered",
  locked: "patron.locked",
};

/**
 * A patron's username and password. **The password field is emptied on any
 * refusal**, and the form offers to remember nothing beyond what the browser's
 * own password manager does with `autoComplete`.
 *
 * **At a Lectern (`atLectern`) it offers to remember nothing at all**, since
 * the next reader at a public screen would be offered the name, and it links
 * nowhere off the Lectern's screen: a forgotten password is the desk's there.
 */
export default function SignInForm({
  patron,
  atLectern = false,
}: {
  patron: UsePatronResult;
  atLectern?: boolean;
}) {
  const { t } = useTranslation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const ready = username.trim() !== "" && password !== "";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!ready) return;
    patron.signIn({ username: username.trim(), password }, () =>
      setPassword(""),
    );
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patron.explain")}
      </p>
      <Field
        id="patron-username"
        label={t("patron.username")}
        value={username}
        onChange={setUsername}
        autoComplete={atLectern ? "off" : "username"}
      />
      <Field
        id="patron-password"
        label={t("patron.password")}
        value={password}
        onChange={setPassword}
        type="password"
        autoComplete={atLectern ? "off" : "current-password"}
      />
      <Refusal patron={patron} />
      <button
        type="submit"
        disabled={!ready || patron.isSigningIn}
        className="w-full py-2.5 bg-accent-fill hover:bg-accent-fill-hover disabled:bg-accent-300 text-on-accent font-semibold rounded-lg transition-colors text-sm"
      >
        {patron.isSigningIn ? t("patron.signingIn") : t("patron.signIn")}
      </button>
      <Forgot atLectern={atLectern} />
    </form>
  );
}

/** Where a forgotten password is mended: the reset page at home, the desk at a Lectern. */
function Forgot({ atLectern }: { atLectern: boolean }) {
  const { t } = useTranslation();
  if (atLectern) {
    return (
      <p className="text-center text-sm text-paper-600 dark:text-paper-400">
        {t("lectern.patronForgot")}
      </p>
    );
  }
  return (
    <Link
      to="/patron/reset"
      className="block text-center text-sm text-accent-700 hover:underline dark:text-accent-300"
    >
      {t("patron.forgot")}
    </Link>
  );
}

function Field({
  id,
  label,
  value,
  onChange,
  type = "text",
  autoComplete,
}: {
  id: string;
  label: string;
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
    </div>
  );
}

/**
 * The refusal in the page's words. **One sentence for every 401**, so the page
 * says no more than the server does about which part was wrong.
 */
function Refusal({ patron }: { patron: UsePatronResult }) {
  const { t } = useTranslation();
  if (patron.refusal === null) return null;
  if (patron.refusal === "other") {
    return (
      <ErrorState error={patron.error} fallback={t("patron.couldNotSignIn")} />
    );
  }
  return (
    <p role="alert" className="text-sm text-danger-600 dark:text-danger-300">
      {t(REFUSAL_TEXT[patron.refusal])}
    </p>
  );
}
