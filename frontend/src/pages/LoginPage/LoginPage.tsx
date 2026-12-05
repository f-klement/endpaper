import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import type { UserOut } from "../../api/generated/model";
import { usePublishedCatalogue } from "../../app/hooks";
import { useTranslation } from "../../i18n";
import { LegalFooter } from "../components";
import { readStoredUser } from "../hooks";
import BackgroundUploader from "./components/BackgroundUploader";
import ConfirmPanel from "./components/ConfirmPanel";
import LoginForm from "./components/LoginForm";
import RecoveryPanel from "./components/RecoveryPanel";
import {
  useAddressConfirmation,
  useLoginBackground,
  useLoginForm,
  useRecovery,
  type UseLoginFormResult,
} from "./hooks";
import { Icon } from "../../components";

interface LoginPageProps {
  onSignIn: (user: UserOut, token: string) => void;
  /**
   * Drawn under the card, for a caller that offers other ways in. A library's
   * device landing passes its way back to the doors; a household passes
   * nothing, and the page is the one it always was.
   */
  below?: ReactNode;
}

export default function LoginPage({ onSignIn, below }: LoginPageProps) {
  const { t } = useTranslation();
  const form = useLoginForm(onSignIn);
  const background = useLoginBackground();

  // Read from the cached account rather than /auth/me: this page also renders
  // when nobody is signed in, and the upload control is admin-only.
  const isAdmin = readStoredUser()?.is_admin === true;

  // The one way in to the published catalogue from inside the app. Without it
  // `/catalogue` is reachable only by typing it, which is fine for a library
  // that links to it from its own site and useless for everybody else. Drawn
  // only when something is actually published: `public_catalogue_published` is
  // the server's conjunction of both switches, not either row.
  const hasPublicCatalogue = usePublishedCatalogue();

  return (
    <div
      className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0"
      style={
        background.url
          ? {
              backgroundImage: `url(${background.url})`,
              backgroundSize: "cover",
              backgroundPosition: "center",
            }
          : {}
      }
    >
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          {/* A mark rather than a 60px emoji. This is the first screen anyone
              sees, so it is the one that decides whether the app looks made or
              assembled. */}
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent shadow-[var(--shadow-lift)]">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-2xl font-semibold text-paper-900 dark:text-paper-100">
            {t("login.appName")}
          </h1>
          <p className="text-paper-600 text-sm mt-1 dark:text-paper-400">
            {t("login.tagline")}
          </p>
        </div>

        <ActiveCard form={form} />

        {below}

        {form.isDirectoryLogin && (
          <p className="text-center text-xs text-paper-600 mt-4 dark:text-paper-400">
            {t("login.directoryHint")}
          </p>
        )}

        {hasPublicCatalogue && (
          <p className="text-center text-sm mt-6">
            <Link
              to="/catalogue"
              className="font-medium text-accent-700 dark:text-accent-300"
            >
              {t("login.browseCatalogue")}
            </Link>
          </p>
        )}

        <LegalFooter className="mt-6" />

        {isAdmin && (
          <BackgroundUploader
            hasBackground={Boolean(background.url)}
            isUploading={background.isUploading}
            onUpload={background.upload}
          />
        )}
      </div>
    </div>
  );
}

/**
 * Whichever of the three cards the page is showing.
 *
 * **A local state rather than a route**, because none of the three is a place:
 * they are three things to do with one set of credentials, nothing links to
 * them from outside, and a route would put "I forgot my password" in somebody's
 * browser history. A fragment, so the card sits directly in the page's column.
 */
function ActiveCard({ form }: { form: UseLoginFormResult }) {
  const recovery = useRecovery();
  const confirmation = useAddressConfirmation();
  const [panel, setPanel] = useState<"credentials" | "recovery" | "confirm">(
    "credentials",
  );

  return (
    <>
      {panel === "recovery" && (
        <RecoveryPanel
          state={recovery}
          onBack={() => setPanel("credentials")}
        />
      )}
      {panel === "confirm" && (
        <ConfirmPanel
          state={confirmation}
          onBack={() => setPanel("credentials")}
        />
      )}

      {panel === "credentials" && (
        <CredentialsPanel
          form={form}
          onRecover={() => setPanel("recovery")}
          onConfirm={() => setPanel("confirm")}
        />
      )}
    </>
  );
}

interface CredentialsPanelProps {
  form: UseLoginFormResult;
  onRecover: () => void;
  onConfirm: () => void;
}

/**
 * The card for signing in or registering, and what is said beneath it.
 *
 * A fragment, so it adds no element of its own between the page's
 * children.
 */
function CredentialsPanel({
  form,
  onRecover,
  onConfirm,
}: CredentialsPanelProps) {
  const { t } = useTranslation();

  return (
    <>
      <LoginForm
        mode={form.mode}
        registrationEnabled={form.registrationEnabled}
        addressRequired={form.verificationRequired}
        isSubmitting={form.isSubmitting}
        error={form.error}
        onModeChange={form.setMode}
        onSubmit={form.submit}
      />

      {/* Said where the account is being made rather than found out
          afterwards: a code has been sent and nothing else will happen
          until it comes back. */}
      {form.awaitingConfirmation && (
        <p
          role="status"
          className="text-center text-sm text-paper-700 mt-4 dark:text-paper-300"
        >
          {t("login.registered")}
        </p>
      )}

      <div className="mt-4 space-y-1 text-center text-sm">
        {form.passwordResetEnabled && (
          <p>
            <button
              type="button"
              onClick={onRecover}
              className="font-medium text-accent-700 dark:text-accent-300"
            >
              {t("login.forgotPassword")}
            </button>
          </p>
        )}
        {form.verificationRequired && (
          <p>
            <button
              type="button"
              onClick={onConfirm}
              className="font-medium text-accent-700 dark:text-accent-300"
            >
              {t("login.haveCode")}
            </button>
          </p>
        )}
      </div>

      {form.mode === "register" && (
        <>
          <p className="text-center text-xs text-paper-600 mt-4 dark:text-paper-400">
            {t("login.firstAccountAdmin")}
          </p>
          {/* The moment to say it, which is the cheapest place to prevent
              the situation rather than recover from it: a reset is approved
              by another admin, so the first account has nobody to approve
              its own. `docs/configuration.md` carries the command line way back. */}
          <p className="text-center text-xs text-paper-600 mt-2 dark:text-paper-400">
            {t("login.soleAdminWarning")}
          </p>
        </>
      )}
    </>
  );
}
