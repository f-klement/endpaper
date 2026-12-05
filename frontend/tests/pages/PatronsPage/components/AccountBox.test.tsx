/** Tests for src/pages/PatronsPage/components/AccountBox.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CodeDelivery,
  Locale,
  PasswordSetVia,
  PatronCodePurpose,
  type PatronOut,
} from "../../../../src/api/generated/model";
import { ApiError } from "../../../../src/api/mutator";
import AccountBox from "../../../../src/pages/PatronsPage/components/AccountBox";
import type { UsePatronAccountResult } from "../../../../src/pages/PatronsPage/hooks";
import { renderLocalised } from "../../../utils";

afterEach(() => {
  vi.unstubAllGlobals();
});

function makePatron(overrides: Partial<PatronOut> = {}): PatronOut {
  return {
    id: 7,
    card_number: "A-1001",
    surname: "Lovelace",
    given_names: "Ada",
    enrolled_at: "2026-01-01T12:00:00Z",
    ...overrides,
  };
}

function makeAccount(
  overrides: Partial<UsePatronAccountResult> = {},
): UsePatronAccountResult {
  return {
    inviteByMail: vi.fn<UsePatronAccountResult["inviteByMail"]>(),
    printSlip: vi.fn<UsePatronAccountResult["printSlip"]>(),
    resetByMail: vi.fn<UsePatronAccountResult["resetByMail"]>(),
    printResetSlip: vi.fn<UsePatronAccountResult["printResetSlip"]>(),
    close: vi.fn<UsePatronAccountResult["close"]>(),
    isBusy: false,
    error: null,
    mailed: null,
    slip: null,
    dropSlip: vi.fn<UsePatronAccountResult["dropSlip"]>(),
    ...overrides,
  };
}

const ACCOUNT = {
  username: "anna.k",
  created_at: "2026-11-01T10:00:00Z",
  last_sign_in_at: "2026-11-20T10:00:00Z",
  password_set_at: "2026-11-01T10:00:00Z",
  password_set_via: PasswordSetVia.invite,
};

describe("AccountBox", () => {
  it("says a patron has no account and offers only the slip without mail", () => {
    renderLocalised(
      <AccountBox patron={makePatron()} account={makeAccount()} />,
    );

    expect(screen.getByText("No account")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Print an invite slip" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Invite by mail" }),
    ).not.toBeInTheDocument();
  });

  it("offers mail only where the server says it can go", async () => {
    const user = userEvent.setup();
    const account = makeAccount();
    const patron = makePatron({ invite_by_mail: true });
    renderLocalised(<AccountBox patron={patron} account={account} />);

    await user.click(screen.getByRole("button", { name: "Invite by mail" }));

    expect(account.inviteByMail).toHaveBeenCalledWith(patron);
  });

  it("says when a waiting invite runs out and how it went, and offers to withdraw it", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({
          live_code: {
            purpose: PatronCodePurpose.invite,
            delivery: CodeDelivery.slip,
            expires_at: "2026-12-04T10:00:00Z",
          },
        })}
        account={makeAccount()}
      />,
    );

    expect(screen.getByText(/^Invited until .*, by slip$/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Withdraw the invite" }),
    ).toBeInTheDocument();
  });

  it("names the account and its last sign in, and offers no invite beside it", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({ account: ACCOUNT, invite_by_mail: true })}
        account={makeAccount()}
      />,
    );

    expect(
      screen.getByText(/^Account anna\.k, last signed in /),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Invite|invite slip/ }),
    ).not.toBeInTheDocument();
  });

  it("offers a reset, by slip and by mail where it can go, to a patron holding an account", async () => {
    const user = userEvent.setup();
    const account = makeAccount();
    const patron = makePatron({ account: ACCOUNT, invite_by_mail: true });
    renderLocalised(<AccountBox patron={patron} account={account} />);

    await user.click(
      screen.getByRole("button", { name: "Send a reset by mail" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Print a reset slip" }),
    );

    expect(account.resetByMail).toHaveBeenCalledWith(patron);
    expect(account.printResetSlip).toHaveBeenCalledWith(patron);
  });

  it("offers a reset by slip alone where mail cannot go", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({ account: ACCOUNT })}
        account={makeAccount()}
      />,
    );

    expect(
      screen.getByRole("button", { name: "Print a reset slip" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Send a reset by mail" }),
    ).not.toBeInTheDocument();
  });

  it("offers no reset to a patron holding no account", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({ invite_by_mail: true })}
        account={makeAccount()}
      />,
    );

    expect(
      screen.queryByRole("button", { name: /reset/ }),
    ).not.toBeInTheDocument();
  });

  it("says a mailed reset is on its way, worded apart from an invite", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({ account: ACCOUNT })}
        account={makeAccount({
          mailed: { patronId: 7, purpose: PatronCodePurpose.reset },
        })}
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "The reset is on its way. The code is in the patron's mailbox alone.",
    );
  });

  it("words a reset refused with 404 as patron accounts being off", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron({ account: ACCOUNT })}
        account={makeAccount({
          error: {
            patronId: 7,
            write: "reset",
            cause: new ApiError("Not found.", 404),
          },
        })}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Patron accounts need library mode",
    );
  });

  it("closes the account only once the desk confirms", async () => {
    const user = userEvent.setup();
    const account = makeAccount();
    const patron = makePatron({ account: ACCOUNT });
    const confirm = vi.fn<(message?: string) => boolean>(() => false);
    vi.stubGlobal("confirm", confirm);
    renderLocalised(<AccountBox patron={patron} account={account} />);

    await user.click(screen.getByRole("button", { name: "Close account" }));
    expect(account.close).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: "Close account" }));
    expect(account.close).toHaveBeenCalledWith(patron);
  });

  it("words an invite refused with 404 as patron accounts being off", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron()}
        account={makeAccount({
          error: {
            patronId: 7,
            write: "invite",
            cause: new ApiError("Not found.", 404),
          },
        })}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Patron accounts need library mode",
    );
  });

  it("shows another patron's failure in that patron's box alone", () => {
    renderLocalised(
      <AccountBox
        patron={makePatron()}
        account={makeAccount({
          error: {
            patronId: 8,
            write: "invite",
            cause: new ApiError("Not found.", 404),
          },
        })}
      />,
    );

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("speaks German to a German reader", () => {
    renderLocalised(
      <AccountBox patron={makePatron()} account={makeAccount()} />,
      { locale: Locale.de },
    );

    expect(screen.getByText("Kein Zugang")).toBeInTheDocument();
  });
});
