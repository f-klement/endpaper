/** Tests for src/api/mutator.ts: the single fetch every endpoint goes through. */

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  NetworkError,
  clearPatronToken,
  clearSession,
  customFetch,
  downloadFile,
  getToken,
  onLecternPassEnded,
  patronToken,
  setLecternToken,
  setPatronToken,
  setSession,
} from "../../src/api/mutator";
import { committedSchema, responseOf } from "../committedSchema";
import { makeUser, resetIds } from "../factories";
import { whileStorageRefuses } from "../storageRefusal";
import { mockApi } from "../utils";

beforeEach(() => {
  resetIds();
  // jsdom refuses real navigation, so location is replaced wholesale.
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { href: "/", pathname: "/" },
  });
});

describe("session storage", () => {
  it("starts empty", () => {
    expect(getToken()).toBeNull();
  });

  it("round-trips a session", () => {
    const user = makeUser();
    setSession("abc123", user);
    expect(getToken()).toBe("abc123");
    expect(JSON.parse(localStorage.getItem("user")!)).toEqual(user);
  });

  it("clears both keys", () => {
    setSession("abc123", makeUser());
    clearSession();
    expect(localStorage.getItem("token")).toBeNull();
    expect(localStorage.getItem("user")).toBeNull();
  });
});

describe("request headers", () => {
  it("omits Authorization when signed out", async () => {
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books");
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Authorization")).toBeNull();
  });

  it("attaches the bearer token when signed in", async () => {
    localStorage.setItem("token", "abc123");
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books");
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer abc123");
  });

  it("asks without a token when storage refuses to answer", async () => {
    // A token is stored, so a request with none can only come from the
    // refusal. Behind the portal no token is needed, so the page still draws.
    localStorage.setItem("token", "abc123");
    const api = mockApi().on("/api/books", { body: [] });
    await whileStorageRefuses("getItem", () => customFetch("/api/books"));
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Authorization")).toBeNull();
  });

  it("sends JSON content type by default", async () => {
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books");
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("leaves Content-Type unset for FormData", async () => {
    // The browser must set it itself to include the multipart boundary;
    // setting it by hand produces a request the server cannot parse.
    const api = mockApi().on("/api/books", { body: {} });
    const form = new FormData();
    form.append("file", new File(["x"], "cover.png"));
    await customFetch("/api/books", { method: "POST", body: form });
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Content-Type")).toBeNull();
  });

  it("still sends the token with FormData", async () => {
    localStorage.setItem("token", "abc123");
    const api = mockApi().on("/api/books", { body: {} });
    const form = new FormData();
    await customFetch("/api/books", { method: "POST", body: form });
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer abc123");
  });

  it("asks for JSON, which is what the portal negotiates on", async () => {
    // Not decoration. A forward-auth portal decides between answering 401 and
    // redirecting to its own login page on this header alone: Authelia
    // redirects anything that accepts text/html, and a browser fetch with no
    // Accept sends a wildcard, which does. Measured against the live
    // deployment, same URL and same expired cookie: application/json got 401
    // and a wildcard got 302. That 302 is the first half of the endless-spinner
    // loop. There is no third case to test: a browser never sends no Accept at
    // all.
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books");
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Accept")).toBe("application/json");
  });

  it("keeps a caller's own Content-Type", async () => {
    const api = mockApi().on("/api/books", { body: {} });
    await customFetch("/api/books", {
      method: "POST",
      headers: { "Content-Type": "text/plain" },
      body: "Dune",
    });
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Content-Type")).toBe("text/plain");
  });

  it("lets a caller override Accept", async () => {
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books", { headers: { Accept: "text/plain" } });
    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Accept")).toBe("text/plain");
  });
});

describe("responses", () => {
  it("returns the parsed body", async () => {
    mockApi().on("/api/books", { body: { title: "Dune" } });
    await expect(customFetch("/api/books")).resolves.toEqual({ title: "Dune" });
  });

  it("returns null for 204", async () => {
    mockApi().on("/api/books/1", { status: 204 });
    await expect(
      customFetch("/api/books/1", { method: "DELETE" }),
    ).resolves.toBeNull();
  });

  it("returns a blob for a non-JSON body", async () => {
    mockApi().on("/api/books/export", {
      body: "Title,Author",
      headers: { "content-type": "text/csv" },
    });
    await expect(customFetch("/api/books/export")).resolves.toBeInstanceOf(
      Blob,
    );
  });

  it("returns a blob for a body that names no type", async () => {
    // Read as JSON, a body with no content-type would throw on the parse
    // rather than reach the caller.
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          type: "basic",
          headers: new Headers(),
          json: () => Promise.reject(new SyntaxError("not JSON")),
          blob: () => Promise.resolve(new Blob(["Title,Author"])),
        } as unknown as Response),
      ),
    );
    await expect(customFetch("/api/books/export")).resolves.toBeInstanceOf(
      Blob,
    );
  });
});

describe("errors", () => {
  it("carries a 429's Retry-After in seconds", async () => {
    mockApi().on("/api/labels/plan", {
      status: 429,
      body: { detail: "Too many attempts. Please wait and try again." },
      headers: { "retry-after": "42" },
    });
    await expect(customFetch("/api/labels/plan")).rejects.toMatchObject({
      status: 429,
      retryAfter: 42,
    });
  });

  it("throws ApiError carrying the status", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: { detail: "Already exists" },
    });
    await expect(customFetch("/api/books")).rejects.toThrow(ApiError);
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      status: 409,
    });
  });

  it("uses FastAPI's string detail", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: { detail: "Already exists" },
    });
    await expect(customFetch("/api/books")).rejects.toThrow("Already exists");
  });

  it("flattens a 422 detail array into one message", async () => {
    mockApi().on("/api/books", {
      status: 422,
      body: {
        detail: [
          { loc: ["body", "title"], msg: "Field required" },
          { loc: ["body", "year"], msg: "Input should be a valid integer" },
        ],
      },
    });
    await expect(customFetch("/api/books")).rejects.toThrow(
      "Field required, Input should be a valid integer",
    );
  });

  it("falls back to status text when every 422 message is blank", async () => {
    // The schema's 422 body as the page property drew it: a `msg` that is
    // only whitespace, which the alert showed as nothing but its button. The
    // second shows nothing either and is not whitespace to `trim()`.
    mockApi().on("/api/books", {
      status: 422,
      body: {
        detail: [
          { loc: [], msg: "\t", type: "" },
          { loc: [], msg: "\u200b\u00ad", type: "" },
        ],
      },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      message: "Status 422",
    });
  });

  it("leaves the message empty when the status line says nothing either", async () => {
    // HTTP/2 carries no reason phrase. An empty message is what lets the
    // page's own fallback name the failure, in the reader's language.
    mockApi().on("/api/books", {
      status: 422,
      statusText: "",
      body: { detail: [{ loc: [], msg: " ", type: "" }] },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      message: "",
      status: 422,
    });
  });

  it("keeps the book a blank duplicate message names", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: { detail: { message: "\u200b", book_id: 7 } },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      message: "Status 409",
      bookId: 7,
    });
  });

  it("keeps the code saying which refusal an object detail is", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: { detail: { message: "Too many files.", code: "file_ceiling" } },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      message: "Too many files.",
      code: "file_ceiling",
    });
  });

  it("keeps the count an object detail carries beside its code", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: { detail: { message: "In use.", code: "scheme_in_use", count: 2 } },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      code: "scheme_in_use",
      count: 2,
    });
  });

  it("drops a count that is not a whole number", async () => {
    mockApi().on("/api/books", {
      status: 409,
      body: {
        detail: { message: "In use.", code: "scheme_in_use", count: "2" },
      },
    });
    await expect(customFetch("/api/books")).rejects.toMatchObject({
      count: undefined,
    });
  });

  it("keeps each refused field's code an object detail names", async () => {
    mockApi().on("/api/mail-texts/en/verify", {
      status: 400,
      body: {
        detail: {
          message: "Some texts cannot be sent as written.",
          refusals: { "verify.body": "missing_placeholder" },
        },
      },
    });
    await expect(
      customFetch("/api/mail-texts/en/verify"),
    ).rejects.toMatchObject({
      refusals: { "verify.body": "missing_placeholder" },
    });
  });

  it("drops a refusals map holding anything but codes", async () => {
    mockApi().on("/api/mail-texts/en/verify", {
      status: 400,
      body: { detail: { message: "No.", refusals: { "verify.body": 3 } } },
    });
    await expect(
      customFetch("/api/mail-texts/en/verify"),
    ).rejects.toMatchObject({ refusals: undefined });
  });

  it("keeps each part of a count an object detail carries", async () => {
    mockApi().on("/api/settings", {
      status: 409,
      body: {
        detail: {
          message: "Confirm.",
          code: "lifecycle_unconfirmed",
          count: 3,
          counts: { lock: 1, anonymise: 0, delete: 2 },
        },
      },
    });
    await expect(customFetch("/api/settings")).rejects.toMatchObject({
      count: 3,
      counts: { lock: 1, anonymise: 0, delete: 2 },
    });
  });

  it("drops a counts map holding anything but whole numbers", async () => {
    mockApi().on("/api/settings", {
      status: 409,
      body: { detail: { message: "No.", counts: { lock: "1" } } },
    });
    await expect(customFetch("/api/settings")).rejects.toMatchObject({
      counts: undefined,
    });
  });

  it("falls back to status text when the body is not JSON", async () => {
    // What a reverse proxy's own error page looks like from here.
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: false,
          status: 502,
          statusText: "Bad Gateway",
          headers: new Headers(),
          json: () => Promise.reject(new SyntaxError("Unexpected token <")),
        } as unknown as Response),
      ),
    );
    await expect(customFetch("/api/books")).rejects.toThrow("Bad Gateway");
  });
});

describe("a request that never got an answer", () => {
  /** A rejected fetch: no status, no body, nothing reached the origin. */
  function unreachable() {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))),
    );
  }

  it("is a NetworkError rather than the browser's TypeError", async () => {
    // Classified here because this is the only place that can tell a
    // rejection from a response. Downstream it would be a guess from the text
    // of a string the browser vendor chooses.
    unreachable();
    await expect(customFetch("/api/books")).rejects.toBeInstanceOf(
      NetworkError,
    );
  });

  it("keeps the original for the console", async () => {
    unreachable();
    const error = await customFetch("/api/books").catch((e: unknown) => e);
    expect((error as NetworkError).cause).toBeInstanceOf(TypeError);
  });

  it("is not an ApiError, which carries a status and a server message", async () => {
    unreachable();
    const error = await customFetch("/api/books").catch((e: unknown) => e);
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it("does not end the session", async () => {
    // Nothing was said about this session. Signing somebody out because their
    // train went into a tunnel would be worse than the failure.
    setSession("abc123", makeUser());
    unreachable();
    await customFetch("/api/books").catch(() => undefined);
    expect(getToken()).toBe("abc123");
  });

  it("covers downloads too", async () => {
    unreachable();
    await expect(downloadFile("/api/books/export")).rejects.toBeInstanceOf(
      NetworkError,
    );
  });
});

/**
 * A fresh copy of the module, standing in for a fresh document.
 *
 * `mutator.ts` remembers whether this page load has already asked for a reload,
 * in module state, deliberately: its lifetime is meant to be the document's. A
 * test that wants its own page load therefore has to have its own module, and
 * re-importing is the only thing that is one. Without this, the first test to
 * trigger a reload silences every later one in the file.
 */
async function freshPageLoad() {
  vi.resetModules();
  return await import("../../src/api/mutator");
}

describe("an edge sign-out", () => {
  // The reverse proxy in front of this app answers an expired session with a
  // 302 to a login portal on another hostname, XHR requests included. Followed,
  // that 302 becomes an opaque cross-origin failure with no status to read, so
  // the 401 path below never runs: nothing redirects, React Query retries, and
  // the screen spins forever. This is that bug, pinned.

  beforeEach(() => {
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { href: "/", pathname: "/", reload: vi.fn<Location["reload"]>() },
    });
  });

  it("treats an opaque redirect as an expired session", async () => {
    const mutator = await freshPageLoad();
    mockApi().on("/api/books", { status: 0, type: "opaqueredirect" });
    await expect(mutator.customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );
  });

  it("requests the redirect rather than following it", async () => {
    // Following it is what loses the status. Nothing else can detect this.
    const mutator = await freshPageLoad();
    const api = mockApi().on("/api/books", { body: [] });
    await mutator.customFetch("/api/books");
    expect(api.fetch.mock.calls[0]![1].redirect).toBe("manual");
  });

  it("reloads rather than pushing to the login route", async () => {
    // /login is this app's own route and the proxy sits in front of it too, so
    // a router push would be redirected again. Only a top-level navigation is
    // followed across origins.
    const mutator = await freshPageLoad();
    mockApi().on("/api/books", { status: 0, type: "opaqueredirect" });
    await expect(mutator.customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );
    expect(window.location.reload).toHaveBeenCalled();
  });

  it("clears the stored session on the way out", async () => {
    const mutator = await freshPageLoad();
    mutator.setSession("stale", makeUser());
    mockApi().on("/api/books", { status: 0, type: "opaqueredirect" });
    await expect(mutator.customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );
    expect(localStorage.getItem("token")).toBeNull();
  });

  it("does not save the portal's page as a download", async () => {
    // Otherwise an expired session writes the proxy's redirect page to disk
    // under the export's filename.
    const mutator = await freshPageLoad();
    mockApi().on("/api/books/export", { status: 0, type: "opaqueredirect" });
    await expect(mutator.downloadFile("/api/books/export")).rejects.toThrow(
      "session has expired",
    );
  });

  it("leaves a zero status that is not an opaque redirect alone", async () => {
    // The narrowing, pinned. `status === 0` used to be accepted as a redirect
    // too, on the grounds that a missed one put the spinner back. The cost of
    // a false positive is not a wrong message: it is clearSession() plus a
    // page reload, which is the most destructive thing this client does.
    const mutator = await freshPageLoad();
    mutator.setSession("still-valid", makeUser());
    mockApi().on("/api/books", { status: 0 });

    await expect(mutator.customFetch("/api/books")).rejects.toBeInstanceOf(
      mutator.ApiError,
    );

    expect(mutator.getToken()).toBe("still-valid");
    expect(window.location.reload).not.toHaveBeenCalled();
  });
});

describe("the reload an edge sign-out triggers is counted", () => {
  // An unguarded reload is a loop waiting for its next trigger, and this one
  // had one: the reloaded page was answered from the service worker's
  // precache, so it booted looking signed in, made a request, was redirected,
  // and reloaded again. Reported live as a page that never stopped
  // refreshing behind a spinner.
  //
  // Two scenarios with two different right answers, and conflating them was a
  // bug of its own: several requests failing together in ONE page load is one
  // sign-out and gets one reload, while a marker left by a PREVIOUS page load
  // means the reload has already been tried and gets the dead-end screen.

  /** The key `mutator.ts` records the reload under, per tab. */
  const MARKER = "endpaper.edge-reload";

  beforeEach(() => {
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { href: "/", pathname: "/", reload: vi.fn<Location["reload"]>() },
    });
  });

  /** Answer one request the way an expired portal session does. */
  async function expiredAtTheEdge(fetcher: typeof customFetch): Promise<void> {
    mockApi().on("/api/books", { status: 0, type: "opaqueredirect" });
    await expect(fetcher("/api/books")).rejects.toThrow("session has expired");
  }

  it("reloads the first time", async () => {
    const mutator = await freshPageLoad();
    await expiredAtTheEdge(mutator.customFetch);
    expect(window.location.reload).toHaveBeenCalledTimes(1);
    expect(sessionStorage.getItem(MARKER)).not.toBeNull();
  });

  it("reloads once for a whole batch of requests failing together", async () => {
    // The library screen has six requests in flight, so an expiry resolves six
    // opaque redirects in one batch. Counting calls rather than page loads made
    // the other five believe they were looping.
    const mutator = await freshPageLoad();
    const ended = vi.fn<() => void>();
    const stop = mutator.onSessionEnded(ended);

    for (let n = 0; n < 5; n += 1) await expiredAtTheEdge(mutator.customFetch);

    stop();
    expect(window.location.reload).toHaveBeenCalledTimes(1);
    // And says nothing about having tried, because it has not tried yet.
    expect(ended).not.toHaveBeenCalled();
  });

  it("says so rather than reloading again, when a previous page load did", async () => {
    // The marker is what survives the reload, so a marker plus a fresh module
    // is exactly the state a reloaded tab boots into.
    sessionStorage.setItem(MARKER, String(Date.now() - 1000));
    const mutator = await freshPageLoad();
    const ended = vi.fn<() => void>();
    const stop = mutator.onSessionEnded(ended);

    await expiredAtTheEdge(mutator.customFetch);

    stop();
    expect(window.location.reload).not.toHaveBeenCalled();
    expect(ended).toHaveBeenCalledTimes(1);
  });

  it("reloads again once the reload is old enough to be unrelated", async () => {
    // A session that expires an hour later is not the loop, and reloading is
    // still the right answer to it.
    sessionStorage.setItem(MARKER, String(Date.now() - 60 * 60 * 1000));
    const mutator = await freshPageLoad();
    await expiredAtTheEdge(mutator.customFetch);
    expect(window.location.reload).toHaveBeenCalledTimes(1);
  });

  it("does not reload when it cannot record that it did", async () => {
    // A private window, or site data blocked. A reload nothing can count is
    // exactly the unbounded loop this guard exists for, so the dead-end screen
    // is the safe answer rather than the fallback.
    const mutator = await freshPageLoad();
    const ended = vi.fn<() => void>();
    const stop = mutator.onSessionEnded(ended);
    const setItem = vi
      .spyOn(window.sessionStorage, "setItem")
      .mockImplementation(() => {
        throw new DOMException("QuotaExceededError");
      });

    await expiredAtTheEdge(mutator.customFetch);

    // **Restored here rather than left to `vi.restoreAllMocks()`.** The spy
    // sits on the storage instance, which every file in the worker shares under
    // `isolate: false`, and the suite wide restore cannot take it off: why is
    // at `storageLeftBroken` in `tests/setup.ts`. `mockRestore()` resets it to
    // call through, which is what puts storage right. Measured: left throwing,
    // it makes every later `recordReload()` fail, so the next file expecting a
    // reload never gets one. That failed four tests in `tests/app/App.test.tsx`
    // whenever the shuffle put this file first.
    setItem.mockRestore();
    stop();
    expect(window.location.reload).not.toHaveBeenCalled();
    expect(ended).toHaveBeenCalledTimes(1);
  });

  it("still says so when storage refuses to give up the session", async () => {
    // A browser blocking site data refuses every storage call, the session's
    // removal included. Clearing the session is the first step on the way
    // out, so a throw there skips the step the arm above checks and hands the reader the raw
    // storage error instead.
    const mutator = await freshPageLoad();
    const ended = vi.fn<() => void>();
    const stop = mutator.onSessionEnded(ended);
    const setItem = vi
      .spyOn(window.sessionStorage, "setItem")
      .mockImplementation(() => {
        throw new DOMException("QuotaExceededError");
      });

    try {
      await whileStorageRefuses("removeItem", () =>
        expiredAtTheEdge(mutator.customFetch),
      );
    } finally {
      // Put back by hand, for the reason the arm above gives.
      setItem.mockRestore();
      stop();
    }

    expect(window.location.reload).not.toHaveBeenCalled();
    expect(ended).toHaveBeenCalledTimes(1);
  });
});

describe("401 handling", () => {
  it("clears the stored session", async () => {
    setSession("expired", makeUser());
    mockApi().on("/api/books", {
      status: 401,
      body: { detail: "Not authenticated" },
    });

    await expect(customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );

    expect(localStorage.getItem("token")).toBeNull();
    expect(localStorage.getItem("user")).toBeNull();
  });

  it("redirects to the login page", async () => {
    mockApi().on("/api/books", { status: 401, body: {} });
    await expect(customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );
    expect(window.location.href).toBe("/login");
  });

  it("does not redirect when already on the login page", async () => {
    // Otherwise a failed sign-in attempt reloads the page out from under the
    // form, discarding what was typed.
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { href: "/login", pathname: "/login" },
    });
    mockApi().on("/auth/login", { status: 401, body: { detail: "Incorrect" } });

    await expect(
      customFetch("/auth/login", { method: "POST" }),
    ).rejects.toThrow("Incorrect");

    expect(window.location.href).toBe("/login");
  });

  it("rejects rather than resolving undefined", async () => {
    // Regression: returning undefined here had every caller render with
    // missing data instead of showing an error.
    mockApi().on("/api/books", { status: 401, body: {} });
    await expect(customFetch("/api/books")).rejects.toThrow(
      "session has expired",
    );
  });

  describe("a 401 from a credential endpoint is not an expired session", () => {
    // Regression: a mistyped password came back 401 and was handled as an
    // expired session: the stored session was cleared and the server's
    // "Incorrect username or password" was replaced with "Your session has
    // expired", which is wrong and, for someone not signed in at all,
    // nonsense.

    it("keeps the server's message on a rejected login", async () => {
      mockApi().on("/auth/login", {
        status: 401,
        body: { detail: "Incorrect username or password" },
      });
      await expect(
        customFetch("/auth/login", { method: "POST" }),
      ).rejects.toThrow("Incorrect username or password");
    });

    it("does not clear an existing session on a rejected login", async () => {
      // Someone signed in as one member, trying to switch to another and
      // mistyping, should not be signed out of the account they had.
      setSession("still-valid", makeUser());
      mockApi().on("/auth/login", {
        status: 401,
        body: { detail: "Incorrect" },
      });

      await expect(
        customFetch("/auth/login", { method: "POST" }),
      ).rejects.toThrow("Incorrect");

      expect(getToken()).toBe("still-valid");
    });

    it("keeps the server's message on a rejected registration", async () => {
      mockApi().on("/auth/register", {
        status: 401,
        body: { detail: "Registration is disabled" },
      });
      await expect(
        customFetch("/auth/register", { method: "POST" }),
      ).rejects.toThrow("Registration is disabled");
    });

    it("keeps the admin signed in when a switch password is wrong", async () => {
      // The sharpest of the three: the caller is signed in, so treating this
      // 401 as an expired session signs an admin out of their own account for
      // mistyping a test account's password, having changed nothing.
      setSession("still-valid", makeUser());
      mockApi().on("/auth/switch", {
        status: 401,
        body: { detail: "Incorrect password for that account" },
      });

      await expect(
        customFetch("/auth/switch", { method: "POST" }),
      ).rejects.toThrow("Incorrect password for that account");

      expect(getToken()).toBe("still-valid");
    });

    it("still ends the session on a 401 from any other endpoint", async () => {
      setSession("expired", makeUser());
      mockApi().on("/api/books", { status: 401, body: {} });

      await expect(customFetch("/api/books")).rejects.toThrow(
        "session has expired",
      );

      expect(getToken()).toBeNull();
    });
  });
});

/**
 * Read against the committed schema rather than a list kept here.
 *
 * **The population is a property of the operation, not a list of route
 * names**: a download is a response that declares a `Content-Disposition`,
 * which is what makes a browser save it rather than render it. The cover
 * routes send image bytes into an `<img>`, declare no disposition, and are
 * correctly outside this set; a route added later that does declare one is
 * inside it without anybody remembering this file.
 *
 * **What this does not see, so nobody reads it as more**: an operation that
 * sends an attachment and declares neither the header nor the type is
 * invisible here. `backend/tests/test_declared_media_types.py` is the arm on
 * that side, and it refuses a body-carrying route that declares nothing.
 */
function declaredDownloadTypes(): string[] {
  const types = new Set<string>();
  for (const [path, operations] of Object.entries(committedSchema().paths)) {
    for (const [method, operation] of Object.entries(operations)) {
      for (const status of Object.keys(operation.responses)) {
        // A response declared by reference is followed, so its header is
        // seen rather than the operation silently left out.
        const { response } = responseOf({ path, method, operation }, status)!;
        if (!response.headers?.["Content-Disposition"]) continue;
        for (const type of Object.keys(response.content ?? {})) types.add(type);
      }
    }
  }
  return [...types].sort();
}

function onPath(pathname: string) {
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { href: pathname, pathname },
  });
}

function sentToken(api: ReturnType<typeof mockApi>): string | null {
  const headers = api.fetch.mock.calls[0]![1].headers as Headers;
  return headers.get("Authorization");
}

describe("the Lectern's token", () => {
  // The join first: it drops a session already held, so a staff token here
  // is one signed in after it.
  beforeEach(() => {
    setLecternToken("lectern");
    localStorage.setItem("token", "staff");
  });

  it("joining as a Lectern drops a session held in this browser", () => {
    setSession("admin", makeUser({ username: "root", is_admin: true }));
    setLecternToken("lectern");
    expect(getToken()).toBeNull();
    expect(localStorage.getItem("user")).toBeNull();
    expect(localStorage.getItem("endpaper.lectern-token")).toBe("lectern");
  });

  it("is sent under /visit and the session's token is not", async () => {
    onPath("/visit");
    const api = mockApi().on("/api/visit/books", { body: [] });
    await customFetch("/api/visit/books");
    expect(sentToken(api)).toBe("Bearer lectern");
  });

  it("is not sent outside /visit, where the session's token is", async () => {
    onPath("/visitors");
    const api = mockApi().on("/api/books", { body: [] });
    await customFetch("/api/books");
    expect(sentToken(api)).toBe("Bearer staff");
  });

  it("is dropped by a 401 under /visit, which ends the pass and not the session", async () => {
    onPath("/visit");
    const ended = vi.fn<() => void>();
    const unsubscribe = onLecternPassEnded(ended);
    mockApi().on("/api/visit/books", { status: 401, body: {} });
    try {
      await expect(customFetch("/api/visit/books")).rejects.toThrow(ApiError);
    } finally {
      unsubscribe();
    }
    expect(localStorage.getItem("endpaper.lectern-token")).toBeNull();
    expect(ended).toHaveBeenCalledOnce();
    expect(getToken()).toBe("staff");
    expect(window.location.href).toBe("/visit");
  });
});

describe("downloadFile", () => {
  const objectUrl = "blob:mock-url";

  beforeEach(() => {
    URL.createObjectURL = vi.fn<typeof URL.createObjectURL>(() => objectUrl);
    URL.revokeObjectURL = vi.fn<(url: string) => void>();
  });

  async function sentAcceptHeader(): Promise<string> {
    const api = mockApi().on("/api/books/export", { body: "Title,Author" });
    await downloadFile("/api/books/export");
    return (api.fetch.mock.calls[0]![1].headers as Headers).get("Accept")!;
  }

  it("has downloads in the schema to be about", () => {
    // The vacuity arm. The rule below passes over an empty set, and the set
    // goes empty the day a regeneration drops the header declaration, which is
    // the same edit that would make the rule stop mattering without saying so.
    expect(declaredDownloadTypes().length).toBeGreaterThan(1);
  });

  it("asks for every type a download is declared to be but a page", async () => {
    // `text/html`, which the HTML export is declared as, is the one left out:
    // asking for it puts the request on the portal's redirecting side, which
    // the arm below refuses. The export still arrives, because the server
    // negotiates nothing on these routes.
    const accept = await sentAcceptHeader();
    const asked = declaredDownloadTypes().filter(
      (type) => type !== "text/html",
    );
    for (const type of asked) expect(accept).toContain(type);
  });

  it("asks for the error body as well, which no operation declares", async () => {
    // The one entry the schema cannot supply: a refused download answers JSON,
    // and `errorDetail` reads it to put the server's own sentence in front of
    // the reader.
    expect(await sentAcceptHeader()).toContain("application/json");
  });

  it("is neither a wildcard nor a document type", async () => {
    // The two mistakes available here. A wildcard puts the request back on the
    // redirecting side of the portal's content negotiation; `text/html` is what
    // that redirect would be.
    const accept = await sentAcceptHeader();
    expect(accept).not.toContain("text/html");
    expect(accept).not.toContain("*/*");
  });

  /** Capture the synthetic anchor the download clicks. */
  function captureAnchor(): HTMLAnchorElement[] {
    const created: HTMLAnchorElement[] = [];
    const realCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation((tag: string) => {
      const element = realCreate(tag);
      if (tag === "a") created.push(element as HTMLAnchorElement);
      return element;
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    return created;
  }

  it("names the file from Content-Disposition", async () => {
    mockApi().on("/api/books/export", {
      body: "csv",
      headers: {
        "content-type": "text/csv",
        "content-disposition":
          'attachment; filename="endpaper-export-2026-08-18.csv"',
      },
    });
    const anchors = captureAnchor();

    await downloadFile("/api/books/export");

    expect(anchors[0]?.download).toBe("endpaper-export-2026-08-18.csv");
  });

  it("falls back to the given name when the header is absent", async () => {
    mockApi().on("/api/books/export", {
      body: "csv",
      headers: { "content-type": "text/csv" },
    });
    const anchors = captureAnchor();

    await downloadFile("/api/books/export", "fallback.csv");

    expect(anchors[0]?.download).toBe("fallback.csv");
  });

  it("releases the object URL", async () => {
    mockApi().on("/api/books/export", {
      body: "csv",
      headers: { "content-type": "text/csv" },
    });
    captureAnchor();

    await downloadFile("/api/books/export");

    expect(URL.revokeObjectURL).toHaveBeenCalledWith(objectUrl);
  });

  it("sends the bearer token", async () => {
    localStorage.setItem("token", "abc123");
    const api = mockApi().on("/api/books/export", {
      body: "csv",
      headers: { "content-type": "text/csv" },
    });
    captureAnchor();

    await downloadFile("/api/books/export");

    const headers = api.fetch.mock.calls[0]![1].headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer abc123");
  });

  it("throws on a failed download", async () => {
    mockApi().on("/api/books/export", {
      status: 500,
      body: { detail: "boom" },
    });
    await expect(downloadFile("/api/books/export")).rejects.toThrow("boom");
  });

  it("posts a body as JSON when given one", async () => {
    const api = mockApi().on("/api/labels/pdf", {
      body: "%PDF",
      headers: { "content-type": "application/pdf" },
    });
    captureAnchor();

    await downloadFile("/api/labels/pdf", "labels.pdf", { book_ids: [7] });

    expect(api.lastCall("/api/labels/pdf", "POST")?.body).toEqual({
      book_ids: [7],
    });
  });
});

function bearer(api: ReturnType<typeof mockApi>) {
  return (api.fetch.mock.calls.at(-1)![1].headers as Headers).get(
    "Authorization",
  );
}

describe("a patron's token", () => {
  beforeEach(() => {
    clearPatronToken();
  });

  it("goes to the patron's routes in place of a member's token", async () => {
    setSession("member-jwt", makeUser());
    setPatronToken("patron-jwt");
    const api = mockApi().on("/api/patron/me", { body: {} });

    await customFetch("/api/patron/me");

    expect(bearer(api)).toBe("Bearer patron-jwt");
  });

  it("never carries a member's token to the patron's routes", async () => {
    setSession("member-jwt", makeUser());
    const api = mockApi().on("/api/patron/join", { body: {} });

    await customFetch("/api/patron/join", { method: "POST" });

    expect(bearer(api)).toBeNull();
  });

  it("never goes to a member's route, the admin's patron register included", async () => {
    setPatronToken("patron-jwt");
    const api = mockApi().on("/api/patrons/7", { body: {} });

    await customFetch("/api/patrons/7");

    expect(bearer(api)).toBeNull();
  });

  it("is kept in the tab's storage and never in localStorage", () => {
    setPatronToken("patron-jwt");

    expect(sessionStorage.getItem("endpaper.patron-token")).toBe("patron-jwt");
    expect(localStorage.length).toBe(0);
  });

  it("is held for the page when the tab's storage refuses it", () => {
    whileStorageRefuses(
      "setItem",
      () => setPatronToken("patron-jwt"),
      sessionStorage,
    );

    expect(patronToken()).toBe("patron-jwt");
    clearPatronToken();
    expect(patronToken()).toBeNull();
  });

  it("ends on a 401 from a patron route, and leaves the member signed in", async () => {
    setSession("member-jwt", makeUser());
    setPatronToken("patron-jwt");
    mockApi().on("/api/patron/me", { status: 401, body: {} });

    await expect(customFetch("/api/patron/me")).rejects.toMatchObject({
      status: 401,
    });

    expect(patronToken()).toBeNull();
    expect(getToken()).toBe("member-jwt");
    expect(window.location.href).toBe("/");
  });

  it("survives a refused sign in, which is a wrong password and not an expiry", async () => {
    setPatronToken("patron-jwt");
    mockApi().on("/api/patron/sign-in", {
      status: 401,
      body: { detail: "Username or password not recognised." },
    });

    await expect(
      customFetch("/api/patron/sign-in", { method: "POST" }),
    ).rejects.toMatchObject({ status: 401 });

    expect(patronToken()).toBe("patron-jwt");
  });
});

function sent(api: ReturnType<typeof mockApi>, header: string) {
  return (api.fetch.mock.calls.at(-1)![1].headers as Headers).get(header);
}

describe("a patron's token at a Lectern", () => {
  const KEY = "endpaper.patron-token";

  beforeEach(() => {
    clearPatronToken();
    setLecternToken("lectern");
  });

  it("is held in the page alone, so neither storage keeps it", () => {
    onPath("/visit");

    setPatronToken("patron-jwt");

    expect(patronToken()).toBe("patron-jwt");
    expect(sessionStorage.getItem(KEY)).toBeNull();
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("is not read from a tab that kept one at home", async () => {
    sessionStorage.setItem(KEY, "home-jwt");
    onPath("/visit");
    const api = mockApi().on("/api/patron/me", { body: {} });

    await customFetch("/api/patron/me");

    expect(patronToken()).toBeNull();
    expect(sent(api, "Authorization")).toBeNull();
  });

  it("travels with the Lectern's own token beside it", async () => {
    onPath("/visit");
    setPatronToken("patron-jwt");
    const api = mockApi().on("/api/patron/me", { body: {} });

    await customFetch("/api/patron/me");

    expect(sent(api, "Authorization")).toBe("Bearer patron-jwt");
    expect(sent(api, "X-Lectern-Token")).toBe("lectern");
  });

  it("leaves the Lectern's own requests with one token", async () => {
    onPath("/visit");
    const api = mockApi().on("/api/visit/books", { body: [] });

    await customFetch("/api/visit/books");

    expect(sent(api, "X-Lectern-Token")).toBeNull();
  });

  it("sends no Lectern token from a patron's page at home", async () => {
    onPath("/patron");
    setPatronToken("patron-jwt");
    const api = mockApi().on("/api/patron/me", { body: {} });

    await customFetch("/api/patron/me");

    expect(sent(api, "X-Lectern-Token")).toBeNull();
  });
});
