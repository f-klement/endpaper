/** Tests for src/pages/BookDetail/components/CopyLossPanel.tsx. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { OwnershipStatus } from "../../../../src/api/generated/model";
import CopyLossPanel from "../../../../src/pages/BookDetail/components/CopyLossPanel";
import type { UseCopyLossResult } from "../../../../src/pages/hooks";
import { makeBook, makeLoan } from "../../../factories";
import { renderLocalised } from "../../../utils";

function loss(overrides: Partial<UseCopyLossResult> = {}): UseCopyLossResult {
  return {
    busyIds: new Set(),
    settled: new Map(),
    markLost: vi.fn<(bookId: number) => void>(),
    markFound: vi.fn<(bookId: number) => void>(),
    error: null,
    ...overrides,
  };
}

describe("CopyLossPanel", () => {
  it("marks an owned copy on the shelf lost", async () => {
    const given = loss();
    renderLocalised(<CopyLossPanel book={makeBook({ id: 7 })} loss={given} />);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Mark lost" }));

    expect(given.markLost).toHaveBeenCalledExactlyOnceWith(7);
  });

  it("reads a copy with no ownership recorded as owned", () => {
    renderLocalised(
      <CopyLossPanel book={makeBook({ ownership: undefined })} loss={loss()} />,
    );

    expect(screen.getByRole("button", { name: "Mark lost" })).toBeEnabled();
  });

  it("offers no mark lost on a copy out on loan", () => {
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ active_loan: makeLoan() })}
        loss={loss()}
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("offers no mark lost on a copy that is not owned", () => {
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ ownership: OwnershipStatus.not_owned })}
        loss={loss()}
      />,
    );

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("finds a lost copy once confirmed and offers no mark lost on it", async () => {
    const given = loss();
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ id: 7, ownership: OwnershipStatus.lost })}
        loss={given}
      />,
    );
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Found" }));
    const dialog = screen.getByRole("dialog", { name: "Found this copy?" });
    await user.click(within(dialog).getByRole("button", { name: "Found" }));

    expect(given.markFound).toHaveBeenCalledExactlyOnceWith(7);
    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("sends nothing on Found until it is confirmed", async () => {
    const given = loss();
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ id: 7, ownership: OwnershipStatus.lost })}
        loss={given}
      />,
    );

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Found" }));

    expect(
      screen.getByRole("dialog", { name: "Found this copy?" }),
    ).toBeInTheDocument();
    expect(given.markFound).not.toHaveBeenCalled();
  });

  it("sends nothing when Found is cancelled", async () => {
    const given = loss();
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ id: 7, ownership: OwnershipStatus.lost })}
        loss={given}
      />,
    );
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Found" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(
      screen.queryByRole("dialog", { name: "Found this copy?" }),
    ).not.toBeInTheDocument();
    expect(given.markFound).not.toHaveBeenCalled();
  });

  it("holds its verb while a mark on the copy is on its way", () => {
    renderLocalised(
      <CopyLossPanel
        book={makeBook({ id: 7, ownership: OwnershipStatus.lost })}
        loss={loss({ busyIds: new Set([7]) })}
      />,
    );

    expect(screen.getByRole("button", { name: "Found" })).toBeDisabled();
  });

  it("shows a refusal in the words it came in", () => {
    renderLocalised(
      <CopyLossPanel
        book={makeBook()}
        loss={loss({ error: new Error("This copy is not lost.") })}
      />,
    );

    expect(screen.getByText("This copy is not lost.")).toBeInTheDocument();
  });
});
