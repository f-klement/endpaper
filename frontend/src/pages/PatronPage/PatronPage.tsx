import { Icon } from "../../components";
import { useTranslation } from "../../i18n";
import { LegalFooter } from "../components";
import PatronCard from "./components/PatronCard";
import SignInForm from "./components/SignInForm";
import { usePatron } from "./hooks";

/**
 * A patron's own page at home, `/patron` (ticket 826, phase 2): a sign in
 * form, then their first name, when their password was last set, their own
 * loans (phase 4) and Sign out. Drawn before the member session is asked
 * about (`App.tsx`), so a patron never meets the member login form, and a
 * member signed in on this browser lends the patron nothing.
 * Under the card, the library's address and legal pages (ticket 872).
 */
export default function PatronPage() {
  const { t } = useTranslation();
  const patron = usePatron();

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0">
      <div className="w-full max-w-sm">
        <div className="text-center mb-6">
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
            {t("patron.title")}
          </h1>
        </div>
        <div className="bg-paper-0 rounded-2xl border border-paper-200 p-5 dark:bg-paper-900 dark:border-paper-700">
          {patron.signedIn ? (
            <PatronCard patron={patron} />
          ) : (
            <SignInForm patron={patron} />
          )}
        </div>
        <LegalFooter className="mt-6" />
      </div>
    </div>
  );
}
