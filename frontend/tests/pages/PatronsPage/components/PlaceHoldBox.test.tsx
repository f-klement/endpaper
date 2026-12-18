/** Tests for src/pages/PatronsPage/components/PlaceHoldBox.tsx: placing a hold from a patron's record. */

import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { HoldPlacedOut } from "../../../../src/api/generated/model";
import PlaceHoldBox from "../../../../src/pages/PatronsPage/components/PlaceHoldBox";
import { DEBOUNCE_MS } from "../../../../src/pages/components/SearchBar";
import { makeBook, makeBookPage, resetIds } from "../../../factories";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const SEARCH = /\/api\/books\?/;
const PLACE = "/api/holds";
const BOOK = 21;

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
  api.on(SEARCH, {
    body: makeBookPage([makeBook({ id: BOOK, title: "Piranesi" })]),
  });
});

const QUEUED: HoldPlacedOut = {
  outcome: "hold",
  pickup_id: null,
  in_building: false,
  hold: {
    id: 9,
    state: "waiting",
    position: 3,
    placed_at: "2026-12-01T10:00:00Z",
    not_wanted_after: null,
    suspended_until: null,
  },
};

const AT_THE_LIMIT = {
  status: 409,
  body: {
    detail: {
      message: "This patron is at the limit.",
      code: "request_limit",
    },
  },
};

/** Find "Piranesi" on the record, past the search box's debounce, and press Place hold. */
async function placeOnPiranesi() {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    fireEvent.change(
      screen.getByRole("searchbox", { name: "Find a title to hold" }),
      { target: { value: "piranesi" } },
    );
    act(() => {
      vi.advanceTimersByTime(DEBOUNCE_MS);
    });
  } finally {
    vi.useRealTimers();
  }
  await screen.findByText("Piranesi");
  await userEvent
    .setup()
    .click(screen.getByRole("button", { name: "Place hold" }));
}

const placings = () =>
  api.calls.filter(
    (call) => call.url.endsWith(PLACE) && call.method === "POST",
  );

describe("PlaceHoldBox", () => {
  it("places a hold for this patron and says their place in line", async () => {
    api.on(PLACE, { status: 201, body: QUEUED }, "POST");
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin={false} />);

    await placeOnPiranesi();

    expect(
      await screen.findByText("In the queue for this title: number 3 in line."),
    ).toBeInTheDocument();
    expect(placings().map((call) => call.body)).toEqual([
      { book_id: BOOK, patron_id: 7, override_limit: false },
    ]);
  });

  it("says a copy that was in is put aside rather than queued", async () => {
    api.on(
      PLACE,
      { status: 201, body: { outcome: "pickup", pickup_id: 5, hold: null } },
      "POST",
    );
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin={false} />);

    await placeOnPiranesi();

    expect(
      await screen.findByText(
        "A copy was in, so it is put aside for collection instead.",
      ),
    ).toBeInTheDocument();
  });

  it("says a copy put aside from a reading room shelf is read in the room", async () => {
    api.on(
      PLACE,
      {
        status: 201,
        body: {
          outcome: "pickup",
          pickup_id: 5,
          hold: null,
          in_building: true,
        },
      },
      "POST",
    );
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin={false} />);

    await placeOnPiranesi();

    expect(
      await screen.findByText(
        "A copy was in, so it is put aside for collection instead, to read in the reading room.",
      ),
    ).toBeInTheDocument();
  });

  it("lets an admin past the request limit with a second placing that overrides it", async () => {
    api.on(PLACE, AT_THE_LIMIT, "POST");
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin />);
    await placeOnPiranesi();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Place anyway" }));

    await vi.waitFor(() => expect(placings()).toHaveLength(2));
    expect(placings()[1]?.body).toEqual({
      book_id: BOOK,
      patron_id: 7,
      override_limit: true,
    });
  });

  it("offers a member at the request limit no way past it", async () => {
    api.on(PLACE, AT_THE_LIMIT, "POST");
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin={false} />);

    await placeOnPiranesi();

    expect(
      await screen.findByText(
        "This patron has as many requests open as the loan rule allows.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Place anyway" }),
    ).not.toBeInTheDocument();
  });

  it("says a blocked patron is blocked, offering an admin no way past it", async () => {
    api.on(
      PLACE,
      {
        status: 409,
        body: { detail: { message: "Blocked.", code: "patron_blocked" } },
      },
      "POST",
    );
    renderWithProviders(<PlaceHoldBox patronId={7} isAdmin />);

    await placeOnPiranesi();

    expect(
      await screen.findByText(
        "This patron is blocked from borrowing. See their record.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Place anyway" }),
    ).not.toBeInTheDocument();
  });
});
