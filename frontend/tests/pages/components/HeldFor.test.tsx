/** Tests for src/pages/components/HeldFor.tsx: a copy put aside for the next in line, and its Ready. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { PickupState, type PickupOut } from "../../../src/api/generated/model";
import { HeldFor } from "../../../src/pages/components";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

const HELD = {
  pickup_id: 3,
  surname: "Lindqvist",
  initial: "A",
  in_building: false,
};

function ready(overrides: Partial<PickupOut> = {}): PickupOut {
  return {
    id: 3,
    book_id: 1,
    state: PickupState.ready,
    ready_at: "2026-12-02T10:00:00Z",
    expires_at: "2026-12-09T10:00:00Z",
    put_back_at: null,
    passed_on_to_book_id: null,
    held_for: null,
    ...overrides,
  };
}

const readyCalls = () =>
  api.calls.filter((call) => call.url.includes("/api/pickups/3/ready"));

beforeEach(() => {
  api = mockApi();
});

describe("HeldFor", () => {
  it("names the patron by the slip's form alone", () => {
    renderWithProviders(<HeldFor held={HELD} />);

    expect(screen.getByRole("status")).toHaveTextContent(
      "Put the copy aside for collection: held for LINDQVIST, A.",
    );
  });

  it("says a copy on a reading room shelf is read in the room", () => {
    renderWithProviders(<HeldFor held={{ ...HELD, in_building: true }} />);

    expect(screen.getByRole("status")).toHaveTextContent(
      "held for LINDQVIST, A. It is to be read in the reading room: lent for the day once collected.",
    );
  });

  it("sends Ready once and shows the date the copy waits until in its place", async () => {
    api.on("/api/pickups/3/ready", { body: ready() }, "POST");
    renderWithProviders(<HeldFor held={HELD} />);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Ready" }));

    expect(await screen.findByText(/^Ready until /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ready" })).toBeNull();
    expect(readyCalls()).toHaveLength(1);
  });

  it("words a Ready refused because the pickup closed meanwhile", async () => {
    api.on(
      "/api/pickups/3/ready",
      { status: 409, body: { detail: { message: "x", code: "not_live" } } },
      "POST",
    );
    renderWithProviders(<HeldFor held={HELD} />);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Ready" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This pickup is already closed.",
    );
  });
});
