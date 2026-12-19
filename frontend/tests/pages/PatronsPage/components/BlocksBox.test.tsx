/** Tests for src/pages/PatronsPage/components/BlocksBox.tsx: the blocks on a patron's record. */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  Locale,
  type PatronBlockOut,
  type RestrictionOut,
} from "../../../../src/api/generated/model";
import { numericDate } from "../../../../src/lib/date";
import BlocksBox from "../../../../src/pages/PatronsPage/components/BlocksBox";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const BLOCKS = "/api/patron-records/7/blocks";
const REASON = "Reason, for staff";
const MESSAGE = "Message the patron reads at sign in (optional)";
const LAST_DAY = "Last day (blank to block until lifted)";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

function block(overrides: Partial<PatronBlockOut> = {}): PatronBlockOut {
  return {
    id: 3,
    kind: "manual",
    reason: "Damaged two books.",
    message: "Please see the desk.",
    ends_on: "2027-01-31",
    holds: true,
    placed_by: "desk",
    placed_at: "2026-12-01T10:00:00Z",
    lifted_at: null,
    lifted_by: null,
    ...overrides,
  };
}

function renderBlocks(
  blocks: PatronBlockOut[],
  restriction: RestrictionOut | null = null,
  locale: Locale = Locale.en,
  isAdmin = false,
) {
  return renderWithProviders(
    <BlocksBox
      patronId={7}
      restriction={restriction}
      blocks={blocks}
      isAdmin={isAdmin}
    />,
    { locale },
  );
}

describe("BlocksBox", () => {
  it("shows a block with its reach, its reason, what the patron reads and who placed it", () => {
    renderBlocks([block()]);

    const through = numericDate("2027-01-31", Locale.en);
    expect(screen.getByText(`Block, through ${through}`)).toBeInTheDocument();
    expect(screen.getByText("Damaged two books.")).toBeInTheDocument();
    expect(
      screen.getByText("The patron reads: Please see the desk."),
    ).toBeInTheDocument();
    expect(screen.getByText(/^desk, /)).toBeInTheDocument();
  });

  it("labels a suspension as one, with its reach", () => {
    renderBlocks([
      block({
        kind: "suspension",
        reason: "Days late: 5. Due: 2027-01-20.",
        message: null,
        placed_by: null,
      }),
    ]);

    const through = numericDate("2027-01-31", Locale.en);
    expect(
      screen.getByText(`Suspension, through ${through}`),
    ).toBeInTheDocument();
  });

  it("words a suspension's days late and due date, and a declare lost's, in the viewer's language", () => {
    renderBlocks([
      block({
        id: 1,
        kind: "suspension",
        reason: "Days late: 5. Due: 2027-01-20.",
        message: null,
        placed_by: null,
      }),
      block({
        id: 2,
        kind: "suspension",
        reason: "Declared lost.",
        message: null,
        placed_by: null,
      }),
    ]);

    const due = numericDate("2027-01-20", Locale.en);
    expect(screen.getByText(`Days late: 5, due ${due}`)).toBeInTheDocument();
    expect(screen.getByText("Declared lost")).toBeInTheDocument();
  });

  it("shows a suspension's reason in neither shape as written", () => {
    renderBlocks([
      block({
        kind: "suspension",
        reason: "Restored by hand",
        message: null,
        placed_by: null,
      }),
    ]);

    expect(screen.getByText("Restored by hand")).toBeInTheDocument();
  });

  it("says the block in force until its last day", () => {
    renderBlocks([block()], {
      kind: "manual",
      ends_on: "2027-01-31",
      message: null,
    });

    expect(screen.getByRole("status")).toHaveTextContent(
      `Blocked from borrowing through ${numericDate("2027-01-31", Locale.en)}.`,
    );
  });

  it("says an overdue block holds while loans are overdue, with nothing to lift", () => {
    renderBlocks([], { kind: "overdue", ends_on: null, message: null });

    expect(screen.getByRole("status")).toHaveTextContent(
      "Blocked from borrowing while loans are overdue.",
    );
    expect(screen.queryByRole("button", { name: "Lift" })).toBeNull();
  });

  it("says nothing is in force with no block", () => {
    renderBlocks([]);

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByText("No blocks.")).toBeInTheDocument();
  });

  it("says on the reason that the patron may ask to read it", () => {
    renderBlocks([]);

    expect(
      screen.getByRole("textbox", { name: REASON }),
    ).toHaveAccessibleDescription("The patron may ask to read this.");
  });

  it("places a block trimmed, a blank last day sent as until lifted", async () => {
    api.on(BLOCKS, { status: 201, body: block() }, "POST");
    renderBlocks([]);

    fireEvent.change(screen.getByRole("textbox", { name: REASON }), {
      target: { value: "  Damaged two books.  " },
    });
    fireEvent.change(screen.getByRole("textbox", { name: MESSAGE }), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Place the block" }));

    await waitFor(() =>
      expect(api.lastCall(BLOCKS, "POST")?.body).toEqual({
        reason: "Damaged two books.",
        message: null,
        ends_on: null,
      }),
    );
  });

  it("sends the message and the last day typed", async () => {
    api.on(BLOCKS, { status: 201, body: block() }, "POST");
    renderBlocks([]);

    fireEvent.change(screen.getByRole("textbox", { name: REASON }), {
      target: { value: "Damaged two books." },
    });
    fireEvent.change(screen.getByRole("textbox", { name: MESSAGE }), {
      target: { value: "Please see the desk." },
    });
    fireEvent.change(screen.getByLabelText(LAST_DAY), {
      target: { value: "2027-01-31" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Place the block" }));

    await waitFor(() =>
      expect(api.lastCall(BLOCKS, "POST")?.body).toEqual({
        reason: "Damaged two books.",
        message: "Please see the desk.",
        ends_on: "2027-01-31",
      }),
    );
  });

  it("sends no block without a reason", () => {
    renderBlocks([]);

    fireEvent.change(screen.getByRole("textbox", { name: REASON }), {
      target: { value: "   " },
    });

    expect(
      screen.getByRole("button", { name: "Place the block" }),
    ).toBeDisabled();
  });

  it("lifts a block in force only once confirmed, keeping it", async () => {
    api.on(`${BLOCKS}/3/lift`, { status: 200, body: block() }, "POST");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderBlocks([block()]);

    fireEvent.click(screen.getByRole("button", { name: "Lift" }));
    expect(api.lastCall(`${BLOCKS}/3/lift`, "POST")).toBeUndefined();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Lift" }));
    await waitFor(() =>
      expect(api.lastCall(`${BLOCKS}/3/lift`, "POST")).toBeDefined(),
    );
    expect(api.lastCall(`${BLOCKS}/3`, "DELETE")).toBeUndefined();
  });

  it("marks a lifted block ended, with who lifted it, and offers no lift", () => {
    renderBlocks([
      block({
        holds: false,
        lifted_at: "2026-12-05T10:00:00Z",
        lifted_by: "clerk",
      }),
    ]);

    expect(screen.getByText(/\. Ended$/)).toBeInTheDocument();
    expect(
      screen.getByText(
        `Lifted by clerk, ${numericDate("2026-12-05T10:00:00Z", Locale.en)}`,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lift" })).toBeNull();
  });

  it("says when a block was lifted, without a lifter, once that member is deleted", () => {
    renderBlocks([
      block({
        holds: false,
        lifted_at: "2026-12-05T10:00:00Z",
        lifted_by: null,
      }),
    ]);

    expect(
      screen.getByText(
        `Lifted ${numericDate("2026-12-05T10:00:00Z", Locale.en)}`,
      ),
    ).toBeInTheDocument();
  });

  it("offers a member no way to delete a block", () => {
    renderBlocks([block({ holds: false })]);

    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
  });

  it("deletes a block for an admin only once confirmed", async () => {
    api.on(`${BLOCKS}/3`, { status: 204 }, "DELETE");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderBlocks([block({ holds: false })], null, Locale.en, true);

    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(api.lastCall(`${BLOCKS}/3`, "DELETE")).toBeUndefined();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() =>
      expect(api.lastCall(`${BLOCKS}/3`, "DELETE")).toBeDefined(),
    );
  });

  it("shows the refusal when a block is not saved", async () => {
    api.on(BLOCKS, { status: 500, body: { detail: "Broken" } }, "POST");
    renderBlocks([]);

    fireEvent.change(screen.getByRole("textbox", { name: REASON }), {
      target: { value: "Damaged two books." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Place the block" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("says the block in force in German", () => {
    renderBlocks(
      [],
      { kind: "manual", ends_on: null, message: null },
      Locale.de,
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "Für Ausleihen gesperrt, bis die Sperre aufgehoben wird.",
    );
  });
});
