import { lazy, type ComponentType, type ReactNode } from "react";
import { Route, Routes } from "react-router-dom";

import type { AuthMode, UserOut } from "../api/generated/model";
import { Spinner } from "../components";
import { useTranslation } from "../i18n";
import { LEGAL_PATH } from "../lib/legalText";
import { NotFoundPage } from "../pages/errors";
import Home from "../pages/Home";
import LoginPage from "../pages/LoginPage";
import PatronJoinPage from "../pages/PatronJoinPage";
import PublicCataloguePage, {
  LegalPage,
  NewArrivalsPage,
  NumbersPage,
  PublicBookPage,
} from "../pages/PublicCataloguePage";
import type * as Settings from "../pages/SettingsPage";
import PageBoundary from "./components/PageBoundary";
import { useFeatureFlagsState } from "./hooks";

// **Every page but Home loads when it is first opened**, so a first load
// carries the shell and the screen it lands on. Home is where a signed in
// load lands; the login, join and catalogue pages are static because the
// signed out table in `App.tsx` imports them, and a lazy edge beside a static
// one moves nothing. `tests/firstLoad.test.ts` reds on a page pulled back in.
const AppearancePage = lazy(() => import("../pages/AppearancePage"));
const AuthorsPage = lazy(() => import("../pages/AuthorsPage"));
const BookDetail = lazy(() => import("../pages/BookDetail"));
const CollectionsPage = lazy(() => import("../pages/CollectionsPage"));
const DeskPage = lazy(() => import("../pages/DeskPage"));
const DuplicatesPage = lazy(() => import("../pages/DuplicatesPage"));
const FirstRunPage = lazy(() => import("../pages/FirstRunPage"));
const LoansPage = lazy(() => import("../pages/LoansPage"));
const MaintainPage = lazy(() => import("../pages/MaintainPage"));
const OverduePage = lazy(() => import("../pages/OverduePage"));
const PatronResetPage = lazy(() => import("../pages/PatronResetPage"));
const PatronsPage = lazy(() => import("../pages/PatronsPage"));
const PickupsPage = lazy(() => import("../pages/PickupsPage"));
const PrintQueue = lazy(() => import("../pages/PrintQueue"));
const QuotesPage = lazy(() => import("../pages/QuotesPage"));
const ScanPage = lazy(() => import("../pages/ScanPage"));
const SeriesPage = lazy(() => import("../pages/SeriesPage"));
const StatsPage = lazy(() => import("../pages/StatsPage"));
const LibraryStatisticsPage = lazy(
  () => import("../pages/LibraryStatisticsPage"),
);
const TrashPage = lazy(() => import("../pages/TrashPage"));
const CashUpPage = lazy(() => import("../pages/CashUpPage"));
const YearlyReturnPage = lazy(() => import("../pages/YearlyReturnPage"));

/**
 * The stocktake with the filing its route grants, as one chunk pair loaded
 * together. A lazy `FileHere` passed in on its own would suspend after the walk
 * had drawn, outside a transition, and blank the page for the spinner.
 */
const StocktakePage = lazy(async () => {
  const [{ default: Stocktake }, { default: FileHere }] = await Promise.all([
    import("../pages/StocktakePage"),
    import("../pages/StocktakePage/FileHere"),
  ]);
  return {
    default: function StocktakeWithFiling({ isAdmin }: { isAdmin: boolean }) {
      return <Stocktake fileHere={FileHere} isAdmin={isAdmin} />;
    },
  };
});

/**
 * One settings screen from the settings barrel. Each is the same chunk, so
 * opening one settings screen loads them all, which is the size of one page.
 */
function settingsScreen<Props>(
  pick: (screens: typeof Settings) => ComponentType<Props>,
) {
  return lazy(async () => ({
    default: pick(await import("../pages/SettingsPage")),
  }));
}

const SettingsPage = settingsScreen((screens) => screens.default);
const AboutSettingsPage = settingsScreen(
  (screens) => screens.AboutSettingsPage,
);
const AccountSettingsPage = settingsScreen(
  (screens) => screens.AccountSettingsPage,
);
const AppearanceSettingsPage = settingsScreen(
  (screens) => screens.AppearanceSettingsPage,
);
const CatalogueSettingsPage = settingsScreen(
  (screens) => screens.CatalogueSettingsPage,
);
const DataSettingsPage = settingsScreen((screens) => screens.DataSettingsPage);
const DevicesSettingsPage = settingsScreen(
  (screens) => screens.DevicesSettingsPage,
);
const LendingSettingsPage = settingsScreen(
  (screens) => screens.LendingSettingsPage,
);
const LibrarySettingsPage = settingsScreen(
  (screens) => screens.LibrarySettingsPage,
);
const MailTextsSettingsPage = settingsScreen(
  (screens) => screens.MailTextsSettingsPage,
);
const PublicCatalogueSettingsPage = settingsScreen(
  (screens) => screens.PublicCatalogueSettingsPage,
);
const RecordSetsSettingsPage = settingsScreen(
  (screens) => screens.RecordSetsSettingsPage,
);
const WelcomeSettingsPage = settingsScreen(
  (screens) => screens.WelcomeSettingsPage,
);

interface AppRoutesProps {
  user: UserOut;
  /** Settings says what returning from a switched session costs in this mode. */
  mode: AuthMode;
  /** Also how a switch lands: it is a sign-in on somebody else's account. */
  onSignIn: (user: UserOut, token: string) => void;
}

/**
 * The patron register's route, mounted for an admin, and for a member only in
 * library mode, where the desk finds and registers patrons (Q138, Q231). A household member who
 * types the address meets the 404 page rather than a screen of refusals: the
 * API answers that member 404 too, and this keeps the fact of a register out
 * of their sight as well. **A member's route stays mounted until the flags
 * answer**, drawing a spinner: a missing flag means "not yet" as well as "no",
 * and unmounting on "not yet" shows a library mode deep link the 404 page
 * first. Called as a function, never rendered as a component: `Routes` reads
 * its children's props and refuses any element that is not a `Route`.
 */
function patronsRoute(
  user: UserOut,
  libraryMode: boolean,
  isResolved: boolean,
  loadingLabel: string,
) {
  if (!(user.is_admin || libraryMode || !isResolved)) return null;
  return (
    <Route
      path="/patrons"
      element={
        user.is_admin || isResolved ? (
          <PatronsPage isAdmin={user.is_admin} />
        ) : (
          <Spinner label={loadingLabel} />
        )
      }
    />
  );
}

/**
 * The statistics pages an admin alone reads, mounted only for one: the cash
 * up is money, and the yearly return carries patron and money figures. The
 * yearly report mail links to the return (`RETURN_PATH` in reports.py).
 */
function adminStatisticsRoutes() {
  return (
    <>
      <Route
        path="/statistics/cash-up"
        element={
          <LibraryModeOnly>
            <CashUpPage />
          </LibraryModeOnly>
        }
      />
      <Route
        path="/statistics/return"
        element={
          <LibraryModeOnly>
            <YearlyReturnPage />
          </LibraryModeOnly>
        }
      />
    </>
  );
}

/**
 * The signed-in route table.
 *
 * Every import here comes from a page's `index.ts`, never from a file inside
 * one. That barrel is the page's public surface. The one second barrel is
 * the stocktake's `FileHere`, kept out of the page's own because a joined
 * station imports that one and may not make the write `FileHere` makes.
 */
export default function AppRoutes({ user, mode, onSignIn }: AppRoutesProps) {
  const { t } = useTranslation();
  const { flags, isResolved } = useFeatureFlagsState();
  const libraryMode = flags?.library_mode ?? false;
  return (
    <PageBoundary>
      <Routes>
        <Route path="/" element={<Home isAdmin={user.is_admin} />} />
        {/* Keyed on the account, so a change of identity with the page open
            (under proxy it needs nothing from this app) starts the form again
            from the new member's carry rather than the last one's. */}
        <Route
          path="/scan"
          element={
            <ScanPage
              key={user.id}
              accountId={user.id}
              isAdmin={user.is_admin}
            />
          }
        />
        <Route path="/book/:id" element={<BookDetail currentUser={user} />} />
        <Route path="/loans" element={<LoansPage currentUser={user} />} />
        {/* A child path of `/loans` rather than a sibling at the root, because
            that is what it is: the same records, narrowed to the ones worth
            chasing. React Router matches whole paths, so the order of these two
            does not decide anything; the nesting is for the reader's address
            bar and their back button. */}
        <Route path="/loans/overdue" element={<OverduePage />} />
        {/* For every member, since a return and a renewal are shelf actions;
            check out is an admin's, and every member's in library mode, as the
            API says. */}
        <Route
          path="/desk"
          element={
            <DeskPage
              canCheckOut={user.is_admin || libraryMode}
              isAdmin={user.is_admin}
            />
          }
        />
        {/* The fetch inbox, library mode's alone (Q109): a household has none
            and the API answers it 404. Mounted until the flags answer, for
            `patronsRoute`'s reason. */}
        {(libraryMode || !isResolved) && (
          <Route
            path="/desk/pickups"
            element={
              isResolved ? (
                <PickupsPage below={<PrintQueue />} />
              ) : (
                <Spinner label={t("common.loading")} />
              )
            }
          />
        )}
        <Route path="/maintain" element={<MaintainPage />} />
        <Route
          path="/stocktake"
          element={<StocktakePage isAdmin={user.is_admin} />}
        />
        <Route path="/series" element={<SeriesPage />} />
        <Route path="/authors" element={<AuthorsPage />} />
        <Route
          path="/collections"
          element={<CollectionsPage isAdmin={user.is_admin} />}
        />
        <Route path="/quotes" element={<QuotesPage />} />
        <Route path="/duplicates" element={<DuplicatesPage />} />
        <Route path="/stats" element={<StatsPage />} />
        <Route
          path="/statistics"
          element={
            <LibraryModeOnly>
              <LibraryStatisticsPage isAdmin={user.is_admin} />
            </LibraryModeOnly>
          }
        />
        {user.is_admin && adminStatisticsRoutes()}
        {patronsRoute(user, libraryMode, isResolved, t("common.loading"))}
        {/* "Run the setup again" from the settings index: the first run, filled
            with the switches as stored. Admin only, for the reason
            `patronsRoute` gives. */}
        {user.is_admin && <Route path="/setup" element={<FirstRunPage />} />}
        {/* Settings is an index of six routes rather than one long page. The
            order here is the order `SETTINGS_ROUTES` draws them in, and that
            table is what the index page reads: a route added in one place and
            not the other is a link to a 404, or a screen nothing reaches. */}
        <Route path="/settings" element={<SettingsPage currentUser={user} />} />
        <Route
          path="/settings/appearance"
          element={<AppearanceSettingsPage />}
        />
        {/* A child of Appearance rather than a sibling, because that is what it
            is: the palette and wallpaper picker the Appearance screen links to.
            Inside the signed-in table, deliberately. `ThemeProvider` sits above
            the session gate and does not unmount on sign-out, so a picker the
            login screen could reach would write a choice into the account that
            left. See `ThemeProvider.release`. */}
        <Route path="/settings/appearance/theme" element={<AppearancePage />} />
        <Route
          path="/settings/account"
          element={<AccountSettingsPage currentUser={user} />}
        />
        <Route path="/settings/catalogue" element={<CatalogueSettingsPage />} />
        <Route path="/settings/library" element={<LibrarySettingsPage />} />
        <Route
          path="/settings/library/record-sets"
          element={<RecordSetsSettingsPage />}
        />
        <Route
          path="/settings/public"
          element={<PublicCatalogueSettingsPage />}
        />
        <Route
          path="/settings/welcome"
          element={<WelcomeSettingsPage isAdmin={user.is_admin} />}
        />
        <Route path="/settings/lending" element={<LendingSettingsPage />} />
        <Route
          path="/settings/data"
          element={<DataSettingsPage mode={mode} onSignIn={onSignIn} />}
        />
        <Route
          path="/settings/devices"
          element={<DevicesSettingsPage mode={mode} />}
        />
        <Route path="/settings/mail" element={<MailTextsSettingsPage />} />
        <Route path="/settings/about" element={<AboutSettingsPage />} />
        <Route path="/trash" element={<TrashPage currentUser={user} />} />
        {/* The published catalogue, mounted here **as well as** above the
            session gate in `App.tsx`. A member following a link to a public
            record would otherwise land on the 404 page, and an admin who has
            just switched publishing on has no way to look at what they
            published. The two screens are identical either way: they read the
            public endpoints, which attach no token and answer the same to
            everybody. */}
        <Route path="/catalogue" element={<PublicCataloguePage />} />
        <Route path="/catalogue/numbers" element={<NumbersPage />} />
        <Route path="/catalogue/new" element={<NewArrivalsPage />} />
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
        <Route path={`${LEGAL_PATH}/:page`} element={<LegalPage />} />
        {/* A signed in desk may open an invite or reset link to check it;
            the pages sign nobody in and touch no session. */}
        <Route path="/patron/join" element={<PatronJoinPage />} />
        <Route path="/patron/reset" element={<PatronResetPage />} />
        {/* Reachable while signed in so "Switch Account" can show the form
            without ending the current session first. */}
        <Route path="/login" element={<LoginPage onSignIn={onSignIn} />} />
        {/* A real 404 page. This used to redirect to "/", which quietly hid
            every mistyped or dead link. */}
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </PageBoundary>
  );
}

/**
 * A page of the library's statistics, in library mode alone.
 *
 * The API answers 404 outside library mode, an admin's request included, so
 * a household meets the 404 page here too rather than a screen of refusals.
 * A spinner until the flags answer, for the reason `patronsRoute` gives.
 */
function LibraryModeOnly({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const { flags, isResolved } = useFeatureFlagsState();
  if (!isResolved) return <Spinner label={t("common.loading")} />;
  return flags?.library_mode ? children : <NotFoundPage />;
}
