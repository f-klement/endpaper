/** Tests for src/pages/PatronsPage/components/InviteSlip.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CodeDelivery,
  type PatronCodeOut,
} from "../../../../src/api/generated/model";
import InviteSlip from "../../../../src/pages/PatronsPage/components/InviteSlip";
import { renderLocalised } from "../../../utils";

afterEach(() => {
  vi.unstubAllGlobals();
});

const SLIP: PatronCodeOut = {
  delivery: CodeDelivery.slip,
  expires_at: "2026-12-04T10:00:00Z",
  purpose: "invite",
  invite_code: "ABCD-EFGH-JKMN",
  join_link: "https://library.example.org/patron/join#code=ABCD-EFGH-JKMN",
};

/** The part of the dialog that reaches paper. */
function printed(): HTMLElement {
  const slip = document.querySelector<HTMLElement>("[data-print-alone]");
  if (slip === null) throw new Error("nothing is marked for print");
  return slip;
}

describe("InviteSlip", () => {
  it("prints the code, its expiry and the link, inside the part that reaches paper", () => {
    renderLocalised(<InviteSlip slip={SLIP} onClose={vi.fn<() => void>()} />);

    expect(printed()).toHaveTextContent("ABCD-EFGH-JKMN");
    expect(printed()).toHaveTextContent(/Valid until .*, once\./);
    expect(printed()).toHaveTextContent(SLIP.join_link ?? "");
  });

  it("keeps the shown once warning and the print button off the paper", () => {
    renderLocalised(<InviteSlip slip={SLIP} onClose={vi.fn<() => void>()} />);

    expect(printed()).not.toHaveTextContent("This code is shown once");
    expect(printed()).not.toContainElement(
      screen.getByRole("button", { name: "Print" }),
    );
  });

  it("tells the patron to ask the desk where to type it when no address is set", () => {
    renderLocalised(
      <InviteSlip
        slip={{ ...SLIP, join_link: null }}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(printed()).toHaveTextContent("Ask at the desk where to enter it.");
  });

  it("words a reset slip as a new password rather than an account", () => {
    renderLocalised(
      <InviteSlip
        slip={{ ...SLIP, purpose: "reset" }}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Reset slip" }),
    ).toBeInTheDocument();
    expect(printed()).toHaveTextContent("Your library password");
    expect(printed()).toHaveTextContent(
      "With this code you set a new password for your account.",
    );
    expect(printed()).toHaveTextContent("ABCD-EFGH-JKMN");
  });

  it("prints through the browser's own dialog", async () => {
    const user = userEvent.setup();
    const print = vi.fn<() => void>();
    vi.stubGlobal("print", print);
    renderLocalised(<InviteSlip slip={SLIP} onClose={vi.fn<() => void>()} />);

    await user.click(screen.getByRole("button", { name: "Print" }));

    expect(print).toHaveBeenCalledOnce();
  });
});
