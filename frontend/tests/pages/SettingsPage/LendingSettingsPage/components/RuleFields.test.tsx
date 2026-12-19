/**
 * Tests for src/pages/SettingsPage/LendingSettingsPage/components/RuleFields.tsx.
 *
 * The renewal rules of ticket 855 as boxes: the wait before a renewal on both
 * halves' boxes (Q317), the hard due date on a category's alone (Q318), each
 * sent back whole on a save so a save of another box keeps them; and the
 * overdue count that blocks a patron (ticket 851), the suspension days a late
 * return earns instead of a fee (ticket 858) and the automatic renewal
 * (ticket 854), each a category's alone.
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
const SUSPEND_RATE =
  "Days of suspension from borrowing for each day a loan comes back late (blank for overdue fees instead)";
const SUSPEND_CAP =
  "Most days one late return suspends (needed with the days above)";
const HARD_DUE =
  "Hard due date: the desk and renewals shorten a due date to the last open day on or before this date (blank for none)";
const AUTO_RENEWS =
  "Renew loans by themselves the day before they are due, where nothing refuses it";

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

  it("sends the suspension days per day late and their cap typed into a category's terms", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(SUSPEND_RATE), "2");
    await user.type(screen.getByLabelText(SUSPEND_CAP), "14");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        suspension_days_per_late_day: 2,
        suspension_max_days: 14,
      }),
    );
  });

  it("says a category that suspends is charged no overdue fee", async () => {
    renderRule(RULE);
    const user = userEvent.setup();
    const instead =
      "A late return under these terms suspends borrowing and is charged no overdue fee.";
    expect(screen.queryByText(instead)).toBeNull();

    await user.type(screen.getByLabelText(SUSPEND_RATE), "1");

    expect(screen.getByText(instead)).toBeInTheDocument();
  });

  it("refuses suspension days with no cap rather than sending them", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(SUSPEND_RATE), "2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("turns suspension off, back to fees, when both boxes are emptied", async () => {
    const onSave = renderRule({
      ...RULE,
      suspension_days_per_late_day: 1,
      suspension_max_days: 7,
    });
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText(SUSPEND_RATE));
    await user.clear(screen.getByLabelText(SUSPEND_CAP));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        suspension_days_per_late_day: null,
        suspension_max_days: null,
      }),
    );
  });
});

describe("RuleFields automatic renewal", () => {
  it("sends a category's terms switched to renew by themselves", async () => {
    const onSave = renderRule(RULE);
    const user = userEvent.setup();
    await user.click(screen.getByLabelText(AUTO_RENEWS));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ auto_renews: true }),
    );
  });

  it("keeps terms that renew by themselves on a save of another box", async () => {
    const onSave = renderRule({ ...RULE, auto_renews: true });
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(OVERDUE_BLOCK), "3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ auto_renews: true, overdue_block_at: 3 }),
    );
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
    expect(screen.queryByLabelText(SUSPEND_RATE)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(AUTO_RENEWS)).not.toBeInTheDocument();
    expect(onSave).toHaveBeenCalledWith({
      loan_period_days: 14,
      renewals_allowed: 1,
      renew_not_before_days: 2,
    });
  });
});
