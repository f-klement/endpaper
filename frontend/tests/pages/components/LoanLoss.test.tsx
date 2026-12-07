/** Tests for src/pages/components/LoanLoss.tsx. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { numericDate } from "../../../src/lib/date";
import LoanLossVerbs, {
  ClaimedMark,
  LostMark,
  type LoanLossActions,
} from "../../../src/pages/components/LoanLoss";
import { renderLocalised } from "../../utils";

const LOAN = 41;

function actions(overrides: Partial<LoanLossActions> = {}): LoanLossActions {
  return {
    mayDeclare: true,
    mayClaim: true,
    isBusy: false,
    declareLost: vi.fn<(loanId: number, amount?: number | null) => void>(),
    claimReturned: vi.fn<(loanId: number) => void>(),
    withdrawClaim: vi.fn<(loanId: number) => void>(),
    ...overrides,
  };
}

function verbs(given: LoanLossActions, claimed = false) {
  return renderLocalised(
    <LoanLossVerbs loanId={LOAN} claimed={claimed} actions={given} />,
  );
}

describe("LostMark", () => {
  it("says lost", () => {
    renderLocalised(<LostMark />);

    expect(screen.getByText("Lost")).toBeInTheDocument();
  });
});

describe("ClaimedMark", () => {
  it("says the day the borrower claimed it came back", () => {
    const at = "2026-03-01T09:00:00Z";
    renderLocalised(<ClaimedMark claimedAt={at} />, { locale: Locale.de });

    expect(
      screen.getByText(
        `Als zurückgegeben gemeldet am ${numericDate(at, Locale.de)}`,
      ),
    ).toBeInTheDocument();
  });
});

describe("LoanLossVerbs", () => {
  it("draws nothing for a reader who may neither declare nor claim", () => {
    const { container } = verbs(
      actions({ mayDeclare: false, mayClaim: false }),
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("declares the loan lost only once the dialog is confirmed", async () => {
    const given = actions();
    verbs(given);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Declare lost" }));
    expect(given.declareLost).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", {
      name: "Declare this loan lost?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Declare lost" }),
    );

    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, undefined);
  });

  it("sends nothing when the declare is cancelled", async () => {
    const given = actions();
    verbs(given);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Declare lost" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(given.declareLost).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("takes a claim only once the dialog is confirmed", async () => {
    const given = actions();
    verbs(given);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Claims returned" }));
    const dialog = screen.getByRole("dialog", {
      name: "The borrower says it came back?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Claims returned" }),
    );

    expect(given.claimReturned).toHaveBeenCalledExactlyOnceWith(LOAN);
    expect(given.declareLost).not.toHaveBeenCalled();
  });

  it("withdraws a claim at once, asking nothing", async () => {
    const given = actions();
    verbs(given, true);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Withdraw the claim" }));

    expect(given.withdrawClaim).toHaveBeenCalledExactlyOnceWith(LOAN);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers declare alone to a reader who may not take a claim", () => {
    verbs(actions({ mayClaim: false }));

    expect(
      screen.getByRole("button", { name: "Declare lost" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Claims returned" }),
    ).not.toBeInTheDocument();
  });

  it("offers the claim alone to a reader who may not declare", () => {
    verbs(actions({ mayDeclare: false }));

    expect(
      screen.queryByRole("button", { name: "Declare lost" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Claims returned" }),
    ).toBeInTheDocument();
  });

  it("holds both verbs while a write on the loan is on its way", () => {
    verbs(actions({ isBusy: true }));

    expect(screen.getByRole("button", { name: "Declare lost" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Claims returned" }),
    ).toBeDisabled();
  });
});
