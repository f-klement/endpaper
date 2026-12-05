import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";

import {
  AuthMode,
  ExportFormat,
  type UserOut,
} from "../../api/generated/model";
import { ErrorState, Icon } from "../../components";
import type { IconName } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import {
  useExportLibrary,
  useLibraryMode,
  useWaitingAtTheDesk,
} from "../hooks";

/**
 * The three destinations that stay on the bar as icons.
 *
 * Three because a phone's top bar has room for three and a wordmark, and these
 * are the three: the shelf, adding to it, and who has what. Everything else is
 * reached often enough to be in a menu and rarely enough not to be on the bar.
 *
 * Scan uses the magnifying glass, not a camera. That screen is a lookup, and it
 * is a lookup by search box as often as by barcode; the camera is the odd one
 * out beside the two glyphs beside it.
 */
const PRIMARY: {
  to: string;
  label: MessageKey;
  icon: IconName;
  end: boolean;
}[] = [
  { to: "/", label: "nav.library", icon: "library", end: true },
  { to: "/scan", label: "nav.scan", icon: "search", end: false },
  { to: "/loans", label: "nav.loans", icon: "handshake", end: false },
];

/**
 * Everything else. Navigation only: the actions below are written out.
 *
 * `staffOnly` is offered to an admin, and to a member only in library mode,
 * matching a route `routes.tsx` mounts the same way: a link a household member
 * could see would lead to a 404. `libraryOnly` is offered in library mode
 * alone, an admin included, since outside it the route is the 404 page.
 */
const SECONDARY: {
  to: string;
  label: MessageKey;
  staffOnly?: boolean;
  libraryOnly?: boolean;
}[] = [
  { to: "/series", label: "series.title" },
  { to: "/authors", label: "authors.title" },
  { to: "/collections", label: "collections.title" },
  { to: "/quotes", label: "quotes.title" },
  { to: "/stats", label: "nav.stats" },
  { to: "/statistics", label: "nav.libraryStats", libraryOnly: true },
  { to: "/settings", label: "nav.settings" },
  { to: "/?status=want_to_read&ownership=not_owned", label: "nav.wishlist" },
  { to: "/duplicates", label: "duplicates.title" },
  { to: "/desk", label: "nav.desk" },
  { to: "/patrons", label: "nav.patrons", staffOnly: true },
  { to: "/trash", label: "nav.trash" },
];

/** Whether this reader sees this menu link; an admin sees every one the mode has. */
function offered(
  link: { staffOnly?: boolean; libraryOnly?: boolean },
  isAdmin: boolean,
  libraryMode: boolean,
): boolean {
  if (link.libraryOnly) return libraryMode;
  return isAdmin || !link.staffOnly || libraryMode;
}

/**
 * The bar's height, the top padding the content needs to clear it, and where a
 * sticky heading has to stop.
 *
 * The bar is fixed, so these have to be the same number: too little and
 * the first thing on every page sits behind it, too much and there is a gap.
 * `App.tsx` imports `BAR_OFFSET` rather than restating it.
 *
 * Three literals for one number, and they must stay literals. Tailwind scans
 * the source for whole class names, so a composed `h-${n}` generates no CSS at
 * all and the bar silently loses its height in a production build. Keeping them
 * adjacent is as close to one fact as that scanner allows; the test asserts
 * they agree.
 */
export const BAR_HEIGHT = "h-14";
export const BAR_OFFSET = "pt-14";
/** Where a sticky heading has to stop, so it does not slide under the bar. */
export const BAR_STICKY = "top-14";

interface NavBarProps {
  user: UserOut;
  /**
   * How this deployment authenticates. Under `proxy` the upstream owns the
   * session, so the menu offers neither sign out nor switch account.
   */
  mode: AuthMode;
  /**
   * A switch into a test account, which this menu is the way out of.
   *
   * Only ever true under proxy, and that is exactly where it is needed: a test
   * account is not an admin, so the Settings section that started the switch
   * is not there to end it, and the menu offers nothing else in that mode. An
   * admin would be stuck as somebody else with no control on screen.
   */
  isSwitched: boolean;
  onSignOut: () => void;
}

const ITEM_CLASS =
  "block w-full text-left px-4 py-2.5 text-sm text-paper-700 " +
  "hover:bg-paper-100 transition-colors dark:text-paper-200 dark:hover:bg-paper-800";

/**
 * Which export formats to offer.
 *
 * MARCXML only in library mode. It is an exchange format for handing a
 * catalogue to another institution, and a household has nothing to do with it;
 * the server refuses the format outright without the mode, so this is about
 * clutter rather than about access.
 */
function exportFormats(libraryMode: boolean): ExportFormat[] {
  const formats: ExportFormat[] = [
    ExportFormat.csv,
    ExportFormat.txt,
    ExportFormat.html,
  ];
  return libraryMode ? [...formats, ExportFormat.marcxml] : formats;
}

/** What each format writes, typed over the whole enum so a new one needs a line. */
const EXPORT_HINTS: Record<ExportFormat, MessageKey> = {
  csv: "nav.exportFormat.csv",
  txt: "nav.exportFormat.txt",
  html: "nav.exportFormat.html",
  marcxml: "nav.exportFormat.marcxml",
};

/**
 * The application bar.
 *
 * Fixed to the top rather than a left rail. The rail cost 56px of a phone's
 * width on every screen to show three icons and a fold-out that had nowhere to
 * open into, and the app is mostly used from a phone.
 *
 * App chrome rather than a page, so it lives with App rather than in `pages/`.
 */
export default function NavBar({
  user,
  mode,
  isSwitched,
  onSignOut,
}: NavBarProps) {
  const {
    menuOpen,
    setMenuOpen,
    exportOpen,
    setExportOpen,
    menuRef,
    triggerRef,
  } = useMenu();
  // **All three, and reading only the first is what made a refused export
  // silent.** The hook has always returned the error and the pending flag and
  // this component destructured neither, so a 403 on MARCXML outside library
  // mode, a 401 past the edge handling and the 429 the route now answers all
  // showed the reader nothing at all: the button simply stopped working. The
  // backup door renders its equivalent through `ErrorState` and always has.
  //
  // Called here rather than in the menu, which unmounts on every close and
  // would take a refusal with it.
  const exporting = useExportLibrary();
  // MARCXML is offered only in library mode. The server refuses the format
  // without it, so this decides what a household is shown rather than what it
  // may do.
  const libraryMode = useLibraryMode();
  const waiting = useWaitingAtTheDesk();
  const { t } = useTranslation();

  const close = () => setMenuOpen(false);

  return (
    <nav
      className={`fixed top-0 left-0 right-0 ${BAR_HEIGHT} flex items-center gap-1 px-2 sm:px-4 z-50 bg-paper-0/85 backdrop-blur-xl border-b border-paper-200/70 dark:bg-paper-900/85 dark:border-paper-800/70`}
    >
      {/* A wordmark, not a logo. The app previously opened straight into a
          column of emoji, which is the single thing that most made it read as
          a toy rather than as an application. */}
      <Link to="/" className="shrink-0 mr-1 sm:mr-3">
        <span className="hidden md:block text-[15px] font-semibold tracking-tight text-paper-900 dark:text-paper-100">
          Endpaper
        </span>
        <span
          aria-hidden="true"
          className="md:hidden block w-7 h-7 rounded-md bg-accent-fill text-on-accent text-sm font-semibold grid place-items-center"
        >
          E
        </span>
      </Link>

      <div className="flex items-center gap-1 min-w-0">
        {PRIMARY.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            end={link.end}
            // The label is the accessible name at every width, so the icon
            // never has to carry the meaning on its own.
            aria-label={t(link.label)}
            className={linkClass}
          >
            <Icon name={link.icon} className="w-[18px] h-[18px] shrink-0" />
            <span className="hidden sm:block truncate">{t(link.label)}</span>
          </NavLink>
        ))}
      </div>

      <div className="ml-auto relative" ref={menuRef}>
        <button
          ref={triggerRef}
          aria-expanded={menuOpen}
          aria-haspopup="menu"
          // Names the member, so who is signed in is answerable from the bar
          // without opening anything.
          aria-label={t("nav.menuFor", { name: user.username })}
          onClick={() => setMenuOpen((open) => !open)}
          className="flex items-center gap-2 h-9 pl-1 pr-2 rounded-lg text-sm font-medium text-paper-600 hover:text-paper-900 hover:bg-paper-100 transition-colors dark:text-paper-400 dark:hover:text-paper-100 dark:hover:bg-paper-800"
        >
          {/* An initial, not a generic person emoji. It is the one place the
              interface can say "this is you" rather than "this is a user". */}
          <span
            aria-hidden="true"
            className="shrink-0 w-7 h-7 rounded-full grid place-items-center text-xs font-semibold bg-accent-100 text-accent-700 dark:bg-accent-500/20 dark:text-accent-200"
          >
            {user.username.slice(0, 1).toUpperCase()}
          </span>
          <span className="hidden md:block truncate max-w-32">
            {user.username}
          </span>
          <Icon name="menu" className="w-[18px] h-[18px] shrink-0" />
        </button>

        {menuOpen && (
          // Right-aligned and its own width: it hangs off the bar rather than
          // being squeezed to the trigger, which is what a popover is for.
          <div
            role="menu"
            aria-label={t("nav.menu")}
            className="absolute right-0 top-full mt-2 w-56 bg-paper-0 border border-paper-200 rounded-xl shadow-[var(--shadow-lift)] overflow-hidden dark:bg-paper-900 dark:border-paper-800"
          >
            {SECONDARY.filter((link) =>
              offered(link, user.is_admin, libraryMode),
            ).map((link) =>
              menuLink(
                link.to === "/desk" ? (
                  <DeskLabel label={t(link.label)} waiting={waiting} />
                ) : (
                  t(link.label)
                ),
                link.to,
                link.to,
                close,
              ),
            )}

            <ExportItems
              open={exportOpen}
              onToggle={() => setExportOpen((open) => !open)}
              libraryMode={libraryMode}
              {...exporting}
            />

            <SessionItems
              ownsTheSession={mode !== AuthMode.proxy}
              isSwitched={isSwitched}
              onClose={close}
              onSignOut={onSignOut}
            />
          </div>
        )}
      </div>
    </nav>
  );
}

/**
 * The menu's open state, the export panel inside it, and the two ways out of
 * it that are not a click on an item.
 *
 * Closing the menu folds the export panel too, so it never reopens on a panel
 * nobody asked for.
 */
function useMenu() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!menuOpen) {
      setExportOpen(false);
      return;
    }
    function handleClick(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    }
    // Escape closes it and hands focus back. Without this the only way out by
    // keyboard is to tab through every item in the menu.
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMenuOpen(false);
        triggerRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", handleClick);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleClick);
      document.removeEventListener("keydown", handleKey);
    };
  }, [menuOpen]);

  return {
    menuOpen,
    setMenuOpen,
    exportOpen,
    setExportOpen,
    menuRef,
    triggerRef,
  };
}

function linkClass({ isActive }: { isActive: boolean }): string {
  return [
    "relative flex items-center gap-2 px-2.5 sm:px-3 h-9 rounded-lg text-sm font-medium",
    "transition-[background-color,color] duration-150 ease-[var(--ease-out-soft)]",
    // The underline is the state and the tint only supports it. Colour alone
    // would leave the current page indistinguishable to anyone who cannot
    // separate these two hues.
    isActive
      ? "text-accent-700 bg-accent-50 dark:text-accent-200 dark:bg-accent-500/12 " +
        "after:absolute after:left-2.5 after:right-2.5 after:-bottom-[7px] " +
        "after:h-[2px] after:rounded-full after:bg-accent-fill " +
        "dark:after:bg-accent-400"
      : "text-paper-600 hover:text-paper-900 hover:bg-paper-100 " +
        "dark:text-paper-400 dark:hover:text-paper-100 dark:hover:bg-paper-800/70",
  ].join(" ");
}

/**
 * The Desk entry, with how many copies wait to be fetched or put back in
 * library mode (Q109). Nothing beside it at none, so a quiet desk reads quiet.
 */
function DeskLabel({
  label,
  waiting,
}: {
  label: string;
  waiting: number | null;
}) {
  const { t } = useTranslation();
  if (!waiting) return label;
  return (
    <span className="flex items-center justify-between gap-2">
      {label}
      <span className="sr-only">
        {t("nav.deskWaiting", { count: waiting })}
      </span>
      <span
        aria-hidden="true"
        className="rounded-full bg-accent-100 px-2 text-xs font-semibold text-accent-800 dark:bg-accent-900 dark:text-accent-100"
      >
        {waiting}
      </span>
    </span>
  );
}

/** A menu entry that navigates, and closes the menu on the way. */
function menuLink(
  children: ReactNode,
  to: string,
  key: string,
  onClose: () => void,
) {
  return (
    <Link
      key={key}
      to={to}
      role="menuitem"
      onClick={onClose}
      className={ITEM_CLASS}
    >
      {children}
    </Link>
  );
}

interface ExportItemsProps {
  open: boolean;
  onToggle: () => void;
  libraryMode: boolean;
  exportLibrary: (format: ExportFormat) => void;
  isExporting: boolean;
  error: unknown;
}

/** The export entry, the format picker it folds out, and what a refusal says. */
function ExportItems({
  open,
  onToggle,
  libraryMode,
  exportLibrary,
  isExporting,
  error,
}: ExportItemsProps) {
  const { t } = useTranslation();
  return (
    <>
      <button
        role="menuitem"
        onClick={onToggle}
        className={`${ITEM_CLASS} flex items-center justify-between`}
      >
        {t("nav.exportLibrary")}
        <Icon
          name="chevron"
          className={`w-3.5 h-3.5 opacity-60 transition-transform duration-150 ${
            open ? "rotate-90" : ""
          }`}
        />
      </button>

      {open && (
        <div className="border-t border-paper-200 bg-paper-100 flex gap-2 px-4 py-2.5 dark:border-paper-800 dark:bg-paper-950/60">
          {exportFormats(libraryMode).map((format) => (
            <button
              key={format}
              // **The menu stays open, where it used to close on this
              // click.** Closing it unmounted the only place the outcome
              // could be shown, which is half of why a refusal was
              // invisible. It still closes on Escape, on a click outside
              // and on every navigation item, which is how every other
              // popover here closes.
              onClick={() => exportLibrary(format)}
              title={t(EXPORT_HINTS[format])}
              disabled={isExporting}
              aria-busy={isExporting}
              className="flex-1 text-center py-1.5 text-xs font-medium rounded-lg border border-paper-200 bg-paper-0 text-paper-700 hover:border-accent-300 hover:text-accent-700 transition-colors uppercase tracking-wide disabled:opacity-60 dark:border-paper-700 dark:bg-paper-900 dark:text-paper-200 dark:hover:text-accent-300"
            >
              {format}
            </button>
          ))}
        </div>
      )}

      {open && error != null && (
        <div className="border-t border-paper-200 px-4 py-2.5 dark:border-paper-800">
          {/* No fallback of its own: what a reader needs to see here is
              the server's own sentence, which `ErrorState` renders
              verbatim, and the shared wording covers the case where
              nothing usable was thrown. */}
          <ErrorState error={error} />
        </div>
      )}
    </>
  );
}

interface SessionItemsProps {
  /**
   * False under proxy auth, where the upstream owns the session and the app
   * re-identifies the same person on the very next request. An offer that
   * cannot do anything is worse than no offer.
   */
  ownsTheSession: boolean;
  isSwitched: boolean;
  onClose: () => void;
  onSignOut: () => void;
}

/** The entries about the session itself: switch, sign out, or the way back. */
function SessionItems({
  ownsTheSession,
  isSwitched,
  onClose,
  onSignOut,
}: SessionItemsProps) {
  const { t } = useTranslation();
  const signOut = () => {
    onClose();
    onSignOut();
  };
  return (
    <>
      {ownsTheSession && (
        <>
          {/* A link, not a sign out: the current session survives until a
              new login succeeds. */}
          {menuLink(t("nav.switchAccount"), "/login", "switch", onClose)}

          <button
            role="menuitem"
            onClick={signOut}
            className="w-full text-left px-4 py-2.5 text-sm text-danger-600 hover:bg-danger-100 transition-colors dark:text-danger-300 dark:hover:bg-danger-700/25"
          >
            {t("nav.logout")}
          </button>
        </>
      )}

      {/* Same handler as sign out, and a different sentence, because in
          this mode that is what it does: drop the switch token and the
          cover cookie with it, and the upstream names the admin again on
          the next request. Nothing here signs anybody out of anything. */}
      {!ownsTheSession && isSwitched && (
        <button role="menuitem" onClick={signOut} className={ITEM_CLASS}>
          {t("nav.returnToMyAccount")}
        </button>
      )}
    </>
  );
}
