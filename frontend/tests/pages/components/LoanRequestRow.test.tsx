/** Tests for src/pages/components/LoanRequestRow.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import LoanRequestRow from "../../../src/pages/components/LoanRequestRow";
import { makeLoanRequest, makeUser, resetIds } from "../../factories";
import { renderLocalised } from "../../utils";

beforeEach(resetIds);

type Props = React.ComponentProps<typeof LoanRequestRow>;

const ASKER = makeUser({ id: 5, username: "ana" });

function renderRow(overrides: Partial<Props> = {}, locale: Locale = Locale.en) {
  const props: Props = {
    request: makeLoanRequest({ id: 11, requested_by: ASKER }),
    viewerId: 1,
    isAdmin: false,
    isBusy: false,
    showBook: false,
    onApprove: vi.fn<Props["onApprove"]>(),
    onDecline: vi.fn<Props["onDecline"]>(),
    onCancel: vi.fn<Props["onCancel"]>(),
    ...overrides,
  };
  renderLocalised(<LoanRequestRow {...props} />, { locale });
  return props;
}

describe("LoanRequestRow", () => {
  it("says a pending request waits for an admin", () => {
    renderRow();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Waiting for an admin to approve.",
    );
  });

  it("says in German that a pending request waits for the admins", () => {
    renderRow({}, Locale.de);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Wartet auf die Freigabe durch Admins.",
    );
  });

  it("says an approved request's copy is being fetched while its pickup waits", () => {
    renderRow({
      request: makeLoanRequest({ status: "approved", pickup: "requested" }),
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Approved, being fetched.",
    );
  });

  it.each([
    ["ready", "Approved and ready for pickup at the desk."],
    ["cancelled", "Approved, then the pickup was cancelled."],
    ["lapsed", "Approved, and not collected in time."],
  ] as const)(
    "says where an approved request's %s pickup stands",
    (pickup, said) => {
      renderRow({ request: makeLoanRequest({ status: "approved", pickup }) });
      expect(screen.getByRole("status")).toHaveTextContent(said);
    },
  );

  it("says in German that an approved request's pickup was cancelled", () => {
    renderRow(
      { request: makeLoanRequest({ status: "approved", pickup: "cancelled" }) },
      Locale.de,
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Freigegeben, aber die Abholung wurde storniert.",
    );
  });

  it("says a request approved with no pickup was lent", () => {
    renderRow({ request: makeLoanRequest({ status: "approved" }) });
    expect(screen.getByRole("status")).toHaveTextContent("Approved and lent.");
  });

  it("approves a pending request for an admin", async () => {
    const props = renderRow({ isAdmin: true });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Approve" }));
    expect(props.onApprove).toHaveBeenCalledWith(11);
  });

  it("declines a pending request for an admin", async () => {
    const props = renderRow({ isAdmin: true });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Decline" }));
    expect(props.onDecline).toHaveBeenCalledWith(11);
  });

  it("lets the member who asked withdraw a pending request", async () => {
    const props = renderRow({ viewerId: ASKER.id });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Withdraw the request" }));
    expect(props.onCancel).toHaveBeenCalledWith(11);
  });

  it("offers a member who did not ask no answer at all", () => {
    renderRow();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers no answer on a request already declined", () => {
    renderRow({
      isAdmin: true,
      request: makeLoanRequest({ status: "declined", requested_by: ASKER }),
    });
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("names the book as a link where the list is not on its page", () => {
    renderRow({ showBook: true });
    expect(screen.getByRole("link", { name: "Dune" })).toHaveAttribute(
      "href",
      "/book/1",
    );
  });

  it("says a patron was asked for when the patron is not named to the viewer", () => {
    renderRow({
      request: makeLoanRequest({
        loaned_to_name: null,
        to_patron: true,
        patron: null,
      }),
    });
    expect(screen.getByText(/For a registered patron/)).toBeInTheDocument();
  });
});
