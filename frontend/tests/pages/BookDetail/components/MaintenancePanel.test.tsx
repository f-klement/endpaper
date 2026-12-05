/** Tests for src/pages/BookDetail/components/MaintenancePanel.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  BookCondition,
  OwnershipStatus,
  type BookOut,
} from "../../../../src/api/generated/model";
import MaintenancePanel from "../../../../src/pages/BookDetail/components/MaintenancePanel";
import { makeBook, makeLoan } from "../../../factories";
import { renderLocalised } from "../../../utils";

type Props = Parameters<typeof MaintenancePanel>[0];

function renderPanel(book: BookOut) {
  const props = {
    book,
    isSaving: false,
    onMarkDamaged: vi.fn<Props["onMarkDamaged"]>(),
    onSetOwnership: vi.fn<Props["onSetOwnership"]>(),
  } satisfies Props;
  renderLocalised(<MaintenancePanel {...props} />);
  return props;
}

describe("MaintenancePanel", () => {
  it("marks the copy damaged", async () => {
    const props = renderPanel(makeBook());

    await userEvent.click(screen.getByRole("button", { name: "Mark damaged" }));

    expect(props.onMarkDamaged).toHaveBeenCalledOnce();
  });

  it("shows a damaged copy as marked already", () => {
    renderPanel(makeBook({ condition: BookCondition.damaged }));

    const button = screen.getByRole("button", { name: "Mark damaged" });
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(button).toBeDisabled();
  });

  it("withdraws a copy on the shelf", async () => {
    const props = renderPanel(makeBook({ ownership: OwnershipStatus.owned }));

    await userEvent.click(screen.getByRole("button", { name: "Withdraw" }));

    expect(props.onSetOwnership).toHaveBeenCalledWith(
      OwnershipStatus.withdrawn,
    );
  });

  it("puts a withdrawn copy back on the shelf", async () => {
    const props = renderPanel(
      makeBook({ ownership: OwnershipStatus.withdrawn }),
    );

    await userEvent.click(
      screen.getByRole("button", { name: "Put back on the shelf" }),
    );

    expect(props.onSetOwnership).toHaveBeenCalledWith(OwnershipStatus.owned);
  });

  it("refuses to withdraw a copy that is out, and says why", () => {
    renderPanel(makeBook({ active_loan: makeLoan() }));

    expect(screen.getByRole("button", { name: "Withdraw" })).toBeDisabled();
    expect(
      screen.getByText(
        "This copy is out on loan. Return it before withdrawing it.",
      ),
    ).toBeInTheDocument();
  });
});
