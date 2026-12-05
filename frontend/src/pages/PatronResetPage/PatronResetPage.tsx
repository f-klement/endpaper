import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { Icon } from "../../components";
import { useTranslation } from "../../i18n";
import { codeInFragment } from "../../lib/codeFragment";
import { LegalFooter } from "../components";
import NewPasswordForm from "./components/NewPasswordForm";
import RequestForm from "./components/RequestForm";

/**
 * Where a patron who forgot their password gets a new one (ticket 826,
 * phase 3): ask for a code by username or email address, then spend the code,
 * mailed or from the desk's slip, on a new password.
 *
 * **Reachable signed out**, which is who arrives here, and it **signs nobody
 * in**. A mailed link lands on the second form with the code filled from the
 * fragment, which is then taken off the address as the join page does; the
 * code is never written to storage.
 */
export default function PatronResetPage() {
  const { t } = useTranslation();
  const { hash, pathname } = useLocation();
  const navigate = useNavigate();
  const [code] = useState(() => codeInFragment(hash));
  const [haveCode, setHaveCode] = useState(code !== "");

  // Off the address once read, replacing the entry so Back does not bring it
  // back either.
  useEffect(() => {
    if (hash !== "") void navigate(pathname, { replace: true });
  }, [hash, pathname, navigate]);

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0">
      <div className="w-full max-w-sm">
        <div className="text-center mb-6">
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
            {t("patronReset.title")}
          </h1>
        </div>
        <div className="bg-paper-0 rounded-2xl border border-paper-200 p-5 dark:bg-paper-900 dark:border-paper-700">
          {haveCode ? (
            <NewPasswordForm
              initialCode={code}
              onAskForCode={() => setHaveCode(false)}
            />
          ) : (
            <RequestForm onHaveCode={() => setHaveCode(true)} />
          )}
        </div>
        <Link
          to="/patron"
          className="block mt-4 text-center text-sm text-paper-600 hover:underline dark:text-paper-400"
        >
          {t("patronReset.backToSignIn")}
        </Link>
        <LegalFooter className="mt-6" />
      </div>
    </div>
  );
}
