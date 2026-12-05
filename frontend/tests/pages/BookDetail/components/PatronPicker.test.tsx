/**
 * Tests for src/pages/BookDetail/components/PatronPicker.tsx: the loan form's
 * two doors to the patron register, finding somebody and registering somebody,
 * an admin's and a member's at the desk.
 */

import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Locale } from "../../../../src/api/generated/model";
import PatronPicker, {
  type PatronDoors,
  type PickedPatron,
} from "../../../../src/pages/BookDetail/components/PatronPicker";
import { DEBOUNCE_MS } from "../../../../src/pages/components/SearchBar";
import { makePatron, resetIds } from "../../../factories";
import {
  expectRequest,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../utils";

const SEARCH = "/api/patrons/search";

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
});

function renderPicker(
  picked: PickedPatron | null = null,
  locale: Locale = Locale.en,
  doors: PatronDoors = "register",
) {
  const onPick = vi.fn<(picked: PickedPatron | null) => void>();
  renderWithProviders(
    <PatronPicker doors={doors} picked={picked} onPick={onPick} />,
    { locale },
  );
  return { onPick };
}

/**
 * Type a term and let the search box's debounce run out on a clock of the
 * step's own. `fireEvent`, because `user-event` schedules its own async work
 * and deadlocks against fake timers. Real timers are back before the request
 * runs.
 */
function searchFor(term: string) {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    fireEvent.change(
      screen.getByRole("searchbox", { name: "Search patrons" }),
      {
        target: { value: term },
      },
    );
    act(() => {
      vi.advanceTimersByTime(DEBOUNCE_MS);
    });
  } finally {
    vi.useRealTimers();
  }
}

async function openFind() {
  await userEvent
    .setup()
    .click(screen.getByRole("button", { name: "Existing patron" }));
}

describe("PatronPicker", () => {
  it("offers two doors: somebody registered, and somebody new", () => {
    renderPicker();

    expect(
      screen.getByRole("button", { name: "Existing patron" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "New patron" }),
    ).toBeInTheDocument();
  });

  it("asks the register nothing until a term is typed", async () => {
    renderPicker();

    await openFind();

    expect(
      screen.getByText(
        "Search by name, email or card number to find a patron.",
      ),
    ).toBeInTheDocument();
    // Nothing but the library mode flag, read to know whether the register
    // form offers fee terms; the categories wait for that form to open.
    expect(
      api.calls.filter((call) => call.url !== "/api/settings/features"),
    ).toEqual([]);
  });

  it("sends what was typed in one field, in the body and capped", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderPicker();
    await openFind();

    searchFor("ada");

    await screen.findByText("Ada Lovelace");
    expect(expectRequest(api, SEARCH, "POST")).toEqual({
      url: expect.not.stringContaining("ada"),
      method: "POST",
      body: { q: "ada", limit: 50 },
    });
  });

  it("picks the patron a search found", async () => {
    const found = makePatron({ surname: "Ode", given_names: "Kim" });
    api.on(SEARCH, { body: [found] }, "POST");
    const { onPick } = renderPicker();
    await openFind();
    searchFor("kim");

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: /Kim Ode/ }));

    expect(onPick).toHaveBeenCalledWith({
      patron: found,
      today: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
    });
  });

  it("says no patron matches rather than showing an empty box", async () => {
    api.on(SEARCH, { body: [] }, "POST");
    renderPicker();
    await openFind();

    searchFor("zzz");

    expect(
      await screen.findByText("No patron matches that search."),
    ).toBeInTheDocument();
  });

  it("says a match's registration has lapsed, in words", async () => {
    api.on(
      SEARCH,
      { body: [makePatron({ expires_on: "2001-02-03" })] },
      "POST",
    );
    renderPicker();
    await openFind();

    searchFor("ada");

    expect(
      await screen.findByText(/^Registration expired on/),
    ).toBeInTheDocument();
  });

  it("registers a new patron and picks the record the server stored", async () => {
    const stored = makePatron({
      id: 41,
      surname: "Lee",
      given_names: "Pat",
      card_number: "C1",
    });
    api.on("/api/patrons", { status: 201, body: stored }, "POST");
    const { onPick } = renderPicker();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lee");
    await user.type(screen.getByLabelText(/^Card number/), "C1");
    await user.click(screen.getByRole("button", { name: "Register" }));

    await vi.waitFor(() =>
      expect(onPick).toHaveBeenCalledWith({
        patron: stored,
        today: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      }),
    );
  });

  it("keeps the form open on the server's refusal and picks nobody", async () => {
    api.on(
      "/api/patrons",
      {
        status: 409,
        body: { detail: "Another patron already carries this card number." },
      },
      "POST",
    );
    const { onPick } = renderPicker();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lee");
    await user.type(screen.getByLabelText(/^Card number/), "C1");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(
      await screen.findByText(
        "Another patron already carries this card number.",
      ),
    ).toBeInTheDocument();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("shows the picked patron with their card and offers another choice", async () => {
    const { onPick } = renderPicker({
      patron: makePatron({
        surname: "Ode",
        given_names: "Kim",
        card_number: "K7",
      }),
      today: "2026-11-20",
    });

    expect(screen.getByText("Kim Ode")).toBeInTheDocument();
    expect(screen.getByText("Card K7")).toBeInTheDocument();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Choose another" }));
    expect(onPick).toHaveBeenCalledWith(null);
  });

  it("says the picked patron's registration has lapsed, judged on the day it was picked", () => {
    renderPicker({
      patron: makePatron({ expires_on: "2026-11-19" }),
      today: "2026-11-20",
    });

    expect(
      screen.getByText("Registration expired on 11/19/2026"),
    ).toBeInTheDocument();
  });

  it("offers the two doors in formal German", () => {
    renderPicker(null, Locale.de);

    expect(
      screen.getByRole("button", { name: "Bereits angemeldet" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Neuanmeldung" }),
    ).toBeInTheDocument();
  });
});

describe("PatronPicker at a member's desk", () => {
  const FIND = "/api/patron-search";
  const REGISTER = "/api/patron-registrations";

  it("finds through the desk's search and shows the card's tail alone", async () => {
    const found = {
      id: 41,
      surname: "Ode",
      given_names: "Kim",
      card_last_four: "0042",
      expires_on: null,
    };
    api.on(FIND, { body: { patrons: [found], more: false } }, "POST");
    const { onPick } = renderPicker(null, Locale.en, "desk");
    await openFind();
    searchFor("kim");

    const row = await screen.findByRole("button", { name: /Kim Ode/ });
    expect(row).toHaveTextContent("0042");
    await userEvent.setup().click(row);

    expect(onPick).toHaveBeenCalledWith({
      patron: found,
      today: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
    });
    expect(api.calls.some((call) => call.url === SEARCH)).toBe(false);
  });

  it("registers at the desk's door and picks the patron it answers with", async () => {
    const stored = {
      id: 42,
      surname: "Lee",
      given_names: null,
      card_number: "C1",
      expires_on: null,
    };
    api.on(REGISTER, { status: 201, body: stored }, "POST");
    const { onPick } = renderPicker(null, Locale.en, "desk");
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lee");
    await user.click(screen.getByRole("button", { name: "Register" }));

    await vi.waitFor(() =>
      expect(onPick).toHaveBeenCalledWith({
        patron: stored,
        today: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      }),
    );
    expect(api.calls.some((call) => call.url === "/api/patrons")).toBe(false);
  });

  it("hints at the desk search's own matches, never at email", async () => {
    renderPicker(null, Locale.en, "desk");

    await openFind();

    expect(
      screen.getByText(
        "Search by name, by the whole card number or by its last four characters.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/email/i)).toBeNull();
  });

  it("offers a member no fee terms and never asks for the categories", async () => {
    renderPicker(null, Locale.en, "desk");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "New patron" }));

    expect(screen.getByLabelText("Surname")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(
      api.calls.some((call) => call.url.startsWith("/api/fees/categories")),
    ).toBe(false);
  });
});
