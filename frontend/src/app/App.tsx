import { lazy, useEffect, useState, type ReactNode } from "react";
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";

import { useQueryClient, type QueryClient } from "@tanstack/react-query";

import { onSessionEnded } from "../api/mutator";
import { Spinner } from "../components";
import { useTranslation, type Translate } from "../i18n";
import { ErrorPage, SessionEndedPage } from "../pages/errors";
import { useSetupPending } from "../pages/FirstRunPage/hooks";
import LoginPage from "../pages/LoginPage";
import PatronJoinPage from "../pages/PatronJoinPage";
import PublicCataloguePage, {
  LegalPage,
  NewArrivalsPage,
  NumbersPage,
  PublicBookPage,
  SignedOutCatalogue,
} from "../pages/PublicCataloguePage";
import Enrolment from "../pages/StationPage/components/Enrolment";
import StationEnded from "../pages/StationPage/components/StationEnded";
import { useSession } from "../pages/hooks";
import { LEGAL_PATH } from "../lib/legalText";
import { DEVICE_PATH, afterSignIn } from "../lib/signInDoor";
import { ENROL_PATH, stationPreference } from "../lib/station";
import { VISIT_PATH, isVisitPath, lecternPreference } from "../lib/visit";
import AppearanceSync from "./components/AppearanceSync";
import {
  useDeviceLandingOffered,
  useLibraryMode,
  usePreference,
  usePublishedCatalogue,
} from "./hooks";
import NavBar, { BAR_OFFSET } from "./components/NavBar";
import PageBoundary from "./components/PageBoundary";
import Providers from "./providers";
import AppRoutes from "./routes";

/**
 * A joined station's screen, loaded only on a device that is one. Its two
 * small screens above are drawn before a session is known, so they are
 * imported from their own modules: the page's barrel would bring the station,
 * and with it the scan page, into every first load.
 */
const StationPage = lazy(() => import("../pages/StationPage"));

/**
 * The Lectern's screen, loaded only on a device that is one or is joining as
 * one: it draws the station's catalogue through that page's barrel.
 */
const VisitPage = lazy(() => import("../pages/VisitPage"));

/**
 * The first run, loaded only while an admin has it to answer. Its question,
 * `useSetupPending`, is imported from the page's hooks module, since the shell
 * asks it on every signed in load.
 */
const FirstRunPage = lazy(() => import("../pages/FirstRunPage"));

/**
 * A library's device doors, loaded only on a signed out browser of a library,
 * at `/device` or, where its catalogue is not published, on any path with no
 * screen of its own. Every other signed out load, a household's included,
 * draws the login form or the catalogue and never needs them. Drawn only
 * through `Doors`, which holds its boundary.
 */
const DeviceLandingPage = lazy(() => import("../pages/DeviceLandingPage"));

/**
 * A patron's own page at home, `/patron`, loaded only when opened. Drawn
 * before the member session is asked about: a patron has no member account,
 * and their token is a different one (`api/mutator.ts`).
 */
const PatronPage = lazy(() => import("../pages/PatronPage"));

/** Where a patron asks for a reset code and spends one, loaded only when opened. */
const PatronResetPage = lazy(() => import("../pages/PatronResetPage"));

/**
 * This path, with or without a trailing slash, and nothing beneath it:
 * `/patron/join` and `/patron/reset` stay in the routes below.
 */
const PATRON_PATH = "/patron";

/**
 * Where OpenAthens sends a patron with no session of its own (ticket 916),
 * loaded only when opened and drawn before the member session, as `/patron`.
 */
const PatronOpenAthensPage = lazy(
  () => import("../pages/PatronOpenAthensPage"),
);
const PATRON_OPENATHENS_PATH = "/patron/openathens";

interface AppProps {
  /** Injectable so tests can supply a client with retries disabled. */
  queryClient?: QueryClient;
}

/**
 * The application shell.
 *
 * Routing is gated on the session, with **three deliberate exceptions**:
 * signed out, every path renders the login page (on a library with nothing
 * published, the device doors in front of it: `SignedOut`) except `/catalogue`,
 * the published catalogue and the only surface here meant to be read without
 * an account; `/patron/join` and `/patron/reset`, where a patron spends the
 * desk's invite or a reset code, which read nothing and sign nobody in; and
 * `/patron`, a patron's own page, drawn before the session is asked about
 * (`AppShell`) and signed into with a patron's own token. The server routes
 * behind them answer 404 unless patron accounts are on. On a library that
 * publishes its catalogue, the catalogue also takes the login page's place on
 * every path the table names no other screen for (`Landing`), `/login` keeping
 * the form: the same screen and the same gate, at more addresses.
 *
 * The catalogue publishes nothing on its own. The two screens behind it read
 * `/api/public/*`, which answers 404 unless an admin has turned on both library
 * mode and the publish switch, so on a household that has taken neither
 * decision the route renders "there is nothing here" and the gate is unchanged.
 */
export default function App({ queryClient }: AppProps) {
  return (
    <Providers queryClient={queryClient}>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </Providers>
  );
}

/**
 * Inside the router, so pages and NavBar can use routing hooks.
 *
 * **The Lectern is decided before the session is asked about**, and in its own
 * component so `useSession` never mounts under `/visit`: there every request
 * carries the Lectern's token, which `/auth/me` would answer 401, and the
 * session hook would end a pass nobody ended. A joined Lectern draws its own
 * screen on every path, so no address typed into it reaches the login form.
 *
 * **So is a patron's page, `/patron`**, after the Lectern: a joined Lectern
 * keeps its own screen, and a patron at home never meets the member login.
 * So is `/patron/openathens`, where OpenAthens sends a patron to sign in.
 */
function AppShell() {
  const lectern = usePreference(lecternPreference).value;
  const { pathname } = useLocation();
  if (isVisitPath(pathname)) {
    return (
      <PageBoundary>
        <VisitPage joined={lectern !== null} />
      </PageBoundary>
    );
  }
  if (lectern !== null) return <Navigate to={VISIT_PATH} replace />;
  if (pathname.replace(/\/$/, "") === PATRON_OPENATHENS_PATH) {
    return (
      <PageBoundary>
        <PatronOpenAthensPage />
      </PageBoundary>
    );
  }
  if (pathname.replace(/\/$/, "") === PATRON_PATH) {
    return (
      <PageBoundary>
        <PatronPage />
      </PageBoundary>
    );
  }
  return <SessionShell />;
}

/** Everything but the Lectern: the session, a station, or the app. */
function SessionShell() {
  const { t } = useTranslation();
  const sessionEnded = useSessionEndedAtEdge();
  const session = useSession();
  const station = usePreference(stationPreference).value;
  const { pathname } = useLocation();
  const { user, mode, signIn, signOut, isSwitched } = session;
  // Called before any branch returns, as a hook must be. Asks nothing for a
  // member, with nobody signed in, or on a station: a station's token may call
  // only its own routes, so `/api/settings` answers it 401 and the mutator
  // then signs the station out, even one acting for an admin.
  const setupPending = useSetupPending(
    user?.is_admin === true && station === null,
  );

  const before =
    beforeAnyone(sessionEnded, session, t) ??
    stationScreen(pathname, station, session);
  if (before !== null) return before;

  if (!user) {
    return (
      <SignedOutCatalogue>
        <Routes>
          {/* Declared before the catch-all, which claims everything else. The
              catalogue draws its own header and has no `NavBar`, so nothing
              here leaks a signed in control to a reader with no account. */}
          <Route path="/catalogue" element={<PublicCataloguePage />} />
          <Route path="/catalogue/numbers" element={<NumbersPage />} />
          <Route path="/catalogue/new" element={<NewArrivalsPage />} />
          <Route path="/catalogue/:id" element={<PublicBookPage />} />
          {/* A library's imprint, privacy notice and accessibility
              statement, which must be reachable without an account. */}
          <Route path={`${LEGAL_PATH}/:page`} element={<LegalPage />} />
          {/* Where a patron's invite lands. It signs nobody in, so it needs no
              session and gives none. */}
          <Route path="/patron/join" element={<PatronJoinPage />} />
          {/* Where a patron asks for a reset code and spends one; it too signs
              nobody in. */}
          <Route
            path="/patron/reset"
            element={
              <PageBoundary>
                <PatronResetPage />
              </PageBoundary>
            }
          />
          {/* Named so a published library, which draws its catalogue on the
              catch-all, still has a way to the form and to the doors. */}
          <Route path="/login" element={<SignInHere onSignIn={signIn} />} />
          <Route
            path={DEVICE_PATH}
            element={<SignInHere onSignIn={signIn} doors />}
          />
          <Route path="*" element={<Landing onSignIn={signIn} />} />
        </Routes>
      </SignedOutCatalogue>
    );
  }

  return (
    <>
      {/* Renders nothing. Here rather than in Providers because the appearance
          belongs to an account, and this is the first place one is known. */}
      <AppearanceSync accountId={user.id} />
      {/* The bar is fixed, so without this padding the first thing on every
          page sits underneath it. Imported rather than restated: see
          NavBar.BAR_OFFSET. */}
      <div className={BAR_OFFSET}>
        {/* In place of every route while nobody has chosen household or
            library, for an admin only: a member signing in first under a
            directory sees the app as before, and `setup_pending` is on the
            admin record alone. Done clears it, and the routes come back. */}
        {setupPending ? (
          <PageBoundary>
            <FirstRunPage />
          </PageBoundary>
        ) : (
          <AppRoutes user={user} mode={mode} onSignIn={signIn} />
        )}
      </div>
      <NavBar
        user={user}
        mode={mode}
        isSwitched={isSwitched}
        onSignOut={signOut}
      />
    </>
  );
}

type Session = ReturnType<typeof useSession>;

/**
 * A signed out path with no screen of its own: the device doors on a library
 * whose catalogue is not published, and the login form everywhere else.
 *
 * **Reached only past the station and Lectern branches**, so a joined device
 * never sees a door: a Lectern is drawn before the session is asked about, and
 * a station by `stationScreen`.
 */
function SignedOut({ onSignIn }: { onSignIn: Session["signIn"] }) {
  return useDeviceLandingOffered() ? (
    <Doors onSignIn={onSignIn} />
  ) : (
    <LoginPage onSignIn={onSignIn} />
  );
}

/**
 * The lazy device landing inside its own boundary, and the one place it is
 * drawn. The signed out routes have no `Suspense` above them, so drawn bare it
 * suspends the root: a direct load shows a blank page until the chunk arrives,
 * and a chunk that will not load reaches the app's boundary without the one
 * reload that recovers it.
 */
function Doors({ onSignIn }: { onSignIn: Session["signIn"] }) {
  return (
    <PageBoundary>
      <DeviceLandingPage onSignIn={onSignIn} />
    </PageBoundary>
  );
}

/**
 * A path the signed out table names no other screen for: the published
 * catalogue on a library that publishes one, and `SignedOut` everywhere else.
 * A sign in here stays on the path, so a member's deep link survives it.
 *
 * Nothing becomes readable by this: the listing reads `/api/public/*`, which
 * answers 404 unless both switches are on, the same gate `/catalogue` has.
 */
function Landing({ onSignIn }: { onSignIn: Session["signIn"] }) {
  return usePublishedCatalogue() ? (
    <PublicCataloguePage />
  ) : (
    <SignedOut onSignIn={onSignIn} />
  );
}

/**
 * `/login`, or with `doors` the device landing at `DEVICE_PATH` on a library.
 * A sign in here goes on to `afterSignIn`: staying put would draw the signed in
 * `/login`, the switch account form, over the session that just began.
 */
function SignInHere({
  onSignIn,
  doors = false,
}: {
  onSignIn: Session["signIn"];
  doors?: boolean;
}) {
  const navigate = useNavigate();
  const { state } = useLocation();
  const libraryMode = useLibraryMode();
  const signedIn: Session["signIn"] = (user, token) => {
    onSignIn(user, token);
    navigate(afterSignIn(state), { replace: true });
  };
  if (doors && libraryMode) return <Doors onSignIn={signedIn} />;
  return <SignedOut onSignIn={signedIn} />;
}

/**
 * What the shell draws before it knows whether anybody is here, or null.
 *
 * The session ended at the edge comes before every other branch. This state
 * is reached from inside a request, so whatever the shell was showing at the
 * time is what it keeps showing: placed after the spinner below, it would
 * leave the spinner up for ever.
 */
function beforeAnyone(
  sessionEnded: boolean,
  { isResolving, proxyUnidentified }: Session,
  t: Translate,
): ReactNode {
  if (sessionEnded) return <SessionEndedPage />;
  // Under proxy auth the identity arrives from the server, so there is a
  // moment before we know who this is. Rendering the login form during it
  // would flash a screen that mode never uses.
  if (isResolving) return <Spinner label={t("login.signingYouIn")} />;
  // The upstream did not identify anyone. A login form would be useless
  // here, since this deployment has no local passwords to offer.
  if (proxyUnidentified) return <ErrorPage />;
  return null;
}

/** What a station, or a device becoming one, is drawn instead of the app; or null. */
function stationScreen(
  pathname: string,
  station: string | null,
  { user, signIn, signOut }: Session,
): ReactNode {
  // Where an admin's code lands, signed in or not, and **before the station
  // branch**: spending it replaces any session this browser held, a station's
  // included, which is what joining a device means. Below it, a code opened on
  // a joined station would sit unspent in the address bar and the history.
  if (pathname === ENROL_PATH) return <Enrolment onSignIn={signIn} />;
  if (station === null) return null;
  // A joined station sees its scanning modes and the catalogue in the
  // building, and nothing else: see StationPage.
  if (user) {
    return (
      <PageBoundary>
        <StationPage
          accountId={user.id}
          isAdmin={user.is_admin}
          label={station}
          onLeave={signOut}
        />
      </PageBoundary>
    );
  }
  // The station's token stopped working. The login form is no use at a
  // shelf, so this says why and how to get back.
  return <StationEnded />;
}

/**
 * True once the proxy has signed us out and a reload has not brought us back.
 *
 * Component state rather than a module flag in `mutator.ts`: a flag would
 * outlive the mount that read it, so the second test in a file, or a second
 * mount in a browser, would start out already dead.
 *
 * **The cache is emptied here, and this is the only place that has to.** Every
 * other way a session ends leaves the document: `signOut` clears the client
 * itself, and `endSession` navigates to `/login`, which drops all memory with
 * the page. This branch does neither, so without the clear the QueryClient
 * would go on holding every book, loan, quote and setting the reader fetched,
 * behind a screen telling them their session is over.
 */
function useSessionEndedAtEdge(): boolean {
  const queryClient = useQueryClient();
  const [ended, setEnded] = useState(false);

  useEffect(
    () =>
      onSessionEnded(() => {
        queryClient.clear();
        setEnded(true);
      }),
    [queryClient],
  );

  return ended;
}
