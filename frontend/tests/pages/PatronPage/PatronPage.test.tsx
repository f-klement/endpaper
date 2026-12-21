/** Tests for src/pages/PatronPage: a patron signs in at home, sees their first name, their own loans, the titles they wait for, their private list, their whole card and any block on it, their due dates feed, their contact details and the loans and fees of those they answer for, changes those, and signs out. */

import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { clearPatronToken, patronToken } from "../../../src/api/mutator";
import { Locale } from "../../../src/api/generated/model";
import { hourMinute } from "../../../src/lib/date";
import PatronPage from "../../../src/pages/PatronPage";
import {
  PATRON_HOME_IDLE_MS,
  RECHECK_MS,
} from "../../../src/pages/PatronPage/hooks";
import {
  heldOpen,
  mockApi,
  onALibraryWithAnImprint,
  renderWithProviders,
  type MockApi,
} from "../../utils";

const SIGN_IN = "/api/patron/sign-in";
const SIGN_OUT = "/api/patron/sign-out";
const ME = "/api/patron/me";
const TOKEN_KEY = "endpaper.patron-token";
const LOANS = "/api/patron/loans";
const FORGETTING = "/api/patron/forgetting";
const NOTICES = "/api/patron/notices";
const FEES = "/api/patron/fees";
const CONTACT = "/api/patron/contact";
const EMAIL = "/api/patron/contact/email";
const CONFIRM = "/api/patron/contact/email/confirm";
const LIST = "/api/patron/list";
const LIBRARY_CARD = "/api/patron/library-card";
const DUE_FEED = "/api/patron/due-dates-feed";
const GUARANTEED = "/api/patron/guaranteed";

/** Anna's contact as the server answers it, a mail server configured. */
const ANNAS_CONTACT = {
  email: "anna@example.org",
  phone: "+43 664 1",
  street: null,
  house_number: null,
  postcode: null,
  city: "Wien",
  pending_email: null,
  email_by_code: true,
};

/** What a patron of a library that never charged reads: nothing is drawn. */
const NO_FEES = {
  blocked: false,
  currency: null,
  currency_exponent: null,
  fees: [],
  late: [],
  owed_minor: 0,
  receipts: [],
  refunds: [],
};

const AUTO_RENEWAL =
  "Renew my loans by themselves the day before they are due, and tell me what renewed";

const ALL_MAILS = {
  wants_pickup_mail: true,
  wants_due_soon_mail: true,
  wants_expiry_mail: true,
  wants_auto_renewal: true,
};

const NOTHING_OUT = {
  open: [],
  history: [],
  history_total: 0,
  history_days: 90,
  forgets_returned_loans: false,
  notices: ALL_MAILS,
  loan_limit: null,
  request_limit: null,
  refused_requests: [],
  paid_by_others: [],
  restriction: null,
};

const ANNA = {
  first_name: "Anna",
  surname: "Kern",
  given_names: "Anna Maria",
  card_last_four: "4711",
  password_set_at: "2026-11-20T10:00:00Z",
  password_set_via: "desk",
};

let api: MockApi;

beforeEach(() => {
  clearPatronToken();
  api = mockApi()
    .on(SIGN_IN, { body: { access_token: "patron-jwt" } }, "POST")
    .on(ME, { body: ANNA })
    .on(LOANS, { body: NOTHING_OUT }, "GET")
    .on("/api/patron/holds", { body: { waiting: [] } }, "GET")
    .on(LIST, { body: { titles: [] } }, "GET")
    .on(FEES, { body: NO_FEES }, "GET")
    .on(CONTACT, { body: ANNAS_CONTACT }, "GET")
    .on(LIBRARY_CARD, { body: { card_number: "LIB04711", bars: [2, 1, 1, 3] } })
    .on(DUE_FEED, { body: { on: false, path: null } }, "GET")
    .on(
      GUARANTEED,
      { body: { currency: null, currency_exponent: null, guaranteed: [] } },
      "GET",
    )
    .on(SIGN_OUT, { status: 204 }, "POST");
});

/** The writes that name a patron or Anna. */
function patrons(writes: string[]): string[] {
  return writes.filter((write) => /patron|anna/i.test(write));
}

function renderPage(locale: Locale = Locale.en) {
  return renderWithProviders(<PatronPage />, { route: "/patron", locale });
}

async function signInAs(
  user: ReturnType<typeof userEvent.setup>,
  password = "a long passphrase",
) {
  await user.type(screen.getByLabelText("Username"), "anna.k");
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

/**
 * Record every key and value written to `storage` while `body` runs. On the
 * instance and put back in a `finally`, as `tests/storageRefusal.ts` explains.
 */
async function writesTo(
  storage: Storage,
  body: () => Promise<void>,
): Promise<string[]> {
  const original = storage.setItem;
  const writes: string[] = [];
  Object.defineProperty(storage, "setItem", {
    configurable: true,
    writable: true,
    value: (key: string, value: string) => {
      writes.push(`${key}=${value}`);
      original.call(storage, key, value);
    },
  });
  try {
    await body();
  } finally {
    Object.defineProperty(storage, "setItem", {
      configurable: true,
      writable: true,
      value: original,
    });
  }
  return writes;
}

describe("PatronPage", () => {
  it("signs a patron in and greets them by first name", async () => {
    const user = userEvent.setup();
    renderPage();

    await signInAs(user);

    expect(
      await screen.findByRole("heading", { name: "Hello, Anna" }),
    ).toBeInTheDocument();
    expect(api.lastCall(SIGN_IN)?.body).toEqual({
      username: "anna.k",
      password: "a long passphrase",
    });
    expect(screen.getByText(/Password set at the desk on/)).toBeInTheDocument();
    const me = api.fetch.mock.calls.find(([url]) => String(url) === ME)!;
    expect((me[1]!.headers as Headers).get("Authorization")).toBe(
      "Bearer patron-jwt",
    );
  });

  // Two different server bodies: the page words neither, so it cannot tell
  // a reader more than the server's one answer does.
  it.each(["Username or password not recognised.", "other"])(
    "says one sentence for a refused sign in whose server detail is %j, and empties the password",
    async (detail) => {
      api.on(SIGN_IN, { status: 401, body: { detail } }, "POST");
      const user = userEvent.setup();
      renderPage();

      await signInAs(user);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Username or password not recognised.",
      );
      expect(screen.getByLabelText("Password")).toHaveValue("");
      expect(patronToken()).toBeNull();
    },
  );

  it("links a patron who forgot their password to the reset page", () => {
    renderPage();

    expect(
      screen.getByRole("link", { name: "Forgot your password?" }),
    ).toHaveAttribute("href", "/patron/reset");
  });

  it("says a resting name in its own words", async () => {
    api.on(
      SIGN_IN,
      { status: 429, body: { detail: "Too many attempts; reset." } },
      "POST",
    );
    const user = userEvent.setup();
    renderPage();

    await signInAs(user);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again later, or ask at the desk.",
    );
  });

  it("tells a patron the lifecycle locked to ask at the desk", async () => {
    api.on(SIGN_IN, { status: 403, body: { detail: "Locked." } }, "POST");
    const user = userEvent.setup();
    renderPage();

    await signInAs(user);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This account was locked after a long time unused. Please ask at the desk.",
    );
  });

  it("words a refusal in German", async () => {
    api.on(SIGN_IN, { status: 401, body: { detail: "x" } }, "POST");
    const user = userEvent.setup();
    renderPage(Locale.de);

    await user.type(screen.getByLabelText("Benutzername"), "anna.k");
    await user.type(screen.getByLabelText("Passwort"), "wrong one");
    await user.click(screen.getByRole("button", { name: "Anmelden" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Benutzername oder Passwort nicht erkannt.",
    );
  });

  it("signs out on the server, clears the token and shows the form", async () => {
    const user = userEvent.setup();
    renderPage();
    await signInAs(user);
    await screen.findByRole("heading", { name: "Hello, Anna" });

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
    const out = api.fetch.mock.calls.find(([url]) => String(url) === SIGN_OUT)!;
    expect((out[1]!.headers as Headers).get("Authorization")).toBe(
      "Bearer patron-jwt",
    );
    expect(patronToken()).toBeNull();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it("stays signed in over a reload, from the tab's own storage", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Hello, Anna" }),
    ).toBeInTheDocument();
  });

  it("signs out after the idle, once somebody stopped touching it", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();
    await screen.findByRole("heading", { name: "Hello, Anna" });

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      fireEvent.keyDown(window, { key: "a" });
      act(() => {
        vi.advanceTimersByTime(PATRON_HOME_IDLE_MS);
      });
    } finally {
      vi.useRealTimers();
    }

    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(api.lastCall(SIGN_OUT, "POST")).toBeDefined();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it("signs out after the idle when nobody touched it since a reload", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      renderPage();
      act(() => {
        vi.advanceTimersByTime(PATRON_HOME_IDLE_MS);
      });
    } finally {
      vi.useRealTimers();
    }

    await waitFor(() => expect(api.lastCall(SIGN_OUT, "POST")).toBeDefined());
    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
  });

  it("forgets the patron's answers once signed out", async () => {
    api.on(FEES, { body: ANNAS_FEES }, "GET");
    const user = userEvent.setup();
    // Keeping what it fetched, as the app's client does: at the test
    // client's gcTime of 0 an answer whose screen unmounts at sign out is
    // collected anyway, and the assertions below would pass with no removal.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    renderWithProviders(<PatronPage />, { route: "/patron", queryClient });
    await signInAs(user);
    await screen.findByRole("heading", { name: "Hello, Anna" });
    // On a shared device the next patron would read this balance.
    await screen.findByText("Owed: EUR 2.50");

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("button", { name: "Sign in" });

    expect(queryClient.getQueryData([ME])).toBeUndefined();
    expect(queryClient.getQueryData([LOANS])).toBeUndefined();
    expect(queryClient.getQueryData([FEES])).toBeUndefined();
  });

  it("writes nothing of the patron to localStorage, and the token alone to the tab's storage", async () => {
    let session: string[] = [];
    const local = await writesTo(localStorage, async () => {
      session = await writesTo(sessionStorage, async () => {
        const user = userEvent.setup();
        renderPage();
        await signInAs(user);
        await screen.findByRole("heading", { name: "Hello, Anna" });
        await user.click(screen.getByRole("button", { name: "Sign out" }));
        await screen.findByRole("button", { name: "Sign in" });
      });
    });

    // What else the providers keep is theirs; what concerns a patron is
    // the token, under its one key, or anything naming a patron or Anna.
    expect(patrons(local)).toEqual([]);
    expect(patrons(session)).toEqual([`${TOKEN_KEY}=patron-jwt`]);
  });

  it("takes the name off the screen at Sign out, before the server answers", async () => {
    const answer = heldOpen();
    api.on(SIGN_OUT, answer.respond, "POST");
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("heading", { name: "Hello, Anna" });

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Anna/)).not.toBeInTheDocument();
    answer.release({ status: 204 });
    await waitFor(() => expect(patronToken()).toBeNull());
  });

  it("shows the form once a touch finds the server ended the session", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();
    await screen.findByRole("heading", { name: "Hello, Anna" });
    api.on(ME, { status: 401, body: { detail: "Not signed in." } });

    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(Date.now() + RECHECK_MS);
      fireEvent.keyDown(window, { key: "a" });
    } finally {
      vi.useRealTimers();
    }

    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Anna/)).not.toBeInTheDocument();
    expect(patronToken()).toBeNull();
  });

  it("keeps no copy of the password once signed in", async () => {
    const user = userEvent.setup();
    const { queryClient } = renderPage();
    await signInAs(user);
    await screen.findByRole("heading", { name: "Hello, Anna" });

    const holdingIt = () =>
      queryClient
        .getMutationCache()
        .getAll()
        .filter((call) =>
          JSON.stringify(call.state.variables ?? null).includes(
            "a long passphrase",
          ),
        );
    await waitFor(() => expect(holdingIt()).toEqual([]));
  });
});

const OUT = {
  id: 7,
  title: "Momo",
  author: "Michael Ende",
  loaned_at: "2026-11-01T10:00:00Z",
  due_at: "2026-11-29T10:00:00Z",
  returned_at: null,
  overdue: true,
  renewals_left: 2,
};

const BACK = {
  id: 3,
  title: "Krabat",
  author: "Otfried Preußler",
  loaned_at: "2026-09-01T10:00:00Z",
  due_at: "2026-09-29T10:00:00Z",
  returned_at: "2026-09-20T10:00:00Z",
  overdue: false,
  renewals_left: null,
};

const ANNAS_CARD = {
  open: [OUT],
  history: [BACK],
  history_total: 1,
  history_days: 90,
  forgets_returned_loans: false,
  notices: ALL_MAILS,
  loan_limit: null,
  request_limit: null,
  refused_requests: [],
  paid_by_others: [],
  restriction: null,
};

const RENEW_MOMO = "/api/patron/loans/7/renew";

/** Signed in from the tab's storage, the card drawn. */
async function openCard(locale: Locale = Locale.en) {
  sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
  const rendered = renderPage(locale);
  // All: once the fees answer, a late loan names its title there too.
  await screen.findAllByText("Momo");
  return rendered;
}

describe("PatronPage, the patron's own loans", () => {
  beforeEach(() => {
    api.on(LOANS, { body: ANNAS_CARD }, "GET");
  });

  it("shows a loan out with its author, due date, overdue mark and renewals left", async () => {
    await openCard();

    expect(screen.getByText("Michael Ende")).toBeInTheDocument();
    expect(screen.getByText("Due November 29, 2026")).toBeInTheDocument();
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    expect(screen.getByText("Renewals left: 2")).toBeInTheDocument();
  });

  it("shows a returned loan with the dates it was borrowed and returned", async () => {
    await openCard();

    expect(screen.getByText("Krabat")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Borrowed September 1, 2026, returned September 20, 2026",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The library keeps returned loans for 90 days."),
    ).toBeInTheDocument();
  });

  it("names a copy removed since as a removed item and offers no renewal of it", async () => {
    api.on(
      LOANS,
      {
        body: { ...ANNAS_CARD, open: [{ ...OUT, title: null, author: null }] },
      },
      "GET",
    );
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(await screen.findByText("A removed item")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Renew/ })).toBeNull();
  });

  it("says a lost loan was lost on its day and never that it came back", async () => {
    const lost = {
      ...BACK,
      returned_at: "2026-10-02T10:00:00Z",
      lost_at: "2026-10-02T10:00:00Z",
    };
    api.on(LOANS, { body: { ...ANNAS_CARD, history: [lost] } }, "GET");
    await openCard();

    expect(
      screen.getByText("Borrowed September 1, 2026, lost October 2, 2026"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/returned October 2/)).toBeNull();
  });

  it("says a lost loan in German", async () => {
    const lost = {
      ...BACK,
      returned_at: "2026-10-02T10:00:00Z",
      lost_at: "2026-10-02T10:00:00Z",
    };
    api.on(LOANS, { body: { ...ANNAS_CARD, history: [lost] } }, "GET");
    await openCard(Locale.de);

    expect(
      screen.getByText(
        "Ausgeliehen am 1. September 2026, verloren am 2. Oktober 2026",
      ),
    ).toBeInTheDocument();
  });

  it("says a loan out was reported returned on its day", async () => {
    const claimed = {
      ...OUT,
      overdue: false,
      claimed_returned_at: "2026-11-30T10:00:00Z",
    };
    api.on(LOANS, { body: { ...ANNAS_CARD, open: [claimed] } }, "GET");
    await openCard();

    expect(
      screen.getByText("You told us you returned this on November 30, 2026."),
    ).toBeInTheDocument();
  });

  it("says nothing of a report on a loan out that carries none", async () => {
    await openCard();

    expect(screen.queryByText(/You told us/)).toBeNull();
  });

  it("says a loan out reported returned in German", async () => {
    const claimed = { ...OUT, claimed_returned_at: "2026-11-30T10:00:00Z" };
    api.on(LOANS, { body: { ...ANNAS_CARD, open: [claimed] } }, "GET");
    await openCard(Locale.de);

    expect(
      screen.getByText("Am 30. November 2026 als zurückgegeben gemeldet."),
    ).toBeInTheDocument();
  });

  it("offers no renewal of a loan with none left", async () => {
    api.on(
      LOANS,
      { body: { ...ANNAS_CARD, open: [{ ...OUT, renewals_left: 0 }] } },
      "GET",
    );
    await openCard();

    expect(screen.getByText("Renewals left: 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Renew Momo" })).toBeNull();
  });

  it("names the day a renewal opens in place of Renew while the loan rule's wait runs", async () => {
    api.on(
      LOANS,
      {
        body: {
          ...ANNAS_CARD,
          open: [{ ...OUT, renewable_from: "2026-11-26T10:00:00Z" }],
        },
      },
      "GET",
    );
    await openCard();

    expect(
      screen.getByText("You can renew this from November 26, 2026."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Renew Momo" })).toBeNull();
  });

  it("says why in place of Renew on a loan already due at the hard due date", async () => {
    api.on(
      LOANS,
      { body: { ...ANNAS_CARD, open: [{ ...OUT, at_hard_due_date: true }] } },
      "GET",
    );
    await openCard();

    expect(
      screen.getByText(
        "Due on the last day your loans may run, so it cannot be renewed.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Renew Momo" })).toBeNull();
  });

  it("words a renewal refused as too soon", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "too_soon" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan cannot be renewed yet. Please try again closer to its due date.",
    );
  });

  it("renews a loan and asks for the card again", async () => {
    api.on(RENEW_MOMO, { body: { ...OUT, renewals_left: 1 } }, "POST");
    const user = userEvent.setup();
    await openCard();
    const asked = api.calls.filter((call) => call.url === LOANS).length;

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    await waitFor(() =>
      expect(api.calls.filter((call) => call.url === LOANS).length).toBe(
        asked + 1,
      ),
    );
    expect(api.lastCall(RENEW_MOMO, "POST")).toBeDefined();
  });

  it("words a renewal refused for a waiting queue without naming anybody", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "wanted" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Somebody is waiting for this title, so this loan cannot be renewed.",
    );
  });

  it("words a renewal refused for a loan reported as returned", async () => {
    api.on(
      RENEW_MOMO,
      {
        status: 409,
        body: { detail: { message: "x", code: "claimed_returned" } },
      },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan is reported as returned, so it cannot be renewed. Please ask at the desk.",
    );
  });

  it("words a renewal refused for a loan reported as returned in German", async () => {
    api.on(
      RENEW_MOMO,
      {
        status: 409,
        body: { detail: { message: "x", code: "claimed_returned" } },
      },
      "POST",
    );
    const user = userEvent.setup();
    await openCard(Locale.de);

    await user.click(screen.getByRole("button", { name: "Momo verlängern" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Diese Ausleihe ist als zurückgegeben gemeldet und kann deshalb nicht verlängert werden.",
    );
  });

  it("words the loan rule's refusal beside the loan it refused", async () => {
    api.on(
      RENEW_MOMO,
      {
        status: 409,
        body: {
          detail: { message: "x", code: "renewals_exhausted" },
        },
      },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan has been renewed as often as the library allows.",
    );
  });

  it("says a loan is no longer on the card when the server cannot find it", async () => {
    api.on(RENEW_MOMO, { status: 404, body: { detail: "x" } }, "POST");
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan is no longer on the card. It may have come back.",
    );
  });

  it("words a refused renewal in German", async () => {
    api.on(
      RENEW_MOMO,
      {
        status: 409,
        body: { detail: { message: "x", code: "renewed_just_now" } },
      },
      "POST",
    );
    const user = userEvent.setup();
    await openCard(Locale.de);

    await user.click(screen.getByRole("button", { name: "Momo verlängern" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Diese Ausleihe wurde gerade erst verlängert.",
    );
  });

  it("words a renewal refused for a reading room loan", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "reading_room" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This was lent for the day in the reading room and is not renewed.",
    );
  });

  it("words a renewal refused for a reading room loan in German", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "reading_room" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard(Locale.de);

    await user.click(screen.getByRole("button", { name: "Momo verlängern" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Dies wurde für den Tag im Lesesaal ausgeliehen und wird nicht verlängert.",
    );
  });

  it("gives a reading room loan the hour it is back by and no renewals left", async () => {
    const closing = "2026-11-29T16:00:00Z";
    api.on(
      LOANS,
      {
        body: {
          ...ANNAS_CARD,
          open: [{ ...OUT, due_at: closing, in_building: true }],
        },
      },
      "GET",
    );
    await openCard();

    expect(
      screen.getByText(
        `Reading room, back by ${hourMinute(closing, Locale.en)}`,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Renewals left/)).not.toBeInTheDocument();
  });

  it("turns on forgetting and draws the card the server answers", async () => {
    api.on(
      FORGETTING,
      {
        body: {
          ...ANNAS_CARD,
          history: [],
          history_total: 0,
          forgets_returned_loans: true,
        },
      },
      "PUT",
    );
    const user = userEvent.setup();
    await openCard();
    vi.spyOn(window, "confirm").mockReturnValue(true);

    await user.click(
      screen.getByRole("checkbox", { name: "Forget my returned loans" }),
    );

    expect(
      await screen.findByText(
        "Returned loans are forgotten when they come back.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(FORGETTING, "PUT")?.body).toEqual({
      forgets_returned_loans: true,
    });
    expect(screen.queryByText("Krabat")).toBeNull();
    expect(
      screen.getByRole("checkbox", { name: "Forget my returned loans" }),
    ).toBeChecked();
  });

  it("asks before forgetting a history, and sends nothing on Cancel", async () => {
    api.on(
      FORGETTING,
      {
        body: {
          ...ANNAS_CARD,
          history: [],
          history_total: 0,
          forgets_returned_loans: true,
        },
      },
      "PUT",
    );
    const user = userEvent.setup();
    await openCard();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const box = screen.getByRole("checkbox", {
      name: "Forget my returned loans",
    });

    await user.click(box);

    expect(String(confirm.mock.calls[0]?.[0])).toContain(
      "Forget 1 returned loans now?",
    );
    expect(api.lastCall(FORGETTING, "PUT")).toBeUndefined();
    expect(box).not.toBeChecked();

    confirm.mockReturnValue(true);
    await user.click(box);
    await screen.findByText(
      "Returned loans are forgotten when they come back.",
    );
    expect(api.lastCall(FORGETTING, "PUT")?.body).toEqual({
      forgets_returned_loans: true,
    });
  });

  it("turns off one mail, sends all three, and draws the card the server answers", async () => {
    const answered = { ...ALL_MAILS, wants_due_soon_mail: false };
    api.on(NOTICES, { body: { ...ANNAS_CARD, notices: answered } }, "PUT");
    const user = userEvent.setup();
    await openCard();
    const box = screen.getByRole("checkbox", {
      name: "A few days before a loan is due",
    });

    await user.click(box);

    await waitFor(() => expect(box).not.toBeChecked());
    expect(api.lastCall(NOTICES, "PUT")?.body).toEqual(answered);
    expect(
      screen.getByRole("checkbox", { name: "Before my registration ends" }),
    ).toBeChecked();
  });

  it("offers no automatic renewal box where the patron's terms renew nothing", async () => {
    await openCard();

    expect(
      screen.queryByRole("checkbox", { name: AUTO_RENEWAL }),
    ).not.toBeInTheDocument();
  });

  it("lets a patron whose terms renew by themselves opt out", async () => {
    const card = { ...ANNAS_CARD, auto_renews: true };
    const answered = { ...ALL_MAILS, wants_auto_renewal: false };
    api.on(LOANS, { body: card }, "GET");
    api.on(NOTICES, { body: { ...card, notices: answered } }, "PUT");
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("checkbox", { name: AUTO_RENEWAL }));

    await waitFor(() =>
      expect(api.lastCall(NOTICES, "PUT")?.body).toEqual(answered),
    );
  });

  it("says how many returned loans it shows when the library keeps more", async () => {
    api.on(LOANS, { body: { ...ANNAS_CARD, history_total: 140 } }, "GET");
    await openCard();

    expect(screen.getByText("The latest 1 of 140.")).toBeInTheDocument();
  });

  it("lists a request typed at a Lectern with the card that filed nothing, and why", async () => {
    const refused = {
      title: "Das Sams",
      refusal: "request_limit",
      refused_at: "2026-11-10T10:00:00Z",
    };
    api.on(
      LOANS,
      { body: { ...ANNAS_CARD, refused_requests: [refused] } },
      "GET",
    );
    await openCard();

    expect(screen.getByText("Not filed")).toBeInTheDocument();
    expect(screen.getByText("Das Sams")).toBeInTheDocument();
    expect(
      screen.getByText(/the limit of open requests was reached/),
    ).toBeInTheDocument();
  });

  it("draws no refused requests while there are none", async () => {
    await openCard();

    expect(screen.queryByText("Not filed")).toBeNull();
  });

  it("tells the patron of a payment another person made at the desk", async () => {
    const paid = {
      currency: "EUR",
      currency_exponent: 2,
      amount_minor: 450,
      paid_at: "2026-12-01T10:00:00Z",
      payer_name: null,
    };
    api.on(LOANS, { body: { ...ANNAS_CARD, paid_by_others: [paid] } }, "GET");
    await openCard();

    expect(screen.getByText("Paid by others at the desk")).toBeInTheDocument();
    expect(
      screen.getByText(/EUR 4\.50 paid at the desk by another person$/),
    ).toBeInTheDocument();
  });

  it("draws no payments by others while there are none", async () => {
    await openCard();

    expect(screen.queryByText("Paid by others at the desk")).toBeNull();
  });
});

/** Anna's card, answering with these limits. */
function limits(loanLimit: number | null, requestLimit: number | null) {
  api.on(
    LOANS,
    {
      body: {
        ...ANNAS_CARD,
        loan_limit: loanLimit,
        request_limit: requestLimit,
      },
    },
    "GET",
  );
}

describe("PatronPage, the limits of the patron's own terms", () => {
  it("says how many the patron may borrow and request", async () => {
    limits(10, 5);
    await openCard();

    expect(
      screen.getByText("You may borrow up to 10 and request up to 5."),
    ).toBeInTheDocument();
  });

  it.each([
    [null, 5, "You may request up to 5."],
    [10, null, "You may borrow up to 10."],
  ])(
    "leaves out a limit the terms do not set (%s loans, %s requests)",
    async (loanLimit, requestLimit, line) => {
      limits(loanLimit, requestLimit);
      await openCard();

      expect(screen.getByText(line)).toBeInTheDocument();
    },
  );

  it("draws no limits line where the terms set neither limit", async () => {
    limits(null, null);
    await openCard();

    expect(screen.queryByText(/^You may/)).not.toBeInTheDocument();
  });

  it("says the limits in German", async () => {
    limits(10, 5);
    await openCard(Locale.de);

    expect(
      screen.getByText("Ausleihen: bis zu 10. Anfragen: bis zu 5."),
    ).toBeInTheDocument();
  });
});

/** Anna's card, answering with this block in force. */
function blocked(restriction: {
  kind: "manual" | "suspension" | "overdue";
  ends_on: string | null;
  message: string | null;
}) {
  api.on(LOANS, { body: { ...ANNAS_CARD, restriction } }, "GET");
}

describe("PatronPage, a block on the patron's card", () => {
  it("says through which day the patron cannot borrow, with the library's message", async () => {
    blocked({
      kind: "manual",
      ends_on: "2027-03-31",
      message: "Please call us about the damaged atlas.",
    });
    await openCard();

    expect(
      screen.getByText("You cannot borrow through March 31, 2027."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "From the library: Please call us about the damaged atlas.",
      ),
    ).toBeInTheDocument();
  });

  it("says a block with no last day holds until the library lifts it", async () => {
    blocked({ kind: "manual", ends_on: null, message: null });
    await openCard();

    expect(
      screen.getByText(
        "You cannot borrow until the library lifts a block on your card.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/^From the library/)).toBeNull();
  });

  it("says the overdue loans block borrowing until they come back", async () => {
    blocked({ kind: "overdue", ends_on: null, message: null });
    await openCard();

    expect(
      screen.getByText(
        "You cannot borrow while loans are overdue. Bring them back to borrow again.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of a block while none holds", async () => {
    api.on(LOANS, { body: ANNAS_CARD }, "GET");
    await openCard();

    expect(screen.queryByText(/^You cannot borrow/)).toBeNull();
  });

  it("says the block in German", async () => {
    blocked({
      kind: "suspension",
      ends_on: "2027-03-31",
      message: "Bitte melden.",
    });
    await openCard(Locale.de);

    expect(
      screen.getByText(/^Ausleihen gesperrt bis einschließlich .+\.$/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Von der Bibliothek: Bitte melden."),
    ).toBeInTheDocument();
  });
});

const HOLDS = "/api/patron/holds";

const WAITING = {
  id: 21,
  title: "Die unendliche Geschichte",
  author: "Michael Ende",
  placed_at: "2026-11-25T10:00:00Z",
  position: 2,
  not_wanted_after: null,
  suspended_until: null,
};

const LEAVE = "/api/patron/holds/21";
const DATES = LEAVE;

/** Signed in from the tab's storage, the Waiting list drawn. */
async function openWaiting(locale: Locale = Locale.en) {
  sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
  renderPage(locale);
  await screen.findByText("Die unendliche Geschichte");
}

describe("PatronPage, the titles the patron waits for", () => {
  beforeEach(() => {
    api.on(HOLDS, { body: { waiting: [WAITING] } }, "GET");
  });

  it("shows a title waited for with its author, the place in line and the day asked", async () => {
    await openWaiting();

    expect(screen.getByText("Number 2 in line")).toBeInTheDocument();
    expect(
      screen.getByText("Waiting since November 25, 2026"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Michael Ende")).not.toHaveLength(0);
  });

  it("shows the day a title is no longer wanted after and the day a pause ends", async () => {
    api.on(
      HOLDS,
      {
        body: {
          waiting: [
            {
              ...WAITING,
              not_wanted_after: "2027-01-31",
              suspended_until: "2026-12-20",
            },
          ],
        },
      },
      "GET",
    );
    // A pause is shown through its last day, so today is held on that day:
    // the real clock passes it in time, and any other day leaves the
    // inclusive comparison unpinned.
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date(2026, 11, 20, 12, 0, 0));
      await openWaiting();
    } finally {
      vi.useRealTimers();
    }

    expect(
      screen.getByText("Not wanted after January 31, 2027"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Paused until December 20, 2026. The place in line is kept.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing is waited for when the list is empty", async () => {
    api.on(HOLDS, { body: { waiting: [] } }, "GET");
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(
      await screen.findByText("Not waiting for anything."),
    ).toBeInTheDocument();
  });

  it("leaves a queue on the second tap only, and asks for the list again", async () => {
    api.on(LEAVE, { status: 204, body: null }, "DELETE");
    const user = userEvent.setup();
    await openWaiting();
    const asked = api.calls.filter((call) => call.url === HOLDS).length;

    await user.click(
      screen.getByRole("button", {
        name: "Leave the queue for Die unendliche Geschichte",
      }),
    );
    expect(api.lastCall(LEAVE, "DELETE")).toBeUndefined();
    await user.click(
      screen.getByRole("button", {
        name: "Tap again to leave the queue for Die unendliche Geschichte",
      }),
    );

    await waitFor(() =>
      expect(api.calls.filter((call) => call.url === HOLDS).length).toBe(
        asked + 1,
      ),
    );
    expect(api.lastCall(LEAVE, "DELETE")).toBeDefined();
  });

  it("says a leave that did not go through beside the title", async () => {
    api.on(
      LEAVE,
      { status: 500, body: { detail: "Something went wrong" } },
      "DELETE",
    );
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Leave the queue for/ }),
    );
    await user.click(screen.getByRole("button", { name: /^Tap again/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not leave the queue. Please try again.",
    );
  });

  it("pauses a wait until a day and shows the list the server answers", async () => {
    api.on(
      DATES,
      { body: { waiting: [{ ...WAITING, suspended_until: "2099-12-20" }] } },
      "PUT",
    );
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", {
        name: "Pause or set an end date for Die unendliche Geschichte",
      }),
    );
    fireEvent.change(screen.getByLabelText("Paused until"), {
      target: { value: "2099-12-20" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(
        "Paused until December 20, 2099. The place in line is kept.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(DATES, "PUT")?.body).toEqual({
      suspended_until: "2099-12-20",
      not_wanted_after: null,
    });
  });

  it("sends a date emptied in the form as none", async () => {
    api.on(
      HOLDS,
      { body: { waiting: [{ ...WAITING, not_wanted_after: "2099-01-31" }] } },
      "GET",
    );
    api.on(DATES, { body: { waiting: [WAITING] } }, "PUT");
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Pause or set an end date/ }),
    );
    fireEvent.change(screen.getByLabelText("Not wanted after"), {
      target: { value: "" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.lastCall(DATES, "PUT")?.body).toEqual({
        suspended_until: null,
        not_wanted_after: null,
      }),
    );
  });

  it("says a not wanted after day already past was refused", async () => {
    api.on(
      DATES,
      {
        status: 409,
        body: { detail: { message: "Server words", code: "date_past" } },
      },
      "PUT",
    );
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Pause or set an end date/ }),
    );
    fireEvent.change(screen.getByLabelText("Not wanted after"), {
      target: { value: "2020-01-01" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The not wanted after date cannot be in the past.",
    );
  });

  it("starts a pause already over empty, so a new end date saves without it", async () => {
    api.on(
      HOLDS,
      { body: { waiting: [{ ...WAITING, suspended_until: "2020-01-01" }] } },
      "GET",
    );
    api.on(DATES, { body: { waiting: [WAITING] } }, "PUT");
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Pause or set an end date/ }),
    );
    expect(screen.getByLabelText("Paused until")).toHaveValue("");
    fireEvent.change(screen.getByLabelText("Not wanted after"), {
      target: { value: "2099-01-31" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.lastCall(DATES, "PUT")?.body).toEqual({
        suspended_until: null,
        not_wanted_after: "2099-01-31",
      }),
    );
  });

  it("does not show a pause whose day has passed", async () => {
    api.on(
      HOLDS,
      { body: { waiting: [{ ...WAITING, suspended_until: "2020-01-01" }] } },
      "GET",
    );
    await openWaiting();

    expect(screen.queryByText(/^Paused until/)).not.toBeInTheDocument();
  });

  it("says a pause running past the not wanted after day was refused", async () => {
    api.on(
      DATES,
      {
        status: 409,
        body: { detail: { message: "Server words", code: "pause_after_end" } },
      },
      "PUT",
    );
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Pause or set an end date/ }),
    );
    fireEvent.change(screen.getByLabelText("Paused until"), {
      target: { value: "2099-02-01" },
    });
    fireEvent.change(screen.getByLabelText("Not wanted after"), {
      target: { value: "2099-01-31" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The pause cannot run past the not wanted after date.",
    );
  });

  it("says a pause longer than the library allows was refused", async () => {
    api.on(
      DATES,
      {
        status: 422,
        body: {
          detail: [
            {
              type: "pause_too_long",
              loc: ["body", "suspended_until"],
              msg: "Server words",
            },
          ],
        },
      },
      "PUT",
    );
    const user = userEvent.setup();
    await openWaiting();

    await user.click(
      screen.getByRole("button", { name: /^Pause or set an end date/ }),
    );
    fireEvent.change(screen.getByLabelText("Paused until"), {
      target: { value: "2099-02-01" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The pause is longer than the library allows. Choose an earlier day.",
    );
  });

  it("says the place in line in German", async () => {
    await openWaiting(Locale.de);

    expect(
      screen.getByText("Platz 2 in der Warteschlange"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Warteschlange für Die unendliche Geschichte verlassen",
      }),
    ).toBeInTheDocument();
  });

  it("says why the waiting list could not be loaded", async () => {
    api.on(
      HOLDS,
      { status: 500, body: { detail: "The queues are being moved." } },
      "GET",
    );
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(
      await screen.findByText("The queues are being moved."),
    ).toBeInTheDocument();
  });
});

const KEPT = {
  id: 31,
  title: "Momo",
  author: "Michael Ende",
  added_at: "2026-12-01T10:00:00Z",
};

const REMOVE = "/api/patron/list/31";

/** Signed in from the tab's storage, the patron's own list drawn. */
async function openList(locale: Locale = Locale.en) {
  sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
  renderPage(locale);
  await screen.findByText("Momo");
}

describe("PatronPage, the patron's own private list", () => {
  beforeEach(() => {
    api.on(LIST, { body: { titles: [KEPT] } }, "GET");
  });

  it("shows a title kept with its author and the day it was kept", async () => {
    await openList();

    expect(
      screen.getByRole("heading", { name: "My list" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Michael Ende")).toBeInTheDocument();
    expect(screen.getByText("Kept since December 1, 2026")).toBeInTheDocument();
  });

  it("says the list is empty when nothing is kept", async () => {
    api.on(LIST, { body: { titles: [] } }, "GET");
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(
      await screen.findByText(
        "No titles on your list yet. Add one from its record in the catalogue.",
      ),
    ).toBeInTheDocument();
  });

  it("removes a title and asks for the list again", async () => {
    api.on(REMOVE, { status: 204, body: null }, "DELETE");
    const user = userEvent.setup();
    await openList();
    const asked = api.calls.filter((call) => call.url === LIST).length;

    await user.click(
      screen.getByRole("button", { name: "Remove Momo from your list" }),
    );

    await waitFor(() =>
      expect(api.calls.filter((call) => call.url === LIST).length).toBe(
        asked + 1,
      ),
    );
    expect(api.lastCall(REMOVE, "DELETE")).toBeDefined();
  });

  it("says a removal that did not go through beside the title", async () => {
    api.on(
      REMOVE,
      { status: 500, body: { detail: "Something went wrong" } },
      "DELETE",
    );
    const user = userEvent.setup();
    await openList();

    await user.click(
      screen.getByRole("button", { name: "Remove Momo from your list" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not remove the title. Please try again.",
    );
  });

  it("says why the list could not be loaded", async () => {
    api.on(
      LIST,
      { status: 500, body: { detail: "The list is resting" } },
      "GET",
    );
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(await screen.findByText("The list is resting")).toBeInTheDocument();
  });

  it("draws the list in German", async () => {
    await openList(Locale.de);

    expect(
      screen.getByRole("heading", { name: "Eigene Liste" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Momo von der Liste entfernen" }),
    ).toBeInTheDocument();
  });
});

const SUGGESTIONS = "/api/patron/suggestions";

const SUGGESTED = {
  id: 41,
  title: "The Dispossessed",
  author: "Ursula K. Le Guin",
  note: null,
  state: "accepted",
  suggested_at: "2026-12-01T10:00:00Z",
  decided_at: "2026-12-02T10:00:00Z",
};

/** Feature flags saying library mode, and whether the library takes suggestions. */
function suggestionsTaken(taken: boolean) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: true,
      purchase_suggestions_taken: taken,
    },
  });
}

/** How often the patron's own suggestions were asked for. */
function suggestionReads(): number {
  return api.calls.filter(
    (call) => call.url === SUGGESTIONS && call.method === "GET",
  ).length;
}

/** Signed in from the tab's storage, the patron's own suggestions drawn. */
async function openSuggestions(locale: Locale = Locale.en) {
  sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
  renderPage(locale);
  await screen.findByText("The Dispossessed");
}

describe("PatronPage, the titles the patron suggests buying", () => {
  beforeEach(() => {
    suggestionsTaken(true);
    api.on(SUGGESTIONS, { body: { suggestions: [SUGGESTED] } }, "GET");
  });

  it("shows each suggestion with the days it was sent and decided and where it stands", async () => {
    await openSuggestions();

    expect(
      screen.getByRole("heading", { name: "Suggest a title" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Ursula K. Le Guin")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Suggested on December 1, 2026. Accepted; the library will order it. Decided on December 2, 2026.",
      ),
    ).toBeInTheDocument();
  });

  it("sends a suggestion, empties the form and asks for the list again", async () => {
    api.on(SUGGESTIONS, { status: 201, body: SUGGESTED }, "POST");
    const user = userEvent.setup();
    await openSuggestions();
    const asked = suggestionReads();

    await user.type(screen.getByLabelText("Title"), "Momo");
    await user.type(screen.getByLabelText("Author"), "Michael Ende");
    await user.click(screen.getByRole("button", { name: "Suggest" }));

    expect(
      await screen.findByText(
        "Thank you. The library will look at your suggestion.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(SUGGESTIONS, "POST")?.body).toEqual({
      title: "Momo",
      author: "Michael Ende",
      note: "",
    });
    expect(screen.getByLabelText("Title")).toHaveValue("");
    await waitFor(() => expect(suggestionReads()).toBe(asked + 1));
  });

  it("says too many when the hour's suggestions are spent, keeping what was typed", async () => {
    api.on(
      SUGGESTIONS,
      { status: 429, body: { detail: "Too many requests" } },
      "POST",
    );
    const user = userEvent.setup();
    await openSuggestions();

    await user.type(screen.getByLabelText("Title"), "Momo");
    await user.click(screen.getByRole("button", { name: "Suggest" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You have sent several suggestions this hour. Please try again later.",
    );
    expect(screen.getByLabelText("Title")).toHaveValue("Momo");
  });

  it("draws no form and asks for nothing while the library takes no suggestions", async () => {
    suggestionsTaken(false);
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();
    await screen.findByRole("heading", { name: "My list" });

    expect(
      screen.queryByRole("heading", { name: "Suggest a title" }),
    ).not.toBeInTheDocument();
    expect(api.lastCall(SUGGESTIONS)).toBeUndefined();
  });

  it("draws the suggestions in German", async () => {
    await openSuggestions(Locale.de);

    expect(
      screen.getByRole("heading", { name: "Einen Titel vorschlagen" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Vorschlagen" }),
    ).toBeInTheDocument();
  });
});

describe("the legal pages under the card", () => {
  it("links the library's imprint on a library", async () => {
    onALibraryWithAnImprint(api);
    renderPage();
    expect(
      await screen.findByRole("link", { name: "Imprint" }),
    ).toHaveAttribute("href", "/legal/imprint");
  });
});

const ANNAS_FEES = {
  blocked: false,
  currency: "EUR",
  currency_exponent: 2,
  owed_minor: 250,
  fees: [
    {
      id: 11,
      kind: "overdue",
      title: "Krabat",
      charged_at: "2026-09-20T10:00:00Z",
      amount_minor: 300,
      currency: "EUR",
      late_days: 6,
      charged_days: 6,
      paid_minor: 50,
      forgiven_minor: 0,
      owed_minor: 250,
      refund_due_minor: 0,
    },
  ],
  late: [
    {
      loan_id: 7,
      title: "Momo",
      due_at: "2026-11-29T10:00:00Z",
      so_far_minor: 150,
      terms: {
        amount_minor: 50,
        per: "day",
        grace_days: 2,
        cap_minor: 500,
        skips_closed_days: false,
      },
    },
  ],
  receipts: [
    {
      id: 4,
      taken_at: "2026-09-21T10:00:00Z",
      total_minor: 50,
      currency: "EUR",
      method: "cash",
      lines: [{ fee_id: 11, amount_minor: 50 }],
      voided_at: null,
    },
  ],
  refunds: [],
};

describe("PatronPage, the patron's own fees", () => {
  beforeEach(() => {
    api.on(LOANS, { body: ANNAS_CARD }, "GET").on(FEES, { body: ANNAS_FEES });
  });

  it("shows the balance and each fee with its title and what was paid on it", async () => {
    await openCard();

    expect(await screen.findByText("Owed: EUR 2.50")).toBeInTheDocument();
    expect(screen.getByText("Late return of Krabat")).toBeInTheDocument();
    expect(
      screen.getByText("Charged on September 20, 2026: EUR 3.00"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("EUR 0.50 paid, EUR 2.50 left"),
    ).toBeInTheDocument();
  });

  it("shows what a late loan has built up so far under its terms", async () => {
    await openCard();

    expect(
      await screen.findByText("Built up so far: EUR 1.50"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("EUR 0.50 a day, first 2 days free, at most EUR 5.00"),
    ).toBeInTheDocument();
  });

  it("words weekly terms with one free day, no cap and closed days skipped", async () => {
    const terms = {
      amount_minor: 100,
      per: "week",
      grace_days: 1,
      cap_minor: null,
      skips_closed_days: true,
    };
    api.on(FEES, {
      body: { ...ANNAS_FEES, late: [{ ...ANNAS_FEES.late[0], terms }] },
    });
    await openCard();

    expect(
      await screen.findByText(
        "EUR 1.00 a week, first day free, closed days not counted",
      ),
    ).toBeInTheDocument();
  });

  it("words a late loan under no charge as free", async () => {
    const terms = {
      amount_minor: null,
      per: null,
      grace_days: null,
      cap_minor: null,
      skips_closed_days: false,
    };
    api.on(FEES, {
      body: { ...ANNAS_FEES, late: [{ ...ANNAS_FEES.late[0], terms }] },
    });
    await openCard();

    expect(await screen.findByText("Free")).toBeInTheDocument();
  });

  it("lists a receipt, and marks a voided refund", async () => {
    api.on(FEES, {
      body: {
        ...ANNAS_FEES,
        refunds: [
          {
            id: 2,
            fee_id: 11,
            given_at: "2026-10-01T10:00:00Z",
            amount_minor: 50,
            currency: "EUR",
            method: "transfer",
            voided_at: "2026-10-02T10:00:00Z",
          },
        ],
      },
    });
    await openCard();

    expect(
      await screen.findByText("No. 4, September 21, 2026: EUR 0.50, Cash"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "October 1, 2026: EUR 0.50 given back, Bank transfer, voided",
      ),
    ).toBeInTheDocument();
  });

  it("says a refund still due back on its fee", async () => {
    const paidBack = {
      ...ANNAS_FEES.fees[0],
      kind: "replacement",
      paid_minor: 300,
      owed_minor: 0,
      refund_due_minor: 300,
    };
    api.on(FEES, {
      body: { ...ANNAS_FEES, owed_minor: 0, fees: [paidBack] },
    });
    await openCard();

    expect(
      await screen.findByText("Replacement of Krabat"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("EUR 3.00 paid, EUR 3.00 due back"),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing owed")).toBeInTheDocument();
  });

  it("asks the patron to see the desk while a refund is due", async () => {
    const paidBack = {
      ...ANNAS_FEES.fees[0],
      kind: "replacement",
      paid_minor: 300,
      owed_minor: 0,
      refund_due_minor: 300,
    };
    api.on(FEES, { body: { ...ANNAS_FEES, fees: [paidBack] } });
    await openCard();

    expect(
      await screen.findByText("A refund is due to you. Please see the desk."),
    ).toBeInTheDocument();
  });

  it("says no refund is due where none is", async () => {
    await openCard();

    await screen.findByText("Late return of Krabat");
    expect(screen.queryByText(/A refund is due/)).toBeNull();
  });

  it("asks the patron to see the desk for a refund in German", async () => {
    const paidBack = { ...ANNAS_FEES.fees[0], refund_due_minor: 300 };
    api.on(FEES, { body: { ...ANNAS_FEES, fees: [paidBack] } });
    await openCard(Locale.de);

    expect(
      await screen.findByText(
        "Eine Erstattung steht aus. Bitte an der Theke fragen.",
      ),
    ).toBeInTheDocument();
  });

  it("writes the balance in the screen's own language", async () => {
    await openCard(Locale.de);

    expect(await screen.findByText(/^Offen: 2,50\sEUR$/)).toBeInTheDocument();
  });

  it("says to see the desk at the library's limit", async () => {
    api.on(FEES, { body: { ...ANNAS_FEES, blocked: true } });
    await openCard();

    expect(
      await screen.findByText(
        "There are fees to settle on your card. Please see the desk.",
      ),
    ).toBeInTheDocument();
  });

  it("draws no fees where the library never charged", async () => {
    api.on(FEES, { body: NO_FEES });
    await openCard();
    await waitFor(() =>
      expect(api.calls.some((call) => call.url === FEES)).toBe(true),
    );

    expect(screen.queryByRole("heading", { name: "Fees" })).toBeNull();
  });

  it("asks for the fees afresh each time the card opens, however fresh the last answer", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 60_000 } },
    });
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    const first = renderWithProviders(<PatronPage />, {
      route: "/patron",
      queryClient,
    });
    await screen.findByText("Owed: EUR 2.50");
    first.unmount();

    renderWithProviders(<PatronPage />, { route: "/patron", queryClient });

    await waitFor(() =>
      expect(api.calls.filter((call) => call.url === FEES).length).toBe(2),
    );
  });

  it("asks for the fees again after a renewal", async () => {
    api.on(RENEW_MOMO, { body: { ...OUT, renewals_left: 1 } }, "POST");
    const user = userEvent.setup();
    await openCard();
    await screen.findByText("Owed: EUR 2.50");
    const asked = api.calls.filter((call) => call.url === FEES).length;

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    await waitFor(() =>
      expect(api.calls.filter((call) => call.url === FEES).length).toBe(
        asked + 1,
      ),
    );
  });

  it("words a renewal refused at the fee limit as a visit to the desk", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "fee_blocked" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard();

    await user.click(screen.getByRole("button", { name: "Renew Momo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "There are fees to settle on your card. Please see the desk.",
    );
  });

  it("words a renewal refused at the fee limit in German", async () => {
    api.on(
      RENEW_MOMO,
      { status: 409, body: { detail: { message: "x", code: "fee_blocked" } } },
      "POST",
    );
    const user = userEvent.setup();
    await openCard(Locale.de);

    await user.click(screen.getByRole("button", { name: "Momo verlängern" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Auf dem Ausweis sind Gebühren offen. Bitte an der Theke fragen.",
    );
  });
});

describe("PatronPage, until when the card is valid", () => {
  it("says until when the card is valid where the library says so", async () => {
    api.on(ME, { body: { ...ANNA, valid_until: "2027-03-31" } });
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    expect(
      await screen.findByText("Card valid until March 31, 2027."),
    ).toBeInTheDocument();
  });

  it("says nothing of validity where the library does not", async () => {
    api.on(ME, { body: { ...ANNA, valid_until: null } });
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage();

    await screen.findByRole("heading", { name: "Hello, Anna" });
    expect(screen.queryByText(/valid until/)).toBeNull();
  });
});

/** Signed in from a kept token, Anna's contact drawn. */
async function signedIn() {
  sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
  renderPage();
  await screen.findByText("+43 664 1");
}

describe("PatronPage, the patron's own contact details", () => {
  it("shows the names on the record and the card's last four", async () => {
    await signedIn();

    expect(
      screen.getByText("Name on the record: Anna Maria Kern"),
    ).toBeInTheDocument();
    expect(screen.getByText("Card ending 4711")).toBeInTheDocument();
  });

  it("says nothing of a card whose last four the answer leaves out", async () => {
    api.on(ME, { body: { ...ANNA, card_last_four: null } });
    await signedIn();

    expect(screen.queryByText(/Card ending/)).toBeNull();
  });

  it("shows the patron's email, phone and address", async () => {
    await signedIn();

    expect(screen.getByText("Email: anna@example.org")).toBeInTheDocument();
    expect(screen.getByText("Wien")).toBeInTheDocument();
  });

  it("sends phone and address as they stand, an emptied one as none, and shows the answer", async () => {
    api.on(
      CONTACT,
      { body: { ...ANNAS_CONTACT, phone: null, street: "Lindengasse" } },
      "PATCH",
    );
    const user = userEvent.setup();
    await signedIn();

    await user.click(
      screen.getByRole("button", { name: "Change phone and address" }),
    );
    await user.clear(screen.getByLabelText("Phone"));
    await user.type(screen.getByLabelText("Street"), "Lindengasse");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Lindengasse")).toBeInTheDocument();
    expect(api.lastCall(CONTACT, "PATCH")?.body).toEqual({
      phone: null,
      street: "Lindengasse",
      house_number: null,
      postcode: null,
      city: "Wien",
    });
  });

  it("asks for a code with the new address and the current password, then shows the address waiting", async () => {
    api.on(EMAIL, { status: 202 }, "POST");
    const user = userEvent.setup();
    await signedIn();
    api.on(
      CONTACT,
      { body: { ...ANNAS_CONTACT, pending_email: "new@example.org" } },
      "GET",
    );

    await user.type(
      screen.getByLabelText("New email address"),
      "new@example.org",
    );
    await user.type(
      screen.getByLabelText("Current password"),
      "a long passphrase",
    );
    await user.click(screen.getByRole("button", { name: "Send a code" }));

    expect(
      await screen.findByText(/A code was sent to new@example.org/),
    ).toBeInTheDocument();
    expect(api.lastCall(EMAIL, "POST")?.body).toEqual({
      email: "new@example.org",
      password: "a long passphrase",
    });
  });

  it("words a wrong current password and empties the field", async () => {
    api.on(
      EMAIL,
      {
        status: 400,
        body: {
          detail: {
            message: "The current password is not right.",
            code: "wrong_password",
          },
        },
      },
      "POST",
    );
    const user = userEvent.setup();
    await signedIn();

    await user.type(
      screen.getByLabelText("New email address"),
      "new@example.org",
    );
    await user.type(screen.getByLabelText("Current password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Send a code" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The current password is not right.",
    );
    expect(screen.getByLabelText("Current password")).toHaveValue("");
  });

  it("confirms the code and shows the new address", async () => {
    api
      .on(
        CONTACT,
        { body: { ...ANNAS_CONTACT, pending_email: "new@example.org" } },
        "GET",
      )
      .on(
        CONFIRM,
        { body: { ...ANNAS_CONTACT, email: "new@example.org" } },
        "POST",
      );
    const user = userEvent.setup();
    await signedIn();

    await user.type(screen.getByLabelText("Code"), "ABCD-EFGH");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(
      await screen.findByText("Email: new@example.org"),
    ).toBeInTheDocument();
    expect(api.lastCall(CONFIRM, "POST")?.body).toEqual({ code: "ABCD-EFGH" });
  });

  it("words a code that confirms nothing", async () => {
    api
      .on(
        CONTACT,
        { body: { ...ANNAS_CONTACT, pending_email: "new@example.org" } },
        "GET",
      )
      .on(
        CONFIRM,
        {
          status: 400,
          body: { detail: "That code does not confirm an address." },
        },
        "POST",
      );
    const user = userEvent.setup();
    await signedIn();

    await user.type(screen.getByLabelText("Code"), "ABCD-EFGH");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That code does not confirm an address. Ask for a new one.",
    );
  });

  it("offers no email change where the library cannot send mail", async () => {
    api.on(
      CONTACT,
      { body: { ...ANNAS_CONTACT, email_by_code: false } },
      "GET",
    );
    await signedIn();

    expect(
      screen.getByText(
        "The library cannot send mail, so the desk changes the email address.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("New email address")).toBeNull();
  });

  it("words the contact details in German", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage(Locale.de);

    expect(await screen.findByText("Kontaktdaten")).toBeInTheDocument();
    expect(
      await screen.findByText("Ausweis endet auf 4711"),
    ).toBeInTheDocument();
  });
});

describe("PatronPage, the card on the phone and the due dates feed", () => {
  it("draws the whole card number as its bars, each run from the left of the quiet zone", async () => {
    await signedIn();

    const bars = await screen.findByRole("img", {
      name: "Barcode of card number LIB04711",
    });
    const drawn = [...bars.querySelectorAll("rect")].map((rect) => [
      rect.getAttribute("x"),
      rect.getAttribute("width"),
    ]);
    expect(drawn).toEqual([
      ["10", "2"],
      ["13", "1"],
    ]);
    expect(bars.getAttribute("viewBox")).toBe("0 0 27 40");
    expect(screen.getByText("LIB04711")).toBeInTheDocument();
  });

  it("draws each module as the most whole pixels that fit, so every bar of one width matches", async () => {
    await signedIn();

    const bars = await screen.findByRole("img", {
      name: "Barcode of card number LIB04711",
    });
    // 27 modules into 320 pixels: eleven each.
    expect(bars.getAttribute("width")).toBe("297");
  });

  it("never draws a module narrower than two pixels, however long the card", async () => {
    api.on(LIBRARY_CARD, {
      body: { card_number: "LONG", bars: Array<number>(400).fill(1) },
    });
    await signedIn();

    const bars = await screen.findByRole("img", {
      name: "Barcode of card number LONG",
    });
    expect(bars.getAttribute("width")).toBe("840");
  });

  it("shows a new feed's address once, on this page's own origin and as webcal", async () => {
    api.on(
      DUE_FEED,
      { body: { on: true, path: "/api/patron/due-dates/s3cret" } },
      "POST",
    );
    const user = userEvent.setup();
    await signedIn();

    await user.click(
      await screen.findByRole("button", { name: "Make an address" }),
    );

    expect(await screen.findByLabelText("Calendar address")).toHaveValue(
      `${window.location.origin}/api/patron/due-dates/s3cret`,
    );
    expect(
      screen.getByRole("link", { name: "Open in a calendar app" }),
    ).toHaveAttribute(
      "href",
      `webcal://${window.location.host}/api/patron/due-dates/s3cret`,
    );
  });

  it("copies the https address as its main action, the one to paste", async () => {
    api.on(
      DUE_FEED,
      { body: { on: true, path: "/api/patron/due-dates/s3cret" } },
      "POST",
    );
    const user = userEvent.setup();
    await signedIn();
    await user.click(
      await screen.findByRole("button", { name: "Make an address" }),
    );

    await user.click(
      await screen.findByRole("button", { name: "Copy the address" }),
    );

    expect(await screen.findByText("Copied.")).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe(
      `${window.location.origin}/api/patron/due-dates/s3cret`,
    );
  });

  it("drops Copied. once a new address replaces the one copied", async () => {
    let made = 0;
    api.on(
      DUE_FEED,
      () => ({
        body: { on: true, path: `/api/patron/due-dates/s3cret${++made}` },
      }),
      "POST",
    );
    const user = userEvent.setup();
    await signedIn();
    await user.click(
      await screen.findByRole("button", { name: "Make an address" }),
    );
    await user.click(
      await screen.findByRole("button", { name: "Copy the address" }),
    );
    await screen.findByText("Copied.");

    await user.click(
      screen.getByRole("button", { name: "Make a new address" }),
    );

    await waitFor(() =>
      expect(screen.getByLabelText("Calendar address")).toHaveValue(
        `${window.location.origin}/api/patron/due-dates/s3cret2`,
      ),
    );
    expect(screen.queryByText("Copied.")).toBeNull();
  });

  it("says a feed made earlier is in use without naming its address, and stops it", async () => {
    api
      .on(DUE_FEED, { body: { on: true, path: null } }, "GET")
      .on(DUE_FEED, { status: 204 }, "DELETE");
    const user = userEvent.setup();
    await signedIn();

    expect(
      await screen.findByText("A calendar address is in use."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Calendar address")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(
      await screen.findByRole("button", { name: "Make an address" }),
    ).toBeInTheDocument();
    expect(api.lastCall(DUE_FEED, "DELETE")).toBeDefined();
  });

  it("says so when the feed could not be changed", async () => {
    api.on(DUE_FEED, { status: 500, body: { detail: "boom" } }, "POST");
    const user = userEvent.setup();
    await signedIn();

    await user.click(
      await screen.findByRole("button", { name: "Make an address" }),
    );

    expect(
      await screen.findByText("Could not change it. Please try again."),
    ).toBeInTheDocument();
  });

  it("words the card and the feed in German", async () => {
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage(Locale.de);

    expect(
      await screen.findByRole("img", {
        name: "Strichcode der Ausweisnummer LIB04711",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Adresse erstellen" }),
    ).toBeInTheDocument();
  });
});

/** Lena, whom Anna answers for: one book out and one fee open. */
const LENAS = {
  currency: "EUR",
  currency_exponent: 2,
  guaranteed: [
    {
      name: "Lena",
      loans: [{ ...OUT, id: 21, title: "Jim Knopf" }],
      fees: [{ ...ANNAS_FEES.fees[0], id: 22, title: "Das Sams" }],
      owed_minor: 250,
    },
  ],
};

describe("PatronPage, those the patron answers for", () => {
  it("shows each child's open loan, open fee and what they owe", async () => {
    api.on(GUARANTEED, { body: LENAS }, "GET");
    await signedIn();

    expect(await screen.findByText("Those you answer for")).toBeInTheDocument();
    expect(screen.getByText("Lena")).toBeInTheDocument();
    expect(screen.getByText("Jim Knopf")).toBeInTheDocument();
    expect(
      screen.getByText("Late return of Das Sams: EUR 2.50 left"),
    ).toBeInTheDocument();
    expect(screen.getByText("Owed: EUR 2.50")).toBeInTheDocument();
  });

  it("says a child with nothing out and nothing owed so, in German", async () => {
    const nothing = { name: "Lena", loans: [], fees: [], owed_minor: 0 };
    api.on(GUARANTEED, { body: { ...LENAS, guaranteed: [nothing] } }, "GET");
    sessionStorage.setItem(TOKEN_KEY, "kept-jwt");
    renderPage(Locale.de);

    expect(await screen.findByText("Eigene Bürgschaften")).toBeInTheDocument();
    expect(
      screen.getByText("Nichts entliehen und nichts offen."),
    ).toBeInTheDocument();
  });

  it("draws no heading for a patron who answers for nobody", async () => {
    await signedIn();
    await waitFor(() => expect(api.lastCall(GUARANTEED)).toBeDefined());
    // The card has settled once every spinner on it is gone.
    await waitFor(() =>
      expect(screen.queryAllByLabelText("Loading...")).toEqual([]),
    );

    expect(screen.queryByText("Those you answer for")).toBeNull();
  });

  it("draws nothing at all when the answer fails", async () => {
    api.on(
      GUARANTEED,
      { status: 500, body: { detail: "Something went wrong" } },
      "GET",
    );
    await signedIn();
    await waitFor(() => expect(api.lastCall(GUARANTEED)).toBeDefined());
    await waitFor(() =>
      expect(screen.queryAllByLabelText("Loading...")).toEqual([]),
    );

    expect(screen.queryByText("Something went wrong")).toBeNull();
  });
});
