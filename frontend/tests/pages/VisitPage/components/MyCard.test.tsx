/**
 * Tests for src/pages/VisitPage/components/MyCard.tsx: a patron signs in at a
 * Lectern to read their own card, and is signed out when they close it, walk
 * away or reach the cap, with nothing of the session left in the storage of a
 * public computer.
 */

import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
  type Mock,
} from "vitest";

import {
  clearPatronToken,
  patronToken,
  setLecternToken,
} from "../../../../src/api/mutator";
import { Locale } from "../../../../src/api/generated/model";
import {
  LECTERN_PATRON_CAP_MS,
  LECTERN_PATRON_IDLE_MS,
  STILL_THERE_MS,
} from "../../../../src/lib/visit";
import MyCard from "../../../../src/pages/VisitPage/components/MyCard";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../utils";

const SIGN_IN = "/api/patron/sign-in";
const SIGN_OUT = "/api/patron/sign-out";
const ME = "/api/patron/me";
const LOANS = "/api/patron/loans";
const FEES = "/api/patron/fees";

const ANNA = {
  first_name: "Anna",
  surname: "Kern",
  card_last_four: "4711",
  password_set_at: "2026-11-20T10:00:00Z",
  password_set_via: "desk",
};

let api: MockApi;
let clearLectern: Mock<() => void>;

beforeEach(() => {
  // A Lectern woken by a touch in an earlier file swallows the next click on
  // the document (`swallowTrailingClick`, VisitPage hooks), past its unmount;
  // a touch ends that, as it does on the screen.
  fireEvent.pointerDown(document);
  clearPatronToken();
  // The client reads the browser's own path to hold the patron's token in
  // memory and to send the Lectern's token beside it.
  window.history.pushState({}, "", "/visit");
  setLecternToken("lectern");
  clearLectern = vi.fn<() => void>();
  api = mockApi()
    .on(SIGN_IN, { body: { access_token: "patron-jwt" } }, "POST")
    .on(ME, { body: ANNA })
    .on(
      LOANS,
      {
        body: {
          open: [],
          history: [],
          history_total: 0,
          history_days: 90,
          forgets_returned_loans: false,
          notices: {
            wants_pickup_mail: true,
            wants_due_soon_mail: true,
            wants_expiry_mail: true,
            wants_auto_renewal: true,
          },
          loan_limit: null,
          request_limit: null,
          refused_requests: [],
          paid_by_others: [],
          restriction: null,
        },
      },
      "GET",
    )
    .on("/api/patron/holds", { body: { waiting: [] } }, "GET")
    .on("/api/patron/list", { body: { titles: [] } }, "GET")
    .on(
      FEES,
      {
        body: {
          blocked: false,
          currency: null,
          currency_exponent: null,
          fees: [],
          late: [],
          owed_minor: 0,
          receipts: [],
          refunds: [],
        },
      },
      "GET",
    )
    .on(SIGN_OUT, { status: 204 }, "POST");
});

afterEach(() => {
  vi.useRealTimers();
  window.history.pushState({}, "", "/");
});

/** A client keeping what it fetched, as the app's does, so a missing removal shows. */
function keepingClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  });
}

function renderCard(
  options: { locale?: Locale; queryClient?: QueryClient } = {},
) {
  return renderWithProviders(<MyCard clearLectern={clearLectern} />, {
    route: "/visit",
    ...options,
  });
}

/** Open the panel and sign in, by events alone, so it runs on a fake clock too. */
function signIn(password = "a long passphrase") {
  fireEvent.click(screen.getByRole("button", { name: "My card" }));
  fireEvent.change(screen.getByLabelText("Username"), {
    target: { value: "anna.k" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: password },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

const signOuts = () =>
  api.calls.filter((call) => call.url === SIGN_OUT && call.method === "POST");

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

/** Every value both storages hold, as one text. */
function stored(): string {
  const values: string[] = [];
  for (const storage of [localStorage, sessionStorage])
    for (let at = 0; at < storage.length; at++)
      values.push(storage.getItem(storage.key(at) ?? "") ?? "");
  return values.join("\n");
}

describe("My card at a Lectern", () => {
  it("signs a patron in beside the Lectern's own token and greets them", async () => {
    renderCard();

    signIn();

    expect(
      await screen.findByRole("heading", { name: "Hello, Anna" }),
    ).toBeInTheDocument();
    const me = api.fetch.mock.calls.find(([url]) => String(url) === ME)!;
    const headers = me[1]!.headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer patron-jwt");
    expect(headers.get("X-Lectern-Token")).toBe("lectern");
  });

  it("shows the card's last four and never asks for what stands at home alone", async () => {
    renderCard();

    signIn();

    // Drawn in the same render as the card, so a contact query would be out by now.
    expect(await screen.findByText("Card ending 4711")).toBeInTheDocument();
    expect(screen.queryByText("Contact details")).toBeNull();
    const atHome = ["/contact", "/library-card", "/due-dates-feed"];
    expect(
      api.calls.filter((call) =>
        atHome.some((part) => call.url.includes(part)),
      ),
    ).toEqual([]);
  });

  it("draws no purchase suggestions where the library takes them", async () => {
    // The flags held before the first render, so the suggestions would draw
    // in the same render as the card.
    const queryClient = keepingClient();
    queryClient.setQueryData(["/api/settings/features"], {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: true,
      purchase_suggestions_taken: true,
    });
    renderCard({ queryClient });

    signIn();

    expect(await screen.findByText("Card ending 4711")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Suggest a title" }),
    ).toBeNull();
    expect(
      api.calls.filter((call) => call.url.includes("/suggestions")),
    ).toEqual([]);
  });

  it("offers no switch of the patron's mails", async () => {
    renderCard();

    signIn();

    // Drawn in the same render as the mails would be.
    expect(
      await screen.findByRole("checkbox", { name: "Forget my returned loans" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("checkbox", {
        name: "A few days before a loan is due",
      }),
    ).toBeNull();
  });

  it("writes nothing of the patron to either storage, from sign in to sign out", async () => {
    let session: string[] = [];
    const local = await writesTo(localStorage, async () => {
      session = await writesTo(sessionStorage, async () => {
        const user = userEvent.setup();
        renderCard();
        signIn();
        await screen.findByRole("heading", { name: "Hello, Anna" });
        await user.click(screen.getByRole("button", { name: "Sign out" }));
        await screen.findByRole("button", { name: "Sign in" });
      });
    });

    // What else the providers keep is theirs; what concerns a patron is
    // the token or anything naming a patron or Anna.
    expect(
      [...local, ...session].filter((write) => /patron|anna/i.test(write)),
    ).toEqual([]);
  });

  it("leaves nothing a reload could sign back in with", async () => {
    renderCard();

    signIn();
    await screen.findByRole("heading", { name: "Hello, Anna" });

    expect(patronToken()).toBe("patron-jwt");
    expect(stored()).not.toContain("patron-jwt");
  });

  it("empties the password field on a refused sign in", async () => {
    api.on(SIGN_IN, { status: 401, body: { detail: "x" } }, "POST");
    renderCard();

    signIn("wrong one");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Username or password not recognised.",
    );
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("says a resting Lectern in its own words", async () => {
    api.on(SIGN_IN, { status: 429, body: { detail: "x" } }, "POST");
    renderCard();

    signIn();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again later, or ask at the desk.",
    );
  });

  it("sends a forgotten password to the desk rather than to a reset page", () => {
    renderCard();

    fireEvent.click(screen.getByRole("button", { name: "My card" }));

    expect(
      screen.getByText("Forgot your password? Please ask at the desk."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("signs out on the server when the panel is closed", async () => {
    const queryClient = keepingClient();
    renderCard({ queryClient });
    signIn();
    await screen.findByRole("heading", { name: "Hello, Anna" });

    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    await waitFor(() => expect(patronToken()).toBeNull());
    expect(signOuts()).toHaveLength(1);
    expect(queryClient.getQueryData([ME])).toBeUndefined();
    expect(clearLectern).not.toHaveBeenCalled();
  });

  it("signs out a sign in the server answered after the panel closed", async () => {
    const answer = heldOpen();
    api.on(SIGN_IN, answer.respond, "POST");
    renderCard();
    signIn();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    answer.release({ body: { access_token: "late-jwt" } });

    await waitFor(() => expect(signOuts()).toHaveLength(1));
    await waitFor(() => expect(patronToken()).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "My card" }));
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("draws the panel in German", () => {
    renderCard({ locale: Locale.de });

    fireEvent.click(screen.getByRole("button", { name: "Mein Ausweis" }));

    expect(
      screen.getByText("Passwort vergessen? Bitte an der Theke fragen."),
    ).toBeInTheDocument();
  });

  it("asks the patron to see the desk for a refund due and never shows its figure", async () => {
    api.on(FEES, {
      body: {
        blocked: false,
        currency: "EUR",
        currency_exponent: 2,
        fees: [
          {
            id: 11,
            kind: "replacement",
            title: "Krabat",
            charged_at: "2026-09-20T10:00:00Z",
            amount_minor: 1234,
            currency: "EUR",
            late_days: null,
            charged_days: null,
            paid_minor: 1234,
            forgiven_minor: 0,
            owed_minor: 0,
            refund_due_minor: 1234,
          },
        ],
        late: [],
        owed_minor: 0,
        receipts: [],
        refunds: [],
      },
    });
    renderCard();

    signIn();

    expect(
      await screen.findByText("A refund is due to you. Please see the desk."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Charged on September 20, 2026"),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("12.34");
  });

  it("lists a refund given without its amount", async () => {
    api.on(FEES, {
      body: {
        blocked: false,
        currency: "EUR",
        currency_exponent: 2,
        fees: [],
        late: [],
        owed_minor: 0,
        receipts: [],
        refunds: [
          {
            id: 2,
            fee_id: 11,
            given_at: "2026-10-01T10:00:00Z",
            amount_minor: 1234,
            currency: "EUR",
            method: "transfer",
            voided_at: null,
          },
        ],
      },
    });
    renderCard();

    signIn();

    expect(
      await screen.findByText("October 1, 2026: a refund given, Bank transfer"),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("12.34");
  });

  it("lists a receipt that paid a fee with money due back without its total", async () => {
    answerFees({
      fees: [replacement({ refund_due_minor: 1234 })],
      receipts: [receipt(4, 1234, 11)],
    });
    renderCard();

    signIn();

    expect(
      await screen.findByText("No. 4, September 21, 2026: Cash"),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("12.34");
  });

  it("shows no amount on a fee whose refund was given in full", async () => {
    answerFees({
      fees: [replacement({ refund_due_minor: 0 })],
      refunds: [
        {
          id: 2,
          fee_id: 11,
          given_at: "2026-10-01T10:00:00Z",
          amount_minor: 1234,
          currency: "EUR",
          method: "transfer",
          voided_at: null,
        },
      ],
    });
    renderCard();

    signIn();

    expect(
      await screen.findByText("Charged on September 20, 2026"),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("12.34");
  });

  it("shows the amount of a fee with nothing due back", async () => {
    answerFees({ fees: [overdue()] });
    renderCard();

    signIn();

    expect(
      await screen.findByText("Charged on September 20, 2026: EUR 2.50"),
    ).toBeInTheDocument();
  });

  it("shows the total of a receipt that paid only a fee with nothing due back", async () => {
    answerFees({ fees: [overdue()], receipts: [receipt(5, 250, 12)] });
    renderCard();

    signIn();

    expect(
      await screen.findByText("No. 5, September 21, 2026: EUR 2.50, Cash"),
    ).toBeInTheDocument();
  });
});

/** The patron's fees in EUR, answering the card's fees request. */
function answerFees(parts: {
  fees: object[];
  receipts?: object[];
  refunds?: object[];
}) {
  api.on(FEES, {
    body: {
      blocked: false,
      currency: "EUR",
      currency_exponent: 2,
      late: [],
      owed_minor: 0,
      receipts: [],
      refunds: [],
      ...parts,
    },
  });
}

/** Fee 11: a replacement of 12.34, paid in full, for a copy later found. */
function replacement(rest: { refund_due_minor: number }) {
  return {
    id: 11,
    kind: "replacement",
    title: "Krabat",
    charged_at: "2026-09-20T10:00:00Z",
    amount_minor: 1234,
    currency: "EUR",
    late_days: null,
    charged_days: null,
    paid_minor: 1234,
    forgiven_minor: 0,
    owed_minor: 0,
    ...rest,
  };
}

/** Fee 12: an overdue fee of 2.50, paid in full, with nothing due back. */
function overdue() {
  return {
    id: 12,
    kind: "overdue",
    title: "Momo",
    charged_at: "2026-09-20T10:00:00Z",
    amount_minor: 250,
    currency: "EUR",
    late_days: 5,
    charged_days: 5,
    paid_minor: 250,
    forgiven_minor: 0,
    owed_minor: 0,
    refund_due_minor: 0,
  };
}

/** A cash receipt of `total` in EUR, its one line paying fee `feeId`. */
function receipt(id: number, total: number, feeId: number) {
  return {
    id,
    taken_at: "2026-09-21T10:00:00Z",
    total_minor: total,
    currency: "EUR",
    method: "cash",
    voided_at: null,
    lines: [{ fee_id: feeId, amount_minor: total }],
  };
}

/** Sign in on a fake clock, so the idle and the cap run on it from the sign in. */
async function signedInOnAFakeClock(queryClient?: QueryClient) {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  renderCard({ queryClient });
  signIn();
  await vi.waitFor(() =>
    expect(
      screen.getByRole("heading", { name: "Hello, Anna" }),
    ).toBeInTheDocument(),
  );
}

function pass(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe("a patron who leaves My card untouched", () => {
  it("is asked whether they are still there, then signed out and the Lectern cleared", async () => {
    const queryClient = keepingClient();
    await signedInOnAFakeClock(queryClient);

    pass(LECTERN_PATRON_IDLE_MS);
    expect(
      screen.getByRole("alertdialog", { name: "Still there?" }),
    ).toBeInTheDocument();
    pass(STILL_THERE_MS - 1);
    expect(
      screen.getByRole("alertdialog", { name: "Still there?" }),
    ).toBeInTheDocument();
    pass(1);

    await vi.waitFor(() => expect(clearLectern).toHaveBeenCalledOnce());
    expect(signOuts()).toHaveLength(1);
    expect(queryClient.getQueryData([ME])).toBeUndefined();
  });

  it("stays signed in once a touch answers the question", async () => {
    await signedInOnAFakeClock();

    pass(LECTERN_PATRON_IDLE_MS);
    fireEvent.pointerDown(document.body);
    pass(STILL_THERE_MS);

    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(signOuts()).toHaveLength(0);
    expect(
      screen.getByRole("heading", { name: "Hello, Anna" }),
    ).toBeInTheDocument();
  });

  it("is signed out at the cap however busy, and the Lectern is left as it is", async () => {
    await signedInOnAFakeClock();

    for (let used = 0; used < LECTERN_PATRON_CAP_MS; used += 60_000) {
      fireEvent.keyDown(window, { key: "a" });
      pass(60_000);
    }

    await vi.waitFor(() => expect(signOuts()).toHaveLength(1));
    expect(clearLectern).not.toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Hello, Anna" })).toBeNull();
  });
});
