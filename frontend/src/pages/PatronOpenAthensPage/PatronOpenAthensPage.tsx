import { useLocation } from "react-router-dom";

import { Icon } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { LegalFooter } from "../components";
import { SignInForm, usePatronSession } from "../PatronPage";
import { useOpenAthensHandoff, type HandoffRefusal } from "./hooks";

const REFUSAL_TEXT: Record<HandoffRefusal, MessageKey> = {
  expired: "openathensSignIn.expired",
  notOffered: "openathensSignIn.notOffered",
  notSent: "openathensSignIn.notSent",
};

const HINT = "text-sm text-paper-600 dark:text-paper-300";

/**
 * Where OpenAthens sends a patron with no session of its own,
 * `/patron/openathens?returnData=...` (ticket 916). Experimental: verified
 * against OpenAthens' documentation only.
 *
 * A signed out patron signs in with the home page's form; then the page asks
 * for a session and replaces its location with OpenAthens'. Drawn before the
 * member session is asked about, as `/patron` is (`App.tsx`). **It says what
 * goes to OpenAthens** before the patron signs in, since signing in here is
 * what sends it.
 */
export default function PatronOpenAthensPage() {
  const { t } = useTranslation();
  const returnData = new URLSearchParams(useLocation().search).get(
    "returnData",
  );
  const patron = usePatronSession();
  const handoff = useOpenAthensHandoff(returnData, patron.signedIn);

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0">
      <div className="w-full max-w-sm">
        <div className="text-center mb-6">
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
            {t("openathensSignIn.title")}
          </h1>
        </div>
        <div className="bg-paper-0 rounded-2xl border border-paper-200 p-5 space-y-4 dark:bg-paper-900 dark:border-paper-700">
          {returnData === null ? (
            <p className={HINT}>{t("openathensSignIn.nothing")}</p>
          ) : handoff.refusal !== null ? (
            <p role="alert" className={HINT}>
              {t(REFUSAL_TEXT[handoff.refusal])}
            </p>
          ) : patron.signedIn ? (
            <p role="status" className={HINT}>
              {t("openathensSignIn.sending")}
            </p>
          ) : (
            <>
              <p className={HINT}>{t("openathensSignIn.explain")}</p>
              <p className={HINT}>{t("openathensSignIn.privacy")}</p>
              <SignInForm patron={patron} />
            </>
          )}
        </div>
        <LegalFooter className="mt-6" />
      </div>
    </div>
  );
}
