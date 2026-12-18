/**
 * Tests for src/pages/BookDetail/components/LoanPanel.tsx.
 *
 * Mostly about the one rule this panel enforces: a book marked "never lent"
 * costs an extra deliberate tick, and neither hides that nor forbids it.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  BookCondition,
  type BookDetailsUpdate,
  type BookOut,
  LendingWillingness,
} from "../../../../src/api/generated/model";
import LoanPanel, {
  type Borrower,
} from "../../../../src/pages/BookDetail/components/LoanPanel";
import {
  makeBook,
  makeLoan,
  makePatron,
  makeUser,
  resetIds,
} from "../../../factories";
import { mockApi, renderLocalised, renderWithProviders } from "../../../utils";

beforeEach(resetIds);

function renderPanel(overrides = {}, props = {}) {
  const onLend =
    vi.fn<
      (
        borrower: Borrower,
        dueAt: string | null,
        acknowledgeNotLendable: boolean,
      ) => void
    >();
  const onSaveLending = vi.fn<(fields: BookDetailsUpdate) => void>();
  const member = makeUser({ id: 9, username: "ana" });
  renderLocalised(
    <LoanPanel
      book={makeBook(overrides)}
      members={[member]}
      patronDoors={null}
      isReserved={false}
      asksApproval={false}
      isReadingRoom={false}
      isBusy={false}
      isSavingDetails={false}
      onSaveLending={onSaveLending}
      onLend={onLend}
      onMarkReturned={vi.fn<(loanId: number) => void>()}
      {...props}
    />,
  );
  return { onLend, onSaveLending, member };
}

async function pickBorrower() {
  await userEvent.setup().selectOptions(screen.getByLabelText("Loan to"), "9");
}

describe("the lending willingness", () => {
  it("offers the three answers and the unanswered state", () => {
    renderPanel();

    const select = screen.getByLabelText("Lending");

    expect(
      [...select.querySelectorAll("option")].map(
        (option) => option.textContent,
      ),
    ).toEqual([
      "Not recorded",
      "Happy to lend",
      "Using it myself right now",
      "Never lent",
    ]);
  });

  it("shows what the book already says", () => {
    renderPanel({ lending: LendingWillingness.happy });
    expect(screen.getByLabelText("Lending")).toHaveValue("happy");
  });

  it("saves a chosen answer", async () => {
    const { onSaveLending } = renderPanel();

    await userEvent
      .setup()
      .selectOptions(screen.getByLabelText("Lending"), "never");

    expect(onSaveLending).toHaveBeenCalledWith({ lending: "never" });
  });

  it("clears with a null, not an empty string", async () => {
    // The API tells absent from null apart, and an empty string is neither.
    const { onSaveLending } = renderPanel({
      lending: LendingWillingness.never,
    });

    await userEvent.setup().selectOptions(screen.getByLabelText("Lending"), "");

    expect(onSaveLending).toHaveBeenCalledWith({ lending: null });
  });
});

describe("lending a book marked never lent", () => {
  const neverLent = { lending: LendingWillingness.never };

  it("says so rather than letting the button lie", async () => {
    renderPanel(neverLent);
    expect(
      screen.getByText("This book is marked as never lent."),
    ).toBeInTheDocument();
  });

  it("keeps the lend button disabled until it is acknowledged", async () => {
    renderPanel(neverLent);
    await pickBorrower();

    expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
  });

  it("enables it once acknowledged", async () => {
    renderPanel(neverLent);
    await pickBorrower();

    await userEvent
      .setup()
      .click(screen.getByRole("checkbox", { name: "Lend it anyway" }));

    expect(screen.getByRole("button", { name: "Loan" })).toBeEnabled();
  });

  it("sends the acknowledgement with the loan", async () => {
    const { onLend } = renderPanel(neverLent);
    const user = userEvent.setup();
    await pickBorrower();
    await user.click(screen.getByRole("checkbox", { name: "Lend it anyway" }));

    await user.click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      true,
      false,
    );
  });
});

describe("lending a copy marked damaged", () => {
  const damaged = { condition: BookCondition.damaged };

  it("keeps the lend button disabled until the damage is confirmed", async () => {
    renderPanel(damaged);
    await pickBorrower();

    expect(
      screen.getByText(
        "This copy is marked damaged. Look it over before it goes out.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
  });

  it("sends the confirmation with the loan, and no other", async () => {
    const { onLend } = renderPanel(damaged);
    const user = userEvent.setup();
    await pickBorrower();
    await user.click(screen.getByRole("checkbox", { name: "Lend it damaged" }));

    await user.click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      false,
      true,
    );
  });

  it("asks for both on a damaged copy marked never lent", async () => {
    renderPanel({ ...damaged, lending: LendingWillingness.never });
    const user = userEvent.setup();
    await pickBorrower();
    await user.click(screen.getByRole("checkbox", { name: "Lend it damaged" }));

    expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
  });
});

describe("lending a book on a reserved shelf", () => {
  const onAReservedShelf = { isReserved: true };

  it("says the shelf is not for loan", () => {
    renderPanel({ lending: LendingWillingness.happy }, onAReservedShelf);
    expect(
      screen.getByText(
        "This book stands on a reserved shelf and is not for loan.",
      ),
    ).toBeInTheDocument();
  });

  it("asks for the acknowledgement a never lent book asks for", async () => {
    renderPanel({ lending: LendingWillingness.happy }, onAReservedShelf);
    await pickBorrower();

    expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
  });

  it("sends the acknowledgement with the loan", async () => {
    const { onLend } = renderPanel(
      { lending: LendingWillingness.happy },
      onAReservedShelf,
    );
    const user = userEvent.setup();
    await pickBorrower();
    await user.click(screen.getByRole("checkbox", { name: "Lend it anyway" }));

    await user.click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      true,
      false,
    );
  });
});

describe("lending any other book", () => {
  it("asks for no acknowledgement", async () => {
    renderPanel({ lending: LendingWillingness.happy });
    await pickBorrower();

    expect(
      screen.queryByRole("checkbox", { name: "Lend it anyway" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Loan" })).toBeEnabled();
  });

  it("sends false rather than omitting the flag", async () => {
    // "in_use" is a conversation, not a rule, and an unanswered book has no
    // rule at all. Neither is refused by the server.
    const { onLend } = renderPanel({ lending: LendingWillingness.in_use });
    await pickBorrower();

    await userEvent.setup().click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      false,
      false,
    );
  });
});

describe("lending a book on a reading room shelf", () => {
  it("says it is due back at closing in place of a due date to pick", () => {
    renderPanel({}, { isReadingRoom: true });

    expect(
      screen.getByText(
        "Lent for the day in the reading room: due back at closing.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Due back")).not.toBeInTheDocument();
  });

  it("sends no due date", async () => {
    const { onLend } = renderPanel({}, { isReadingRoom: true });
    await pickBorrower();

    await userEvent.setup().click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      false,
      false,
    );
  });

  it("drops a date picked before the copy was filed there", async () => {
    const onLend =
      vi.fn<(borrower: Borrower, dueAt: string | null, ack: boolean) => void>();
    const book = makeBook();
    function panel(isReadingRoom: boolean) {
      return (
        <LoanPanel
          book={book}
          members={[makeUser({ id: 9, username: "ana" })]}
          patronDoors={null}
          isReserved={false}
          asksApproval={false}
          isReadingRoom={isReadingRoom}
          isBusy={false}
          isSavingDetails={false}
          onSaveLending={vi.fn<(fields: BookDetailsUpdate) => void>()}
          onLend={onLend}
          onMarkReturned={vi.fn<(loanId: number) => void>()}
        />
      );
    }
    const { rerender } = renderLocalised(panel(false));
    const user = userEvent.setup();
    fireEvent.change(screen.getByLabelText("Due back"), {
      target: { value: "2030-01-02" },
    });
    await pickBorrower();

    rerender(panel(true));
    await user.click(screen.getByRole("button", { name: "Loan" }));

    expect(onLend).toHaveBeenCalledWith(
      { kind: "member", userId: 9 },
      null,
      false,
      false,
    );
  });
});

describe("a loan and its return", () => {
  it.each([
    ["lend", null, "Loan"],
    ["return", makeLoan(), "Mark as Returned"],
  ])(
    "shows the copy's alert and what goes with it at the %s",
    (_, active_loan, button) => {
      renderPanel({
        alert: "Check the map is in the pocket",
        materials: "1 CD",
        active_loan,
      });

      expect(screen.getByRole("button", { name: button })).toBeInTheDocument();
      expect(
        screen.getByText("Alert: Check the map is in the pocket"),
      ).toBeInTheDocument();
      expect(screen.getByText("Goes with it: 1 CD")).toBeInTheDocument();
    },
  );

  it("keeps the borrower picked before the loan once it is returned", async () => {
    const book = makeBook();
    const member = makeUser({ id: 9, username: "ana" });
    function panel(active_loan: BookOut["active_loan"]) {
      return (
        <LoanPanel
          book={{ ...book, active_loan }}
          members={[member]}
          patronDoors={null}
          isReserved={false}
          asksApproval={false}
          isReadingRoom={false}
          isBusy={false}
          isSavingDetails={false}
          onSaveLending={vi.fn<(fields: BookDetailsUpdate) => void>()}
          onLend={vi.fn<
            (borrower: Borrower, dueAt: string | null, ack: boolean) => void
          >()}
          onMarkReturned={vi.fn<(loanId: number) => void>()}
        />
      );
    }
    const { rerender } = renderLocalised(panel(null));
    await pickBorrower();

    rerender(panel(makeLoan()));
    expect(screen.queryByLabelText("Loan to")).not.toBeInTheDocument();
    rerender(panel(null));

    expect(screen.getByLabelText("Loan to")).toHaveValue("9");
  });
});

describe("lending to a registered patron", () => {
  type OnLend = (
    borrower: Borrower,
    dueAt: string | null,
    acknowledgeNotLendable: boolean,
  ) => void;

  function adminPanel(
    active_loan: BookOut["active_loan"],
    onLend: ReturnType<typeof vi.fn<OnLend>>,
  ) {
    return (
      <LoanPanel
        book={makeBook({ id: 3, active_loan })}
        members={[]}
        patronDoors="register"
        isReserved={false}
        asksApproval={false}
        isReadingRoom={false}
        isBusy={false}
        isSavingDetails={false}
        onSaveLending={vi.fn<(fields: BookDetailsUpdate) => void>()}
        onLend={onLend}
        onMarkReturned={vi.fn<(loanId: number) => void>()}
      />
    );
  }

  it("is never offered to a member", () => {
    renderPanel();

    expect(
      screen.queryByRole("radio", { name: "A registered patron" }),
    ).not.toBeInTheDocument();
  });

  it("is offered to an admin as a third kind of borrower", () => {
    renderPanel({}, { patronDoors: "register" });

    expect(
      screen.getByRole("radio", { name: "A registered patron" }),
    ).toBeInTheDocument();
  });

  it("holds the Loan button until a patron is picked", async () => {
    mockApi();
    renderWithProviders(adminPanel(null, vi.fn<OnLend>()));

    await userEvent
      .setup()
      .click(screen.getByRole("radio", { name: "A registered patron" }));

    expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
  });

  it("registers one patron at the first loan, and lending to them again registers nobody", async () => {
    const api = mockApi();
    const stored = makePatron({
      id: 41,
      surname: "Lee",
      given_names: "Pat",
      card_number: "C1",
    });
    api.on("/api/patrons", { status: 201, body: stored }, "POST");
    const onLend = vi.fn<OnLend>();
    const { rerender } = renderWithProviders(adminPanel(null, onLend));
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("radio", { name: "A registered patron" }),
    );
    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lee");
    await user.type(screen.getByLabelText(/^Card number/), "C1");
    await user.click(screen.getByRole("button", { name: "Register" }));
    await vi.waitFor(() =>
      expect(screen.getByRole("button", { name: "Loan" })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: "Loan" }));
    // Out and back, as the book is between two loans to the same person.
    rerender(adminPanel(makeLoan(), onLend));
    rerender(adminPanel(null, onLend));
    await user.click(screen.getByRole("button", { name: "Loan" }));

    const patron = { kind: "patron", patronId: 41 };
    expect(onLend.mock.calls.map(([borrower]) => borrower)).toEqual([
      patron,
      patron,
    ]);
    expect(
      api.calls.filter(
        (call) => call.method === "POST" && call.url.endsWith("/api/patrons"),
      ),
    ).toHaveLength(1);
  });
});

describe("lending a book on an approval shelf as a member", () => {
  const onAnApprovalShelf = { asksApproval: true };

  it("says before the lend that it goes to an admin for approval", () => {
    renderPanel({ lending: LendingWillingness.happy }, onAnApprovalShelf);
    expect(
      screen.getByText(/Lending it sends a request to an admin/),
    ).toBeInTheDocument();
  });

  it("names the lend button as asking an admin", () => {
    renderPanel({ lending: LendingWillingness.happy }, onAnApprovalShelf);
    expect(
      screen.getByRole("button", { name: "Ask an admin" }),
    ).toBeInTheDocument();
  });
});
