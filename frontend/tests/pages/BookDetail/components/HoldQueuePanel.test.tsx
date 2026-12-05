/** Tests for src/pages/BookDetail/components/HoldQueuePanel.tsx: a title's queue on the book page. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type HoldQueueEntryOut,
} from "../../../../src/api/generated/model";
import { ApiError } from "../../../../src/api/mutator";
import HoldQueuePanel from "../../../../src/pages/BookDetail/components/HoldQueuePanel";
import type { UseBookQueueResult } from "../../../../src/pages/BookDetail/hooks";
import { renderLocalised } from "../../../utils";

function entry(overrides: Partial<HoldQueueEntryOut> = {}): HoldQueueEntryOut {
  return {
    id: 4,
    position: 1,
    source: "desk",
    placed_at: "2026-11-30T10:00:00Z",
    not_wanted_after: null,
    suspended_until: null,
    surname: "Lovelace",
    given_names: "Ada",
    card_last_four: "6789",
    card_number: null,
    ...overrides,
  };
}

function queue(
  entries: HoldQueueEntryOut[],
  cancel = vi.fn<(holdId: number) => void>(),
): UseBookQueueResult {
  return {
    entries,
    cancel,
    cancellingId: null,
    error: null,
    cancelError: null,
  };
}

describe("HoldQueuePanel", () => {
  it("shows a member each patron in line by name and the card's last four alone", () => {
    renderLocalised(<HoldQueuePanel queue={queue([entry()])} />);

    expect(
      screen.getByText("1. Lovelace, Ada, Card ending 6789", { exact: false }),
    ).toBeInTheDocument();
  });

  it("shows an admin the whole card the server sends", () => {
    renderLocalised(
      <HoldQueuePanel queue={queue([entry({ card_number: "41234567895" })])} />,
    );

    expect(
      screen.getByText("1. Lovelace, Ada, 41234567895", { exact: false }),
    ).toBeInTheDocument();
  });

  it("cancels a hold only on the second tap, once", async () => {
    const cancel = vi.fn<(holdId: number) => void>();
    renderLocalised(<HoldQueuePanel queue={queue([entry()], cancel)} />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Cancel hold" }));
    expect(cancel).not.toHaveBeenCalled();
    await user.click(
      screen.getByRole("button", { name: "Cancel this hold for good" }),
    );

    expect(cancel.mock.calls).toEqual([[4]]);
  });

  it("words a cancel refused because the hold no longer waits, not as a queue that failed to load", () => {
    const refused = new ApiError("English.", 409, undefined, "not_waiting");
    renderLocalised(
      <HoldQueuePanel queue={{ ...queue([]), cancelError: refused }} />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This hold no longer waits: it was filled, cancelled or ran out.",
    );
    expect(screen.queryByText("Could not load the queue.")).toBeNull();
  });

  it("words a refused cancel in German", () => {
    const refused = new ApiError("English.", 409, undefined, "not_waiting");
    renderLocalised(
      <HoldQueuePanel queue={{ ...queue([]), cancelError: refused }} />,
      { locale: Locale.de },
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Diese Vormerkung wartet nicht mehr: bedient, aufgehoben oder abgelaufen.",
    );
  });
});
