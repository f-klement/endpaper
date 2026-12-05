/** Tests for src/pages/BookDetail/components/LoanRequestPanel.tsx. */

import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LoanRequestOut } from "../../../../src/api/generated/model";
import LoanRequestPanel from "../../../../src/pages/BookDetail/components/LoanRequestPanel";
import { makeLoanRequest, makeUser, resetIds } from "../../../factories";
import { renderLocalised } from "../../../utils";

beforeEach(resetIds);

const VIEWER = makeUser({ id: 5, username: "ana" });

function renderPanel(requests: LoanRequestOut[]) {
  renderLocalised(
    <LoanRequestPanel
      requests={requests}
      viewerId={VIEWER.id}
      isAdmin={false}
      busyIds={new Set()}
      onApprove={vi.fn<(requestId: number) => void>()}
      onDecline={vi.fn<(requestId: number) => void>()}
      onCancel={vi.fn<(requestId: number) => void>()}
    />,
  );
}

describe("LoanRequestPanel", () => {
  it("shows the outcome of the viewer's answered request", () => {
    renderPanel([
      makeLoanRequest({ status: "approved", requested_by: VIEWER }),
    ]);
    expect(screen.getByRole("status")).toHaveTextContent("Approved and lent.");
  });

  it("shows only the viewer's latest answered request", () => {
    renderPanel([
      makeLoanRequest({ status: "declined", requested_by: VIEWER }),
      makeLoanRequest({ status: "approved", requested_by: VIEWER }),
    ]);
    expect(screen.getAllByRole("status")).toHaveLength(1);
  });

  it("does not show back a request the viewer withdrew", () => {
    renderPanel([
      makeLoanRequest({ status: "cancelled", requested_by: VIEWER }),
    ]);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
