import { createContext, useContext, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";

import {
  useLibraryMode,
  usePublicNewArrivalsShown,
  usePublicNumbersShown,
} from "../../../app/hooks";
import { Icon } from "../../../components";
import { useTranslation } from "../../../i18n";
import { DEVICE_PATH, signInFrom } from "../../../lib/signInDoor";
import { LegalFooter } from "../../components";

/**
 * Whether the pages beneath are drawn for a browser with no session. Set by the
 * shell's signed out routes alone: the same pages are mounted for a member, who
 * has no device to set up and no `/device` route to reach.
 */
const SignedOutReader = createContext(false);

/** Marks the public pages beneath it as read by a browser with no session. */
export function SignedOutCatalogue({ children }: { children: ReactNode }) {
  return <SignedOutReader value>{children}</SignedOutReader>;
}

interface PublicShellProps {
  children: ReactNode;
}

/**
 * The frame the published catalogue sits in, for a reader with no account.
 *
 * **A signed out reader has no `NavBar`**, which is what makes this necessary:
 * without it the public pages would render as bare content with no landmark, no
 * way back to the top of the catalogue and no way in for somebody who does have
 * an account.
 *
 * Three things and no more. A `<header>` carrying the catalogue's name as a
 * link home, a `<main>` for the content, and a way to sign in, which carries
 * the page the reader was on so a sign in returns to it. Anything else would be
 * a second application drawn beside the first. The exception is a footer
 * drawn only for a browser with no session on a library: the library's
 * address and legal pages (ticket 872), and an offer to set this device up,
 * since `/device` opens the doors.
 *
 * The skip link is the one piece of chrome a public catalogue needs more than
 * the signed in app does: a reader arriving from a search result lands on a
 * page whose first interactive element is a search box they may not want, and
 * a public terminal is the most likely place in this application for somebody
 * to be navigating by keyboard alone.
 */
export default function PublicShell({ children }: PublicShellProps) {
  const { t } = useTranslation();
  const { pathname, search } = useLocation();
  const signedOut = useContext(SignedOutReader);

  return (
    <>
      {/* Off screen until focused, which is the whole point: it is for the
          reader who tabs, and invisible to everyone else. */}
      <a
        href="#public-catalogue-main"
        // No ring of its own. `index.css` draws one ring for the whole app on
        // `:focus-visible`, and a control that brings its own is the control
        // that gets missed the next time that one moves; twenty-one of them
        // were. What is here is only what makes an `sr-only` link visible once
        // it has focus.
        className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-3 focus:px-3 focus:py-2 focus:rounded-lg focus:bg-paper-0 focus:text-paper-900 dark:focus:bg-paper-900 dark:focus:text-paper-100"
      >
        {t("public.skipToContent")}
      </a>
      <header className="border-b border-paper-200 dark:border-paper-800">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-3 flex items-center gap-3">
          <Link
            to="/catalogue"
            className="flex items-center gap-2 font-semibold text-paper-900 dark:text-paper-100"
          >
            <Icon name="library" className="w-5 h-5" />
            {t("public.title")}
          </Link>
          <Link
            to="/login"
            state={signInFrom(pathname + search)}
            className="ml-auto text-sm font-medium text-accent-700 dark:text-accent-300"
          >
            {t("public.signIn")}
          </Link>
        </div>
      </header>
      {/* `tabIndex={-1}` so the skip link can move focus here. Without it the
          browser scrolls to the anchor and leaves focus in the header, so the
          next Tab goes back to the link that was just used. */}
      <main id="public-catalogue-main" tabIndex={-1}>
        {children}
      </main>
      {signedOut && <SignedOutFooter />}
    </>
  );
}

/**
 * The library's address and legal pages, "new on the shelf" and "the library
 * in numbers" while each is published, and "Set up this device". A household
 * has neither: it publishes no legal pages and has no doors to open.
 */
function SignedOutFooter() {
  const { t } = useTranslation();
  const newArrivals = usePublicNewArrivalsShown();
  const numbers = usePublicNumbersShown();
  if (!useLibraryMode()) return null;
  return (
    <footer className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-3 text-sm">
      <LegalFooter />
      {newArrivals && (
        <Link
          to="/catalogue/new"
          className="block font-medium text-accent-700 dark:text-accent-300"
        >
          {t("public.newArrivals.link")}
        </Link>
      )}
      {numbers && (
        <Link
          to="/catalogue/numbers"
          className="block font-medium text-accent-700 dark:text-accent-300"
        >
          {t("public.numbers.link")}
        </Link>
      )}
      <Link
        to={DEVICE_PATH}
        className="block font-medium text-accent-700 dark:text-accent-300"
      >
        {t("public.setUpDevice")}
      </Link>
    </footer>
  );
}
