/**
 * What happens when a chunk of the application will not load.
 *
 * Every page but the first screens, and the barcode reader, arrive through an
 * `import()`. A build wraps each one in Vite's preload helper, which fires
 * `vite:preloadError` on `window` when the import fails and then rethrows to
 * the caller. Two causes matter here:
 *
 * * **A tab open across a deploy.** `cleanupOutdatedCaches` drops the old
 *   build's precache and the server now answers its chunk names with a 404,
 *   so the first screen the tab had not opened yet will never load. A reload
 *   fetches the current build, which is the whole fix.
 * * **No connection**, for a chunk the service worker had not cached yet. A
 *   reload does not help, so it is done once and then the screen says so.
 *
 * **The listener only marks; the page boundary is what reloads.** A reload is
 * harmless only where the code that failed never drew: a screen whose chunk
 * failed is not up, and leaving the old screen discards its state anyway. An
 * `import()` inside a drawn page is not that case. The scanner, the printed
 * number reader and code behind several scan and settings handlers load on
 * demand under a form somebody is filling in, and each fails through its own
 * catch, so a reload from here would throw that form away.
 */

/** Vite's own name for the event, and the error rides on it as `payload`. */
const PRELOAD_ERROR = "vite:preloadError";

/**
 * When the last automatic reload for a chunk happened, per tab.
 *
 * Its own key rather than `endpaper.edge-reload`: a reload for an expired
 * session says nothing about whether a reload fixes a missing chunk.
 */
const RELOAD_MARKER_KEY = "endpaper.chunk-reload";

/**
 * How recently a reload has to have happened for the next failure to count as
 * the same one. Long enough to cover a reload, a boot and a first navigation.
 *
 * **It assumes a boot is quicker than this.** On a link slow enough that a
 * reload, a boot and the failing chunk take longer, every boot finds the
 * marker stale and reloads again.
 */
const RELOAD_WINDOW_MS = 30_000;

/** The errors a failed chunk load threw, so a boundary can tell them apart. */
const chunkFailures = new WeakSet<object>();

/** Did this error come from a chunk that would not load? */
export function isChunkFailure(error: unknown): boolean {
  return (
    typeof error === "object" && error !== null && chunkFailures.has(error)
  );
}

/**
 * Remember each error a failed chunk load rejects with. Returns the
 * unsubscribe.
 *
 * The event is not cancelled, so the import still rejects and the error still
 * reaches whoever awaited it: a page's boundary for a screen, or the caller's
 * own catch for an import inside a page.
 *
 * The listener is one function, so a target watched twice holds it once and
 * either unsubscribe removes it.
 */
export function watchChunkLoads(target: EventTarget): () => void {
  target.addEventListener(PRELOAD_ERROR, markFailure);
  return () => target.removeEventListener(PRELOAD_ERROR, markFailure);
}

/** Remember the error one `vite:preloadError` carries. */
function markFailure(event: Event): void {
  const error = (event as Event & { payload?: unknown }).payload;
  if (typeof error === "object" && error !== null) chunkFailures.add(error);
}

/**
 * Reload the document, unless a reload for a chunk happened inside the window.
 *
 * Called by the page boundary for a screen whose chunk failed. **Not being
 * able to record the marker means no reload**, as for the edge sign out in
 * `api/mutator.ts`: an uncountable reload is the loop this guards. A second
 * failure in the same page load finds the marker it just wrote and reloads
 * nothing more.
 */
export function reloadOnce(): void {
  if (mayReload()) window.location.reload();
}

/** Record a reload unless one happened inside the window; false if storage refuses. */
function mayReload(): boolean {
  try {
    const previous = Number(sessionStorage.getItem(RELOAD_MARKER_KEY) ?? NaN);
    if (Number.isFinite(previous) && Date.now() - previous < RELOAD_WINDOW_MS) {
      return false;
    }
    sessionStorage.setItem(RELOAD_MARKER_KEY, String(Date.now()));
    return true;
  } catch {
    return false;
  }
}
