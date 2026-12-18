/**
 * Tests for src/pages/SettingsPage/LendingSettingsPage/components/RuleFields.tsx.
 *
 * The renewal rules of ticket 855 as boxes: the wait before a renewal on both
 * halves' boxes (Q317), the hard due date on a category's alone (Q318), each
 * sent back whole on a save so a save of another box keeps them; and the
 * overdue count that blocks a patron (ticket 851), a category's alone.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  LoanRuleIn,
  ShelfTermsIn,
} from "../../../../../src/api/generated/model";
import RuleFields, {
  ShelfRuleFields,
} from "../../../../../src/pages/SettingsPage/LendingSettingsPage/components/RuleFields";
import { renderLocalised } from "../../../../utils";

const WAIT =
  "Renewal opens this many days before the due date (blank for any time)";
const OVERDUE_BLOCK =
  "Overdue loans that block a patron from borrowing (blank for no block)";
const HARD_DUE =
  "Hard due date: the desk and renewals shorten a due date to the last open day on or before this date (blank for none)";

const RULE: LoanRuleIn = {
  loan_period_days: 28,
  renewals_allowed: 2,
  max_concurrent_loans: null,
  max_open_requests: null,
  pickup_hold_days: 7,
};

function renderRule(rule: LoanRuleIn) {
  const onSave = vi.fn<(rule: LoanRuleIn) => void>();
  renderLocalised(
    <RuleFields
      rule={rule}
      isSaving={false}
      saveLabel="Save"
      onSave={onSave}
    />,
  );
  return onSave;
}

describe("RuleFields", () => {
  it("sends the wait and the hard due date typed into a category's terms", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(WAIT), "3");
    fireEvent.change(screen.getByLabelText(HARD_DUE), {
      target: { value: "2027-07-31" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        renew_not_before_days: 3,
        hard_due_on: "2027-07-31",
      }),
    );
  });

  it("keeps a wait and a hard due date on a save of another box", async () => {
    const onSave = renderRule({
      ...RULE,
      renew_not_before_days: 5,
      hard_due_on: "2027-01-31",
    });
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("Renewals allowed"));
    await user.type(screen.getByLabelText("Renewals allowed"), "4");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        renewals_allowed: 4,
        renew_not_before_days: 5,
        hard_due_on: "2027-01-31",
      }),
    );
  });

  it("turns the wait and the hard due date off when their boxes are emptied", async () => {
    const onSave = renderRule({
      ...RULE,
      renew_not_before_days: 5,
      hard_due_on: "2027-01-31",
    });
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText(WAIT));
    fireEvent.change(screen.getByLabelText(HARD_DUE), {
      target: { value: "" },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        renew_not_before_days: null,
        hard_due_on: null,
      }),
    );
  });

  it("refuses a wait of no days rather than sending it", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(WAIT), "0");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("says a hard due date that has passed shortens no new loan, and not one still ahead", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2027, 1, 1, 12));
    try {
      renderRule({ ...RULE, hard_due_on: "2027-01-31" });
      const passed =
        "This date has passed: it shortens no new loan, and a loan due by it renews no further.";
      expect(screen.getByText(passed)).toBeInTheDocument();

      fireEvent.change(screen.getByLabelText(HARD_DUE), {
        target: { value: "2027-02-01" },
      });

      expect(screen.queryByText(passed)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("sends the overdue count that blocks a patron typed into a category's terms", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(OVERDUE_BLOCK), "3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ overdue_block_at: 3 }),
    );
  });

  it("turns the overdue block off when its box is emptied", async () => {
    const onSave = renderRule({ ...RULE, overdue_block_at: 2 });
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText(OVERDUE_BLOCK));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ overdue_block_at: null }),
    );
  });

  it("refuses an overdue block at no loans rather than sending it", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(OVERDUE_BLOCK), "0");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });
});

describe("ShelfRuleFields", () => {
  it("sends a collection's wait and offers it no hard due date or overdue block", async () => {
    const onSave = vi.fn<(rule: ShelfTermsIn) => void>();
    renderLocalised(
      <ShelfRuleFields
        rule={{ loan_period_days: 14, renewals_allowed: 1 }}
        isSaving={false}
        saveLabel="Save"
        onSave={onSave}
      />,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(WAIT), "2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.queryByLabelText(HARD_DUE)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(OVERDUE_BLOCK)).not.toBeInTheDocument();
    expect(onSave).toHaveBeenCalledWith({
      loan_period_days: 14,
      renewals_allowed: 1,
      renew_not_before_days: 2,
    });
  });
});
