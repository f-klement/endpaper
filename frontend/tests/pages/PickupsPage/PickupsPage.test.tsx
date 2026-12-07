/**
 * Tests for src/pages/PickupsPage: the fetch inbox's three lists and their
 * counts, the order each opens in, the verbs each row offers, who a copy is
 * for, a refusal worded by its code, where a Not found sent the pickup, To
 * fill and its Fill, and a put back kept for the next in line.
 */

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  getListFillableQueryKey,
  getListQueueQueryKey,
} from "../../../src/api/generated/endpoints/holds/holds";
import {
  PickupSource,
  PickupState,
  type FillableHoldOut,
  type PickupInboxEntryOut,
  type PickupOut,
} from "../../../src/api/generated/model";
import PickupsPage from "../../../src/pages/PickupsPage";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";

let api: MockApi;

const LIST = /\/api\/pickups\?/;
const FILLABLE = "/api/holds/fillable";

function entry(
  overrides: Partial<PickupInboxEntryOut> = {},
): PickupInboxEntryOut {
  return {
    id: 5,
    book_id: 11,
    title: "Piranesi",
    author: "Susanna Clarke",
    accession: "A17",
    collection: "Fiction",
    location: "Hall",
    state: PickupState.requested,
    source: PickupSource.patron,
    requested_at: "2026-11-30T10:00:00Z",
    ready_at: null,
    expires_at: null,
    surname: "Lee",
    given_names: "Ada",
    card_number: null,
    card_last_four: "7895",
    username: null,
    name: null,
    ...overrides,
  };
}

function pickup(overrides: Partial<PickupOut> = {}): PickupOut {
  return {
    id: 5,
    book_id: 11,
    state: PickupState.not_found,
    ready_at: null,
    expires_at: null,
    put_back_at: null,
    passed_on_to_book_id: null,
    held_for: null,
    ...overrides,
  };
}

function fillable(overrides: Partial<FillableHoldOut> = {}): FillableHoldOut {
  return {
    hold_id: 8,
    book_id: 11,
    title: "Piranesi",
    author: "Susanna Clarke",
    accession: "A17",
    collection: "Fiction",
    location: "Hall",
    placed_at: "2026-11-30T10:00:00Z",
    surname: "Lee",
    given_names: "Ada",
    card_number: null,
    card_last_four: "7895",
    in_building: false,
    ...overrides,
  };
}

/** Open To fill, whose list reads `/api/holds/fillable`. */
async function openToFill() {
  renderWithProviders(<PickupsPage />);
  await userEvent
    .setup()
    .click(await screen.findByRole("tab", { name: /To fill/ }));
}

/** The buttons the one row on the list offers, by name. */
function verbs() {
  return within(screen.getByRole("listitem"))
    .getAllByRole("button")
    .map((button) => button.textContent);
}

const listCalls = () =>
  api.calls.filter((call) => LIST.test(call.url) && call.method === "GET");
const countCalls = () =>
  api.calls.filter((call) => call.url.includes("/api/pickups/counts"));

beforeEach(() => {
  api = mockApi();
  api.on("/api/pickups/counts", {
    body: { to_fetch: 2, on_the_counter: 1, to_put_back: 0, to_fill: 1 },
  });
  api.on(LIST, { body: [entry()] });
  api.on("/api/loans/requests", { body: [] });
});

describe("PickupsPage", () => {
  it("names each list with how many wait on it", async () => {
    renderWithProviders(<PickupsPage />);

    expect(
      await screen.findByRole("tab", { name: "To fetch (2)" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(
      screen.getByRole("tab", { name: "On the counter (1)" }),
    ).toBeVisible();
    expect(screen.getByRole("tab", { name: "To put back (0)" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "To fill (1)" })).toBeVisible();
  });

  it("says the list shows its first rows where its tab counts more", async () => {
    renderWithProviders(<PickupsPage />);

    expect(await screen.findByText("Showing the first 1 of 2.")).toBeVisible();
  });

  it("says nothing of a cut where the list holds every row its tab counts", async () => {
    api.on("/api/pickups/counts", {
      body: { to_fetch: 1, on_the_counter: 1, to_put_back: 0, to_fill: 1 },
    });
    renderWithProviders(<PickupsPage />);

    await screen.findByRole("tab", { name: "To fetch (1)" });
    await screen.findByText("Piranesi");
    expect(screen.queryByText(/Showing the first/)).not.toBeInTheDocument();
  });

  it("opens on the copies to fetch in shelf order", async () => {
    renderWithProviders(<PickupsPage />);

    await screen.findByText("Piranesi");
    expect(listCalls()[0]!.url).toContain("tab=to_fetch");
    expect(screen.getByRole("button", { name: "By shelf" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("orders the counter by surname until another order is chosen", async () => {
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("tab", { name: /On the counter/ }),
    );

    expect(screen.getByRole("button", { name: "By surname" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "By shelf" }));
    await waitFor(() =>
      expect(listCalls().at(-1)!.url).toMatch(/tab=on_the_counter.*sort=shelf/),
    );
  });

  it("offers fetch, ready, not found and cancel on a copy asked for", async () => {
    renderWithProviders(<PickupsPage />);
    await screen.findByText("Piranesi");

    expect(verbs()).toEqual(["Fetch", "Ready", "Not found", "Cancel"]);
  });

  it("offers no second fetch on a copy being fetched", async () => {
    api.on(LIST, { body: [entry({ state: PickupState.fetching })] });
    renderWithProviders(<PickupsPage />);

    expect(await screen.findByText("Being fetched")).toBeInTheDocument();
    expect(verbs()).toEqual(["Ready", "Not found", "Cancel"]);
  });

  it("offers only cancel on the counter", async () => {
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    api.on(LIST, {
      body: [
        entry({
          state: PickupState.ready,
          ready_at: "2026-12-01T10:00:00Z",
          expires_at: "2026-12-08T17:00:00Z",
        }),
      ],
    });
    await user.click(
      await screen.findByRole("tab", { name: /On the counter/ }),
    );

    expect(await screen.findByText(/Ready until/)).toBeInTheDocument();
    expect(verbs()).toEqual(["Cancel"]);
  });

  it("offers only put back on the list to put back", async () => {
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    api.on(LIST, { body: [entry({ state: PickupState.cancelled })] });
    await user.click(await screen.findByRole("tab", { name: /To put back/ }));

    await waitFor(() => expect(verbs()).toEqual(["Put back"]));
  });

  it("names a patron with the last four digits of the card", async () => {
    renderWithProviders(<PickupsPage />);

    expect(await screen.findByText("Lee, Ada")).toBeInTheDocument();
    expect(screen.getByText(/Card ending 7895/)).toBeInTheDocument();
  });

  it("names a member's own request by username", async () => {
    api.on(LIST, {
      body: [
        entry({
          surname: null,
          given_names: null,
          card_last_four: null,
          username: "kim",
        }),
      ],
    });
    renderWithProviders(<PickupsPage />);

    expect(await screen.findByText("kim")).toBeInTheDocument();
  });

  it("sends fetch for the row pressed and asks the list and counts again", async () => {
    api.on(
      "/api/pickups/5/fetch",
      { body: pickup({ state: PickupState.fetching }) },
      "POST",
    );
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await screen.findByText("Piranesi");
    const lists = listCalls().length;
    const counts = countCalls().length;
    await user.click(screen.getByRole("button", { name: "Fetch" }));

    expect(api.lastCall("/api/pickups/5/fetch", "POST")).toBeDefined();
    await waitFor(() => {
      expect(listCalls().length).toBeGreaterThan(lists);
      expect(countCalls().length).toBeGreaterThan(counts);
    });
  });

  it("holds the row's buttons while its verb is on its way", async () => {
    const answer = heldOpen();
    api.on("/api/pickups/5/fetch", answer.respond, "POST");
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Fetch" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled(),
    );
    await act(async () =>
      answer.release({ body: pickup({ state: PickupState.fetching }) }),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled(),
    );
  });

  it("drops a title's holds queue and the To fill list after a not found, which may release a hold", async () => {
    api.on("/api/pickups/5/not-found", { body: pickup() }, "POST");
    const { queryClient } = renderWithProviders(<PickupsPage />);
    const keys = [
      getListQueueQueryKey({ book_id: 11 }),
      getListFillableQueryKey(),
    ];
    for (const key of keys) {
      queryClient.setQueryDefaults(key, { gcTime: Infinity });
      queryClient.setQueryData(key, []);
    }
    const user = userEvent.setup();
    await screen.findByText("Piranesi");
    await user.click(screen.getByRole("button", { name: "Not found" }));

    await waitFor(() =>
      expect(
        keys.map((key) => queryClient.getQueryState(key)?.isInvalidated),
      ).toEqual([true, true]),
    );
  });

  it("words a refusal by its code", async () => {
    api.on(
      "/api/pickups/5/fetch",
      { status: 409, body: { detail: { message: "x", code: "not_to_fetch" } } },
      "POST",
    );
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Fetch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Somebody is fetching this copy already, or it is no longer to fetch.",
    );
  });

  it("says another copy is to fetch when not found passed the pickup on", async () => {
    api.on(
      "/api/pickups/5/not-found",
      { body: pickup({ passed_on_to_book_id: 12 }) },
      "POST",
    );
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Not found" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Not found. Another copy is in, and is now to fetch.",
    );
  });

  it("says no other copy is in when not found passed nothing on", async () => {
    api.on("/api/pickups/5/not-found", { body: pickup() }, "POST");
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Not found" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Not found, and no other copy is in.",
    );
  });

  it("links back to the desk off a station", async () => {
    renderWithProviders(<PickupsPage />);

    expect(
      await screen.findByRole("link", { name: "Back to the desk" }),
    ).toHaveAttribute("href", "/desk");
  });

  it("draws no way back to the desk at a station", async () => {
    renderWithProviders(<PickupsPage atStation />);
    await screen.findByText("Piranesi");

    expect(screen.queryByRole("link", { name: "Back to the desk" })).toBeNull();
  });
});

describe("To fill", () => {
  beforeEach(() => {
    api.on(FILLABLE, { body: [fillable()] });
  });

  it("lists a title with a copy in by the first in line's last four digits and offers Fill", async () => {
    await openToFill();

    expect(await screen.findByText("Lee, Ada")).toBeInTheDocument();
    expect(screen.getByText(/Card ending 7895/)).toBeInTheDocument();
    expect(verbs()).toEqual(["Fill"]);
  });

  it("reads no pickup list and offers no order on To fill", async () => {
    await openToFill();
    await screen.findByRole("button", { name: "Fill" });
    const before = listCalls().length;

    expect(screen.queryByRole("group", { name: "Order" })).toBeNull();
    expect(listCalls()).toHaveLength(before);
  });

  it("fills the row pressed once and says who the copy is held for, with Ready", async () => {
    api.on(
      "/api/holds/8/fill",
      { body: { pickup_id: 3, surname: "Lee", initial: "A" } },
      "POST",
    );
    await openToFill();
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Fill" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Put the copy aside for collection: held for LEE, A.",
    );
    expect(screen.getByRole("button", { name: "Ready" })).toBeVisible();
    expect(
      api.calls.filter((call) => call.url.includes("/api/holds/8/fill")),
    ).toHaveLength(1);
  });

  it("words a Fill refused because the hold no longer waits", async () => {
    api.on(
      "/api/holds/8/fill",
      { status: 409, body: { detail: { message: "x", code: "not_waiting" } } },
      "POST",
    );
    await openToFill();
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Fill" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This hold no longer waits: it was filled, cancelled or ran out.",
    );
  });

  it("words a Fill refused because no copy is in any more", async () => {
    api.on(
      "/api/holds/8/fill",
      { status: 409, body: { detail: { message: "x", code: "nothing_in" } } },
      "POST",
    );
    await openToFill();
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Fill" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No copy of this title is in any more.",
    );
  });

  it("marks a copy on a reading room shelf", async () => {
    api.on(FILLABLE, { body: [fillable({ in_building: true })] });
    await openToFill();

    expect(
      await screen.findByText("Fiction · Hall · Reading room · No. A17"),
    ).toBeInTheDocument();
  });

  it("says nothing is to fill when no title waits with a copy in", async () => {
    api.on(FILLABLE, { body: [] });
    await openToFill();

    expect(await screen.findByText("Nothing to fill.")).toBeInTheDocument();
  });
});

describe("a put back kept for the next in line", () => {
  it("says who the copy is held for instead, with Ready", async () => {
    api.on(LIST, { body: [entry({ state: PickupState.cancelled })] });
    api.on(
      "/api/pickups/5/put-back",
      {
        body: pickup({
          state: PickupState.cancelled,
          put_back_at: "2026-12-02T10:00:00Z",
          held_for: {
            pickup_id: 6,
            surname: "Okafor",
            initial: null,
            in_building: false,
          },
        }),
      },
      "POST",
    );
    renderWithProviders(<PickupsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: /To put back/ }));
    await user.click(await screen.findByRole("button", { name: "Put back" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Put the copy aside for collection: held for OKAFOR.",
    );
    expect(screen.getByRole("button", { name: "Ready" })).toBeVisible();
  });
});
