/**
 * The single fetch implementation every generated endpoint calls.
 *
 * Orval generates one function per API operation, and each delegates the
 * actual request to this. That makes it the one place where the bearer token
 * is attached, an expired session is handled, and the server's error shape is
 * turned into something the UI can display. None of that is known to the generator
 * anything about.
 *
 * Nothing outside this file should call `fetch` directly.
 */

import { isVisitPath } from "../lib/visit";

const TOKEN_KEY = "token";
const USER_KEY = "user";
/**
 * A Lectern's token, under its own key rather than the session's, so a staff
 * member signing in on that browser does not inherit the Lectern and the
 * Lectern never sends a staff member's token from a public screen.
 */
const LECTERN_TOKEN_KEY = "endpaper.lectern-token";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /**
     * The book an error is about, when the server named one.
     *
     * Set by a 409 naming a Book the caller may see: a duplicate ISBN, or a
     * file another Book already holds. It is what lets "already in the
     * library" offer to open the book rather than being a sentence the reader
     * can do nothing with.
     */
    readonly bookId?: number,
    /**
     * Which refusal this is, when the server said: the `code` beside the
     * `message` in an object `detail`. Read rather than the status where one
     * route answers 409 for more than one reason, such as a file reference's
     * ceiling and a file another Book holds.
     */
    readonly code?: string,
    /**
     * How many things the refusal is about, when the server counted: the
     * `count` beside a `code`, so a page can word the refusal in the reader's
     * language rather than show the server's English sentence.
     */
    readonly count?: number,
    /**
     * How many seconds a 429 asks the caller to wait, from `Retry-After`, so
     * a page can say when to try again rather than only that it was refused.
     */
    readonly retryAfter?: number,
    /**
     * Each refused field's code, when the server named several at once: the
     * `refusals` map beside the `message`, keyed by the field. A settings
     * form puts each beside its own field rather than one sentence above all.
     */
    readonly refusals?: Readonly<Record<string, string>>,
    /**
     * Each part of a count, when the server counted in parts: the `counts`
     * map beside `count`, such as each stage of the patron lifecycle a
     * switch on would reach, so a confirm can name every one.
     */
    readonly counts?: Readonly<Record<string, number>>,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/**
 * The request never got an answer.
 *
 * Distinct from `ApiError`, which carries a status and a sentence the server
 * wrote for the reader. This one has neither: `fetch` rejected, so nothing
 * reached the origin or nothing came back. The browser's own message for that
 * is a bare `TypeError: Failed to fetch`, which used to be printed to the
 * reader verbatim: untranslated, not a sentence, and no use to somebody on a
 * phone. Reported live from a mobile client behind a VPN whose MTU was
 * black-holing large HTTP/3 responses.
 *
 * The cause is kept for the console. The message shown is chosen by
 * `errorText`, which has the catalogue.
 *
 * Classified here rather than anywhere downstream because this is the only
 * place that can tell a rejection from a response. Everywhere else it would
 * be a guess from the text of a string the browser vendor chooses.
 */
export class NetworkError extends Error {
  constructor(cause: unknown) {
    super("Network request failed", { cause });
    this.name = "NetworkError";
  }
}

/** Run a request, turning a rejected fetch into a `NetworkError`. */
async function request(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch (error) {
    // A rejection here is transport level. An HTTP error, even a 502 from the
    // proxy, arrives as a resolved response and is handled further down.
    throw new NetworkError(error);
  }
}

export function getToken(): string | null {
  // Storage a browser refuses to read means no token, not a failed request.
  // Behind the forward-auth portal the request needs none, so a throw here
  // would break every page for a reader whose browser blocks site data;
  // elsewhere it is a 401, the same as being signed out. An admin switched
  // into another account whose storage starts refusing mid session sends
  // requests as the admin, reads and writes alike: no privilege is gained,
  // since the portal already vouches for the admin, and it needs storage that
  // accepted the switch in the first place.
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setSession(token: string, user: unknown): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  // Storage that refuses the removal cannot be cleared from here, and every
  // caller has a next step that still has to run: the reload or the session
  // ended screen at the edge, the login screen on a 401, an ordinary sign out,
  // the switch back under the portal. A throw here would skip it and hand the
  // reader a raw storage error. `setSession` keeps throwing: a sign in that
  // cannot be kept is a failure the login form should show. One case this
  // trades away: storage that refuses the removal while still answering reads
  // keeps the token, so a local or ldap sign out shows signed out and the next
  // page load signs back in. No browser is known to refuse one and not the
  // other; blocked site data refuses both.
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  } catch {
    // Nothing to do: see above.
  }
}

/**
 * Keep the token a Lectern was joined with, and drop any session this browser
 * held. Throws where storage refuses, as `setSession` does.
 *
 * **The session goes with the join**: an admin shows the code in an ordinary
 * window, often signed in, and a joined browser never sends that token again,
 * since the shell draws the Lectern on every path. Kept, it would sit on a
 * public machine for its week, one escape from the kiosk away from a visitor.
 */
export function setLecternToken(token: string): void {
  localStorage.setItem(LECTERN_TOKEN_KEY, token);
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

/** The Lectern's token, or null; storage that refuses to answer holds none. */
function lecternToken(): string | null {
  try {
    return localStorage.getItem(LECTERN_TOKEN_KEY);
  } catch {
    return null;
  }
}

/** Whether this browser holds a Lectern's token. */
export function hasLecternToken(): boolean {
  return lecternToken() !== null;
}

/**
 * A patron's token (ticket 826), sent to `/api/patron/` and nowhere else, and
 * the only token sent there: a member signed in on the same browser is never
 * a patron's session, nor a patron a member's.
 *
 * **In the tab's `sessionStorage`, never `localStorage`**, where the member's
 * token lives: a reload at home keeps the patron signed in and closing the
 * tab ends it (owner, Q52). Where storage refuses the write, the token is held
 * in this module instead and the session lasts as long as the page.
 *
 * **At a Lectern, in this module alone** (826 phase 5): a reload, a closed tab
 * or a crash signs the patron out, and nothing of the session is left in the
 * storage of a public computer. Neither storage is read there either, so a
 * token a tab kept at home is never sent from the Lectern's screen.
 */
const PATRON_TOKEN_KEY = "endpaper.patron-token";
const PATRON_TOKEN_EVENT = "endpaper:patron-token";
const PATRON_PATH = "/api/patron/";
const PATRON_SIGN_IN_PATH = "/api/patron/sign-in";

/** Set only while `sessionStorage` refuses, so a token never outlives a cleared tab here. */
let patronTokenHeld: string | null = null;

/** The signed in patron's token, or null. */
export function patronToken(): string | null {
  if (asLectern()) return patronTokenHeld;
  try {
    return sessionStorage.getItem(PATRON_TOKEN_KEY) ?? patronTokenHeld;
  } catch {
    return patronTokenHeld;
  }
}

export function setPatronToken(token: string): void {
  patronTokenHeld = asLectern() ? token : keptInTheTab(token);
  window.dispatchEvent(new Event(PATRON_TOKEN_EVENT));
}

/** Keep `token` in the tab's storage: null once kept, the token itself where storage refuses. */
function keptInTheTab(token: string): string | null {
  try {
    sessionStorage.setItem(PATRON_TOKEN_KEY, token);
    return null;
  } catch {
    return token;
  }
}

export function clearPatronToken(): void {
  patronTokenHeld = null;
  try {
    sessionStorage.removeItem(PATRON_TOKEN_KEY);
  } catch {
    // Nothing to do: storage that refuses holds no token to remove.
  }
  window.dispatchEvent(new Event(PATRON_TOKEN_EVENT));
}

/** Call `listener` whenever the patron's token is set or cleared, here or by a 401. */
export function onPatronTokenChanged(listener: () => void): () => void {
  window.addEventListener(PATRON_TOKEN_EVENT, listener);
  return () => window.removeEventListener(PATRON_TOKEN_EVENT, listener);
}

function isPatronRequest(url: string): boolean {
  return url.startsWith(PATRON_PATH);
}

/**
 * A 401 under `/api/patron/`. From sign in it is a wrong name or password, for
 * the form to say. From any other route it is the patron's session over (the
 * server's idle, its cap, a sign out elsewhere), so the patron's token goes,
 * **and the member's session is left alone**: ending it here would sign a
 * member out for a patron's expiry.
 */
async function patronRefused(
  url: string,
  response: Response,
): Promise<ApiError> {
  if (!url.startsWith(PATRON_SIGN_IN_PATH)) clearPatronToken();
  return refusal(response);
}

/** Drop a Lectern's token the server refused, so a dead credential is not left on a public machine. */
function clearLecternToken(): void {
  try {
    localStorage.removeItem(LECTERN_TOKEN_KEY);
  } catch {
    // Nothing to do: the pass ended screen is drawn either way.
  }
}

/**
 * Fired when the Lectern's token stops working: revoked, lapsed, or ended by a
 * restore. An event for the reason `SESSION_ENDED_EVENT` is one.
 */
const LECTERN_PASS_ENDED_EVENT = "endpaper:lectern-pass-ended";

/** Subscribe to that event. Returns the unsubscribe. */
export function onLecternPassEnded(listener: () => void): () => void {
  window.addEventListener(LECTERN_PASS_ENDED_EVENT, listener);
  return () => window.removeEventListener(LECTERN_PASS_ENDED_EVENT, listener);
}

/**
 * Whether this request goes out as the Lectern: the page is under `/visit`.
 * **The path, not the token's presence**, so a browser holding both a staff
 * session and a Lectern token sends each only from its own screen.
 */
function asLectern(): boolean {
  return isVisitPath(window.location.pathname);
}

/**
 * A 401 on the Lectern's screen is its pass ending. **Never `endSession`**,
 * whose navigation to `/login` would put the login form on a public screen
 * and drop the staff session this browser may hold for its own screen.
 */
function endLecternPass(): void {
  clearLecternToken();
  window.dispatchEvent(new Event(LECTERN_PASS_ENDED_EVENT));
}

/** A character somebody can see: a letter, a digit, punctuation or a symbol. */
const SEEN = /[\p{L}\p{N}\p{P}\p{S}]/u;

/**
 * Whether `text` is a message with something in it to read.
 *
 * **A blank `detail`, `msg` or `message` is no message**, and falls through
 * to the status text: the schema's 422 body allows a `msg` of nothing but
 * whitespace, and taken as the message it drew an alert holding a retry
 * button and no words. Blank means nothing seen, not only whitespace: a zero
 * width space or a soft hyphen survives `trim()` and shows nothing either.
 */
function readable(text: unknown): text is string {
  return typeof text === "string" && SEEN.test(text);
}

/** What a failed response says, read by `errorDetail`. */
interface ErrorDetail {
  message: string;
  bookId?: number;
  code?: string;
  count?: number;
  refusals?: Readonly<Record<string, string>>;
  counts?: Readonly<Record<string, number>>;
}

/**
 * An object `detail`, read as a message, a Book it names, a code saying
 * which refusal it is and a count. A message that is not readable falls back
 * to the status text; a book id, code or count of the wrong type is dropped
 * alone.
 */
function objectDetail(detail: object, statusText: string): ErrorDetail {
  const {
    message,
    book_id: bookId,
    code,
    count,
    refusals,
    counts,
  } = detail as {
    message?: unknown;
    book_id?: unknown;
    code?: unknown;
    count?: unknown;
    refusals?: unknown;
    counts?: unknown;
  };
  // The book is kept when the sentence is blank: it is what lets the
  // reader open the copy already on the shelf.
  return {
    message: readable(message) ? message : statusText,
    bookId: typeof bookId === "number" ? bookId : undefined,
    code: typeof code === "string" ? code : undefined,
    count: Number.isInteger(count) ? (count as number) : undefined,
    refusals: mapOf(refusals, isCode),
    counts: mapOf(counts, isWholeNumber),
  };
}

/**
 * A map whose every value `holds`, as a `refusals` map of field to code or a
 * `counts` map of part to whole number, or undefined where it is not one.
 */
function mapOf<T>(
  value: unknown,
  holds: (entry: unknown) => entry is T,
): Readonly<Record<string, T>> | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return undefined;
  }
  const entries = Object.entries(value);
  return entries.every(([, entry]) => holds(entry))
    ? Object.fromEntries(entries as [string, T][])
    : undefined;
}

function isCode(entry: unknown): entry is string {
  return typeof entry === "string";
}

function isWholeNumber(entry: unknown): entry is number {
  return Number.isInteger(entry);
}

/**
 * A `detail` read by its shape, or undefined where none of the three says
 * anything readable and the status text is all there is.
 */
function detailOf(
  detail: unknown,
  statusText: string,
): ErrorDetail | undefined {
  if (readable(detail)) return { message: detail };
  // A list with no readable `msg` in it says nothing, and is not then read as
  // an object, which a list also is.
  if (Array.isArray(detail)) return fieldMessages(detail);
  // An object detail: a message plus whatever the route could say about it.
  if (detail && typeof detail === "object") {
    return objectDetail(detail, statusText);
  }
  return undefined;
}

/** A 422's per field objects, as one message of every readable `msg`. */
function fieldMessages(detail: unknown[]): { message: string } | undefined {
  const messages = detail
    .map((item) => (item as { msg?: unknown }).msg)
    .filter(readable);
  return messages.length > 0 ? { message: messages.join(", ") } : undefined;
}

/**
 * Read what a failed response says, and anything it says about what to do.
 *
 * FastAPI puts it in `detail`, which is a string for a raised
 * `HTTPException`, an array of per-field objects for a 422, and an object
 * where a route wanted to say more than a sentence. A non-JSON body is
 * possible too, a reverse proxy's own error page, so all four end up here.
 */
async function errorDetail(response: Response): Promise<ErrorDetail> {
  try {
    const body: unknown = await response.json();
    const read = detailOf(
      (body as { detail?: unknown }).detail,
      response.statusText,
    );
    if (read !== undefined) return read;
  } catch {
    // Body was not JSON, so fall through to the status text.
  }
  // **Empty over HTTP/2, which has no reason phrase, and left empty.** An
  // `ApiError` with no message is named by the caller's own fallback, in the
  // reader's language (`errorText`); an English literal here was what a
  // German reader saw.
  return { message: response.statusText };
}

/** Where to send someone whose session has ended. */
const LOGIN_PATH = "/login";

/**
 * Endpoints where a 401 means "those credentials are wrong", not "your session
 * expired".
 *
 * Without this distinction, a mistyped password is handled as an expired
 * session: the stored session is cleared and the server's "Incorrect username
 * or password" is replaced with "Your session has expired", which is both
 * wrong and, for someone who was not signed in to begin with, nonsense.
 *
 * `/auth/switch` is the sharpest case of the three, because the caller **is**
 * signed in: an admin who mistypes a test account's password would be signed
 * out of their own session and sent to the login screen, having changed
 * nothing. Measured, not predicted.
 */
const CREDENTIAL_PATHS = ["/auth/login", "/auth/register", "/auth/switch"];

function isCredentialRequest(url: string): boolean {
  return CREDENTIAL_PATHS.some((path) => url.includes(path));
}

function endSession(): void {
  clearSession();
  // A full navigation rather than a router push: the session is gone, so the
  // cleanest thing is to drop all in-memory state with it.
  if (window.location.pathname !== LOGIN_PATH) {
    window.location.href = LOGIN_PATH;
  }
}

/**
 * Fired when the session ended and reloading cannot fix it.
 *
 * An event rather than state read by the shell: the only consumer is one
 * component, and module state holding "the session is over" would outlive the
 * mount that read it, so a remount would start out already dead. That is the
 * opposite of `reloadRequested` below, which is module state precisely because
 * it must last exactly as long as the document.
 */
const SESSION_ENDED_EVENT = "endpaper:session-ended";

/** Subscribe to that event. Returns the unsubscribe. */
export function onSessionEnded(listener: () => void): () => void {
  window.addEventListener(SESSION_ENDED_EVENT, listener);
  return () => window.removeEventListener(SESSION_ENDED_EVENT, listener);
}

/**
 * When the last automatic reload happened, per tab.
 *
 * `sessionStorage`, not `localStorage`: this is about one tab's own reload, and
 * it should die with the tab rather than teach the next one about a session
 * that ended yesterday.
 */
const RELOAD_MARKER_KEY = "endpaper.edge-reload";

/**
 * How recently a reload has to have happened for the next edge sign-out to
 * count as a loop rather than as an unrelated second expiry.
 *
 * Long enough to cover a reload plus a boot plus the first requests, short
 * enough that somebody who signed in again and read for a minute gets the
 * ordinary reload rather than the dead-end screen.
 */
const RELOAD_WINDOW_MS = 30_000;

/** The marker, or null if there is none and if storage cannot be read. */
function lastReloadAt(): number | null {
  try {
    const stored = sessionStorage.getItem(RELOAD_MARKER_KEY);
    const at = stored === null ? NaN : Number(stored);
    return Number.isFinite(at) ? at : null;
  } catch {
    // A private window or blocked site data. Not an error: see below for what
    // is done about being unable to count.
    return null;
  }
}

/**
 * Whether this page load has already asked for a reload.
 *
 * Module state, and its lifetime is the point: it dies with the document, which
 * is exactly the boundary being drawn. Without it the guard counts *calls*
 * rather than page loads, and an ordinary expiry is misreported. Six queries
 * are in flight on the library screen: four in `useLibrary` (the books, the
 * tags, the locations, the collections), the `useListBooks` inside
 * `useUnconfirmedCount`, which `Home.tsx` calls with no `enabled` gate, and the
 * auth config. Seven under proxy auth, where `useMe` is enabled too. So an
 * expiry resolves six opaque redirects in one batch: the first writes the
 * marker and reloads, and the rest then read a marker aged about zero
 * milliseconds, conclude they are looping, and put up a screen saying reloading
 * did not help while the reload is still in flight. The guard handles any
 * number of them; the number is here because it is what makes the batch real
 * rather than theoretical.
 */
let reloadRequested = false;

/** Record a reload. False means it was not recorded and cannot be counted. */
function recordReload(): boolean {
  try {
    sessionStorage.setItem(RELOAD_MARKER_KEY, String(Date.now()));
    return true;
  } catch {
    return false;
  }
}

/**
 * The session ended at the reverse proxy rather than in this app.
 *
 * Endpaper can sit behind a forward-auth portal on a different hostname. When
 * its cookie expires the proxy answers requests itself, and whether that answer
 * is a 401 or a redirect to the portal depends on the request's `Accept`
 * header: Authelia redirects anything that accepts `text/html`, which a browser
 * `fetch` with no `Accept` does, because it sends a wildcard. `customFetch` now
 * asks for `application/json`, so against that portal this path is not the
 * ordinary way a session ends any more. It is kept because the header is a
 * request this app makes and not a promise the proxy gives back: nginx's
 * `auth_request` and oauth2-proxy both redirect regardless of `Accept`.
 *
 * Under `redirect: "manual"` that redirect arrives as an `opaqueredirect`
 * response rather than being followed, so there is no status and no body to
 * read: only the fact of it. (An earlier version of this comment described
 * `fetch` following the redirect and rejecting with a bare `TypeError`. That
 * was true before `redirect: "manual"`, which was added in the same commit,
 * 4d9aa1e, tagged v0.2.0. The description of the behaviour it replaced was
 * still here at v0.5.0.)
 *
 * Sending the browser to `/login` would not help: that is this app's own login
 * route, and the proxy sits in front of it too. The only thing that resolves it
 * is a **top-level navigation**, which is the one request the browser will
 * follow across origins and render. Hence `reload` rather than a router push.
 *
 * **The reload is counted, and that is the point of the marker.** A reload that
 * comes back to the same expired session reloads again, and that is an endless
 * spinner with a refreshing page behind it: reported live, with two tabs open,
 * against a build whose service worker answered `/` from the precache so the
 * portal never saw the navigation at all. The two faults that produced it are
 * fixed; this exists so the next one degrades to a sentence somebody can act
 * on instead of to a loop.
 *
 * Not being able to record the marker is treated as "do not reload", not as
 * "reload blindly": an uncountable reload is exactly the loop this guards.
 */
function reauthenticateAtEdge(): void {
  clearSession();

  // The rest of a failing batch is the same event, not a new one: the
  // navigation is already in flight and has not had its chance yet.
  if (reloadRequested) return;

  const previous = lastReloadAt();
  const looping = previous !== null && Date.now() - previous < RELOAD_WINDOW_MS;
  if (looping || !recordReload()) {
    window.dispatchEvent(new Event(SESSION_ENDED_EVENT));
    return;
  }

  reloadRequested = true;
  window.location.reload();
}

/**
 * Did the request get redirected rather than answered?
 *
 * `opaqueredirect` only, and the narrowing is deliberate. It used to accept
 * `status === 0` as well, on the grounds that a false negative put the spinner
 * back; a false *positive* costs `clearSession()` plus a page reload, which is
 * the most destructive thing this client does, so the trade is not the one that
 * comment was written against.
 *
 * Under `redirect: "manual"` and the default request mode there is no other
 * resolved response with status 0. The spec gives an opaque-redirect filtered
 * response `type: "opaqueredirect"` and `status: 0` together; the only other
 * zero-status response is an opaque one, which needs `mode: "no-cors"`, and
 * nothing here sets it. A transport failure does not resolve at all, it rejects,
 * and is a `NetworkError` above.
 */
export function isRedirect(response: Response): boolean {
  return response.type === "opaqueredirect";
}

/**
 * Where a Lectern's own token travels beside a patron's, on every request
 * under `/api/patron/` from its screen: the server refuses a patron session
 * opened at a Lectern without it (`auth.LECTERN_HEADER`).
 */
const LECTERN_HEADER = "X-Lectern-Token";

/** The Lectern's token for a patron's request from its screen, else null. */
function lecternBeside(url: string): string | null {
  return isPatronRequest(url) && asLectern() ? lecternToken() : null;
}

/** The one token a request carries: the patron's under `/api/patron/`, else the Lectern's or the member's. */
function bearerFor(url: string): string | null {
  if (isPatronRequest(url)) return patronToken();
  return asLectern() ? lecternToken() : getToken();
}

/**
 * The headers every request through `customFetch` carries: the caller's own,
 * plus the session's token, a content type and what it accepts.
 */
function requestHeaders(url: string, options: RequestInit): Headers {
  const token = bearerFor(url);
  const isFormData = options.body instanceof FormData;

  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const lectern = lecternBeside(url);
  if (lectern) headers.set(LECTERN_HEADER, lectern);
  // Never set Content-Type for FormData: the browser has to set it itself so
  // it can include the multipart boundary. Setting it by hand produces a
  // request the server cannot parse.
  if (!isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  // `Accept`, and it is not decoration. A browser `fetch` sends `*/*` when
  // nothing sets it, and a forward-auth portal reads exactly that header to
  // decide whether an unauthenticated request gets a 401 or a 302 to its login
  // page: Authelia redirects anything that accepts `text/html`, which `*/*`
  // does. Measured against the deployment, same URL, same expired cookie:
  //
  //     Accept: application/json   ->  401
  //     Accept: */*                ->  302
  //     Accept: <absent>           ->  401
  //
  // The third row is the portal being consistent, not a third case to design
  // for: a browser `fetch` never sends no Accept at all, it sends `*/*`, which
  // is row two. It is in the table because the first measurement of it was
  // taken with curl, which sends `*/*` unless told otherwise, so the wildcard
  // was measured twice and one of the two was written down as "absent".
  //
  // A 401 is the answer this file can act on. The 302 is what the endless
  // spinner was built out of. Asking for JSON is also simply true of what this
  // function fetches: every one of those operations either declares a JSON
  // response or answers 204 with no body.
  //
  // **Of what this function fetches, and not of the whole schema**, which is a
  // wider claim than the header needs and is false: `GET /api/backup` declares
  // `application/zip` alone. The operations that send a file go through
  // `downloadFile` below, which sends its own `Accept`, and the covers are
  // loaded by the browser as images rather than through here.
  //
  // **So what would make this false is a caller, not a schema change**, and
  // the callers that would are already generated: `downloadBackup`,
  // `getCover` and `getLoginBackground` are each typed `Promise<Blob>` and
  // each would fetch a non JSON body through this function. Nothing calls
  // them. Calling one is the edit that breaks this paragraph, and it puts a
  // blob behind an `Accept` that asked for JSON.
  //
  // The blob fallback below exists for a proxy's own error page rather than
  // for an endpoint of ours.
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  return headers;
}

/** A successful response's body: nothing for a 204, JSON where it says so. */
async function readBody<T>(response: Response): Promise<T> {
  if (response.status === 204) return null as T;

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    // File downloads and the like: hand back the blob rather than failing to
    // parse it as JSON.
    return (await response.blob()) as T;
  }

  return (await response.json()) as T;
}

/**
 * The mutator Orval calls for every operation.
 *
 * Generic over the response type so the generated hooks stay fully typed.
 */
export const customFetch = async <T>(
  url: string,
  options: RequestInit = {},
): Promise<T> => {
  const headers = requestHeaders(url, options);

  // `redirect: "manual"` is what makes an edge sign-out detectable. Following
  // it instead, which is the default, turns the proxy's 302 into an opaque
  // cross-origin failure with no status attached. See `reauthenticateAtEdge`.
  //
  // The cost is that a genuine same-origin redirect is no longer followed
  // either. Nothing here relies on one: the generated client requests the
  // exact paths FastAPI declares, so the trailing-slash redirect never fires.
  const response = await request(url, {
    ...options,
    headers,
    redirect: "manual",
  });

  if (isRedirect(response)) {
    reauthenticateAtEdge();
    throw new ApiError("Your session has expired. Please sign in again.", 401);
  }

  if (response.status === 401 && isPatronRequest(url)) {
    throw await patronRefused(url, response);
  }

  // A 401 from a credential endpoint is a rejected sign-in attempt, so it
  // falls through to the ordinary error path below and keeps the server's
  // message.
  if (response.status === 401 && !isCredentialRequest(url)) {
    if (asLectern()) endLecternPass();
    else endSession();
    // Throw rather than resolve: returning undefined here would have every
    // caller render with missing data instead of showing an error.
    throw new ApiError("Your session has expired. Please sign in again.", 401);
  }

  if (!response.ok) throw await refusal(response);

  return readBody<T>(response);
};

/** A refused response as the error a caller reads. */
async function refusal(response: Response): Promise<ApiError> {
  const detail = await errorDetail(response);
  return new ApiError(
    detail.message,
    response.status,
    detail.bookId,
    detail.code,
    detail.count,
    retryAfterSeconds(response),
    detail.refusals,
    detail.counts,
  );
}

/**
 * `Retry-After` in whole seconds, or undefined. Only the seconds form is
 * read: `ratelimit.py` sends nothing else, and a proxy's HTTP date would be
 * read against a client clock that need not agree with it.
 */
function retryAfterSeconds(response: Response): number | undefined {
  const header = response.headers.get("retry-after")?.trim() ?? "";
  return /^\d+$/.test(header) ? Number(header) : undefined;
}

/**
 * What a download is willing to receive, and deliberately not a wildcard.
 *
 * `customFetch`'s plain `Accept: application/json` would be a lie here, and a
 * wildcard would put this request back on the wrong side of the portal's
 * content negotiation, which is the whole reason any of these requests carry
 * an `Accept` at all.
 *
 * **The list is pinned against the committed schema rather than maintained by
 * hand.** `tests/api/mutator.test.ts` derives the download operations from the
 * document, as those whose 200 declares a `Content-Disposition`, and requires
 * every media type they declare to be here. The hand maintained version said
 * "the ones this app actually downloads" and named `application/json` as an
 * export format, which does not exist, and `application/octet-stream`, which
 * nothing in this app sends, while omitting `text/plain` and
 * `application/marcxml+xml`, which are two of the three arms of the export.
 * Latent rather than broken, because the server performs no content
 * negotiation on these routes, and wrong in exactly the way the schema was
 * wrong about the same four operations.
 *
 * `application/json` stays, and is the one entry the schema does not supply: it
 * is the error body FastAPI sends when a download is refused.
 *
 * **`text/html` is the one declared type left out**, though the HTML export is
 * sent as it. Accepting it is what makes Authelia redirect rather than answer
 * 401, so it would undo this list's reason for existing; the server negotiates
 * nothing here, so the page arrives anyway.
 */
const DOWNLOAD_ACCEPT =
  "text/csv, text/plain, application/marcxml+xml, application/zip, application/pdf, application/epub+zip, application/vnd.readium.lcp.license.v1.0+json, application/json";

/**
 * Fetch a file and hand it to the browser as a download.
 *
 * Not expressible through a generated hook: a plain `<a href>` cannot carry
 * the Authorization header, and the filename comes from a response header that
 * `customFetch` discards along with the rest of the envelope. It lives here
 * rather than in a page because this file is the API boundary: nothing
 * outside it should be calling `fetch`.
 *
 * `body`, when given, is sent as JSON in a POST: the label sheets are asked
 * for by a list of ids, which a query string does not bound.
 */
export async function downloadFile(
  url: string,
  fallbackName = "export",
  body?: unknown,
): Promise<void> {
  const file = await fetchFile(url, fallbackName, body);
  save(URL.createObjectURL(file.blob), file.name);
}

/**
 * Hand text made in the browser to it as a download, such as a table as CSV.
 * Here beside `downloadFile` because this file alone makes a blob URL (the
 * house rule on blob URLs says why).
 */
export function saveText(text: string, filename: string, type: string): void {
  save(URL.createObjectURL(new Blob([text], { type })), filename);
}

/** Hand an object URL to the browser as a download, then release it. */
function save(objectUrl: string, filename: string): void {
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(objectUrl);
}

/** A file's bytes and the name the server gave it, or the refusal it sent. */
async function fetchFile(
  url: string,
  fallbackName: string,
  body: unknown,
): Promise<{ blob: Blob; name: string }> {
  const token = getToken();
  const headers = new Headers({ Accept: DOWNLOAD_ACCEPT });
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const init: RequestInit = { headers, redirect: "manual" };
  if (body !== undefined) {
    headers.set("Content-Type", "application/json");
    init.method = "POST";
    init.body = JSON.stringify(body);
  }
  const response = await request(url, init);

  // Same edge sign-out as in `customFetch`. Without this an expired portal
  // session saves the proxy's redirect page to disk under the export's name.
  if (isRedirect(response)) {
    reauthenticateAtEdge();
    throw new ApiError("Your session has expired. Please sign in again.", 401);
  }

  if (response.status === 401) {
    endSession();
    throw new ApiError("Your session has expired. Please sign in again.", 401);
  }
  if (!response.ok) throw await refusal(response);

  return {
    blob: await response.blob(),
    name: savedName(response, fallbackName),
  };
}

/** The name a download is saved under: the server's, or the caller's fallback. */
function savedName(response: Response, fallbackName: string): string {
  const disposition = response.headers.get("content-disposition") ?? "";
  return /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
}

export default customFetch;
