/** Tests for src/pages/components/LoanRow.tsx. */

import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { hourMinute, numericDate } from "../../../src/lib/date";
import type { LoanLossActions } from "../../../src/pages/components";
import LoanRow from "../../../src/pages/components/LoanRow";
import {
  endOfDay,
  makeBook,
  makeLoan,
  makeUser,
  resetIds,
} from "../../factories";
import { renderLocalised } from "../../utils";

function row(overrides = {}, loss?: LoanLossActions) {
  resetIds();
  return renderLocalised(
    <LoanRow
      loan={makeLoan({ book: makeBook({ title: "Piranesi" }), ...overrides })}
      isReturning={false}
      onMarkReturned={vi.fn<(loanId: number) => void>()}
      loss={loss}
    />,
  );
}

/** The card element, which is the thing the highlight is painted on. */
function card(container: HTMLElement): HTMLElement {
  const found = container.querySelector(".card");
  expect(found).not.toBeNull();
  return found as HTMLElement;
}

/**
 * The card's danger classes, as whole class names.
 *
 * **Split into tokens rather than matched as substrings, and that is the whole
 * of it.** `className.includes("border-danger-500")` is satisfied by
 * `dark:border-danger-500` alone: measured, deleting the light mode class left
 * this file at 5 passed and 0 failed, with the default mode reduced to the
 * card's own `paper-200` border. The reverse mutation passed too. That is
 * `grep -F ci` matching the middle of "decision", in a class list.
 *
 * Returned as the **whole set** rather than checked one at a time, so the
 * assertion fails on a class missing, a class renamed, and a further danger
 * class arriving beside them. An arm per spelling is the shape this repository
 * keeps having to rewrite.
 */
function dangerClasses(container: HTMLElement): string[] {
  return card(container)
    .className.split(/\s+/)
    .filter((name) => name.includes("danger"))
    .sort();
}

describe("LoanRow", () => {
  it("names the book and who has it", () => {
    row();
    expect(screen.getByText("Piranesi")).toBeInTheDocument();
    expect(screen.getByText(/borrower/)).toBeInTheDocument();
  });

  it("names which volume of the title is out", () => {
    row({ book: makeBook({ title: "Piranesi", volume: "Bd. 3" }) });

    expect(screen.getByText("Bd. 3")).toBeInTheDocument();
  });

  it("says a registered patron has the book, and never which one", () => {
    row({ loaned_to: null, loaned_to_user_id: null, to_patron: true });

    expect(
      screen.getByText("Loaned to a registered patron by lender"),
    ).toBeInTheDocument();
  });

  it("names the patron and the card where the server sent them", () => {
    row({
      loaned_to: null,
      loaned_to_user_id: null,
      to_patron: true,
      patron: { surname: "Ode", given_names: "Kim", card_number: "K-41" },
    });

    expect(
      screen.getByText("Loaned to Kim Ode, card K-41, by lender"),
    ).toBeInTheDocument();
  });

  it("names the author under the title", () => {
    row({ book: makeBook({ title: "Piranesi", author: "Susanna Clarke" }) });

    expect(screen.getByText("Susanna Clarke")).toBeInTheDocument();
  });
});

describe("an overdue row is marked twice, and neither mark is colour alone", () => {
  it("says in words that the book is late, and since when", () => {
    // The mark a reader who cannot separate the two frames still gets. If this
    // ever becomes the border alone, the page is telling colour-blind readers
    // nothing.
    row({ is_overdue: true, due_at: endOfDay("2026-01-05") });

    expect(screen.getByText(/Overdue since/)).toBeInTheDocument();
  });

  it("carries an edge bar in the measured danger rung, in both modes", () => {
    // `danger-500`, not the `danger-300` / `danger-700` pair this card used to
    // carry: measured on the default palette, that pair is 1.89:1 on the light
    // card and 2.18:1 on the dark one, against the 3.0 WCAG 1.4.11 asks of a
    // non-text indicator. `palettes.test.ts` asserts `danger-500` against both
    // card surfaces at 4.5 for every palette, so this class name is what ties
    // the row to a floor somebody is already measuring.
    //
    // Both spellings named, because a card that carried only the `dark:` one
    // would leave the default mode with no mark at all.
    const { container } = row({ is_overdue: true });

    expect(dangerClasses(container)).toEqual([
      "border-danger-500",
      "dark:border-danger-500",
    ]);
    expect(card(container).className.split(/\s+/)).toContain("border-l-4");
  });

  it("leaves a loan that is not late unmarked", () => {
    const { container } = row({ is_overdue: false });

    expect(dangerClasses(container)).toEqual([]);
    expect(screen.queryByText(/Overdue/)).not.toBeInTheDocument();
  });

  it("drops the mark once the book is back, however late it was", () => {
    // A returned loan is closed. Keeping it flagged would put a permanent red
    // edge on the history.
    // Still flagged, as a book that came back late is: the frame reads the
    // return before the flag.
    const { container } = row({
      is_overdue: true,
      returned_at: "2026-02-20T12:00:00Z",
    });

    expect(dangerClasses(container)).toEqual([]);
  });
});

describe("whether the book is back is read once", () => {
  // `src/lib/loanState.ts` answers it, and these are the sites that used to
  // each ask the column for themselves. `tests/lib/loanState.test.ts` holds
  // the rule that nothing under `src` reads the column but that module; these
  // arms hold what the card does with the answer, which no rule about a
  // spelling can see.

  it("prints the date the book came back", () => {
    row({ returned_at: "2026-02-20T12:00:00Z" });

    expect(
      screen.getByText(
        new RegExp(
          `Returned ${new Date("2026-02-20T12:00:00Z").toLocaleDateString("en")}`,
        ),
      ),
    ).toBeInTheDocument();
  });

  it("takes the deadline line off a loan that is already back", () => {
    // The deadline on a book on the shelf is history, and the row reports the
    // date it came back one line below. This gate read the raw column while
    // the dimming beside it read a separate derivation of the same rule.
    row({
      is_overdue: false,
      due_at: endOfDay("2026-03-05"),
      returned_at: "2026-02-20T12:00:00Z",
    });

    expect(screen.queryByText(/^Due /)).not.toBeInTheDocument();
  });

  it("keeps the deadline line on a loan still out", () => {
    // The arm above is satisfied by a card that never draws the line at all,
    // which is what a mistaken gate produces.
    row({
      is_overdue: false,
      due_at: endOfDay("2026-03-05"),
      returned_at: null,
    });

    expect(screen.getByText(/^Due /)).toBeInTheDocument();
  });

  it("dates the deadline line by the deadline, not the lending", () => {
    row({
      is_overdue: false,
      loaned_at: "2026-02-01T12:00:00Z",
      due_at: endOfDay("2026-03-05"),
      returned_at: null,
    });

    expect(
      screen.getByText(
        `Due ${new Date(endOfDay("2026-03-05")).toLocaleDateString("en")}`,
      ),
    ).toBeInTheDocument();
  });

  it("dims the card and drops the return button once the book is back", () => {
    const { container } = row({ returned_at: "2026-02-20T12:00:00Z" });

    expect(card(container).className.split(/\s+/)).toContain("opacity-60");
    expect(
      screen.queryByRole("button", { name: "Mark Returned" }),
    ).not.toBeInTheDocument();
  });

  it("offers the return button while the book is still out", () => {
    const { container } = row({ returned_at: null });

    expect(card(container).className.split(/\s+/)).not.toContain("opacity-60");
    expect(
      screen.getByRole("button", { name: "Mark Returned" }),
    ).toBeInTheDocument();
  });
});

describe("how long the book has been out", () => {
  it("reads the day count off the server rather than the lending date", () => {
    // The whole point of the field. `loaned_at` is right there in the payload
    // and a browser could subtract it, which is what would put a second
    // definition of a whole day in a second timezone.
    row({ loaned_at: "2026-02-01T12:00:00Z", days_out: 9 });

    expect(screen.getByText("Out for 9 days")).toBeInTheDocument();
  });

  it("says one day in the singular", () => {
    // There is no plural engine here on purpose, so the two forms are two
    // whole phrases and the component picks. A missing branch reads "Out for
    // 1 days".
    row({ days_out: 1 });

    expect(screen.getByText("Out for 1 day")).toBeInTheDocument();
  });

  it("says nothing on a book lent today", () => {
    // Zero is true and unhelpful: the lending date one line below already says
    // today. It is also what a loan read off a book payload carries, because
    // `loan_summary` fills nothing dated.
    row({ days_out: 0 });

    expect(screen.queryByText(/Out for/)).not.toBeInTheDocument();
  });

  it("says nothing once the book is back", () => {
    // The row reports the date it came back instead. A closed loan that went
    // on counting would be a lie about a book on the shelf.
    row({ days_out: 3, returned_at: "2026-02-20T12:00:00Z" });

    expect(screen.queryByText(/Out for/)).not.toBeInTheDocument();
  });
});

describe("how far past its deadline a loan is", () => {
  it("puts the day count in the badge, ahead of the date", () => {
    // What tells a week from a year at a glance, which the date alone does
    // not: a reader has to know today's date to read "Overdue since 5 Jan".
    row({ is_overdue: true, days_overdue: 14, due_at: endOfDay("2026-01-05") });

    expect(screen.getByText(/^14 days overdue, since/)).toBeInTheDocument();
  });

  it("keeps the deadline beside the count", () => {
    // **The badge is the only place the deadline can appear on an overdue
    // row.** The `dueOn` line is gated on the loan not being overdue, so a
    // badge carrying the count alone takes the date off every overdue row past
    // its first day, which is what the first version of this did. The count is
    // for triage and the date is what somebody writes to a borrower.
    row({ is_overdue: true, days_overdue: 14, due_at: endOfDay("2026-01-05") });

    const badge = screen.getByText(/days overdue/);
    expect(badge.textContent).toContain(
      // The day the deadline falls on where the viewer is, derived from the
      // same picked day the fixture was built from rather than written out.
      new Date(endOfDay("2026-01-05")).toLocaleDateString("en"),
    );
  });

  it("says one day in the singular", () => {
    row({ is_overdue: true, days_overdue: 1, due_at: endOfDay("2026-01-05") });

    expect(screen.getByText(/^1 day overdue, since/)).toBeInTheDocument();
  });

  it("falls back to the date alone within the first day", () => {
    // `days_overdue` is 0 for a loan that went overdue this morning, and 0
    // says nothing. The date carries that case on its own.
    row({ is_overdue: true, days_overdue: 0, due_at: endOfDay("2026-01-05") });

    expect(screen.getByText(/^Overdue since/)).toBeInTheDocument();
  });

  it("falls back to the bare word for a loan with no deadline", () => {
    // A loan with no `due_at` can still be flagged by something other than a
    // date, and there is no date to name.
    row({ is_overdue: true, days_overdue: 0, due_at: null });

    expect(screen.getByText("Overdue")).toBeInTheDocument();
  });
});

describe("LoanRow's loan limit trace", () => {
  it("names the trace's own admin, not the lender", () => {
    row({ past_limit_by: makeUser({ username: "approver" }) });

    expect(
      screen.getByText("Lent past the loan limit by approver"),
    ).toBeInTheDocument();
  });

  it("says nothing where the server sent no trace", () => {
    row();

    expect(screen.queryByText(/loan limit/)).toBeNull();
  });
});

describe("a reading room loan", () => {
  const CLOSING = "2026-08-19T16:00:00Z";

  it("wears the Reading room pill", () => {
    row({ in_building: true, due_at: CLOSING });

    expect(screen.getByText("Reading room")).toBeInTheDocument();
  });

  it("keeps the pill once the copy is back", () => {
    row({
      in_building: true,
      due_at: CLOSING,
      returned_at: "2026-08-19T15:00:00Z",
    });

    expect(screen.getByText("Reading room")).toBeInTheDocument();
  });

  it("puts no pill on any other loan", () => {
    row({ in_building: false, due_at: CLOSING });

    expect(screen.queryByText("Reading room")).not.toBeInTheDocument();
  });

  it("gives the hour it is back by, not the date", () => {
    row({ in_building: true, is_overdue: false, due_at: CLOSING });

    expect(
      screen.getByText(`Back by ${hourMinute(CLOSING, Locale.en)}`),
    ).toBeInTheDocument();
    expect(screen.queryByText(/^Due /)).not.toBeInTheDocument();
  });
});

describe("LoanRow, a loan that went missing", () => {
  const STAMP = "2026-03-01T09:00:00Z";
  const DAY = numericDate(STAMP, Locale.en);

  it("says once that a loan declared lost was lost that day, never that it came back", () => {
    row({ returned_at: STAMP, lost_at: STAMP });

    expect(screen.getByText(`Lost ${DAY}`)).toBeInTheDocument();
    expect(screen.getAllByText(/^Lost/)).toHaveLength(1);
    expect(screen.queryByText(/^Returned /)).not.toBeInTheDocument();
  });

  it("marks an open loan claimed returned with the day of the claim", () => {
    row({ claimed_returned_at: STAMP });

    expect(screen.getByText(`Claimed returned ${DAY}`)).toBeInTheDocument();
  });

  it("drops the claim's mark once the loan is back", () => {
    row({ claimed_returned_at: STAMP, returned_at: STAMP });

    expect(screen.queryByText(/^Claimed returned/)).not.toBeInTheDocument();
  });

  it("offers declare lost on an open loan where the screen passes the verbs", () => {
    row({}, lossActions());

    expect(
      screen.getByRole("button", { name: "Declare lost" }),
    ).toBeInTheDocument();
  });

  it("offers no loss verb on a loan that is back", () => {
    row({ returned_at: STAMP }, lossActions());

    expect(
      screen.queryByRole("button", { name: "Declare lost" }),
    ).not.toBeInTheDocument();
  });

  it("offers no loss verb where the screen passes none", () => {
    row();

    expect(
      screen.queryByRole("button", { name: "Declare lost" }),
    ).not.toBeInTheDocument();
  });

  it("offers withdrawing the claim on a claimed loan", () => {
    row({ claimed_returned_at: STAMP }, lossActions());

    expect(
      screen.getByRole("button", { name: "Withdraw the claim" }),
    ).toBeInTheDocument();
  });
});

function lossActions(): LoanLossActions {
  return {
    mayDeclare: true,
    mayClaim: true,
    isBusy: false,
    declareLost: vi.fn<(loanId: number) => void>(),
    claimReturned: vi.fn<(loanId: number) => void>(),
    withdrawClaim: vi.fn<(loanId: number) => void>(),
  };
}
