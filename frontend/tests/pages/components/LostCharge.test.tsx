/**
 * Tests for src/pages/components/LostCharge.tsx, drawn in the declare dialog
 * of `LoanLossVerbs` as the screens that offer it hand it in.
 */

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getGetFeeSettingsQueryKey } from "../../../src/api/generated/endpoints/fees/fees";
import { getLostChargeQueryKey } from "../../../src/api/generated/endpoints/loans/loans";
import {
  Locale,
  ReplacementSource,
  type FeeSettingsOut,
  type ReplacementOut,
} from "../../../src/api/generated/model";
import { formatFee } from "../../../src/lib/money";
import LoanLossVerbs, {
  type LoanLossActions,
} from "../../../src/pages/components/LoanLoss";
import LostCharge from "../../../src/pages/components/LostCharge";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";
import { EUR_SETTINGS } from "../SettingsPage/LibrarySettingsPage/feesHarness";

const LOAN = 41;

function actions(overrides: Partial<LoanLossActions> = {}): LoanLossActions {
  return {
    mayDeclare: true,
    mayClaim: false,
    isBusy: false,
    declareLost: vi.fn<(loanId: number, amount?: number | null) => void>(),
    claimReturned: vi.fn<(loanId: number) => void>(),
    withdrawClaim: vi.fn<(loanId: number) => void>(),
    ...overrides,
  };
}

const box = () => screen.findByRole("textbox");

function confirm(dialog: HTMLElement) {
  return within(dialog).getByRole("button", { name: "Declare lost" });
}

describe("the declare dialog, for an admin who may type the replacement", () => {
  let api: MockApi;

  beforeEach(() => {
    api = mockApi();
  });

  const PRICED: ReplacementOut = {
    amount_minor: 1200,
    processing_minor: 250,
    source: ReplacementSource.price,
  };

  /** Opens the declare dialog over a quote and the fee settings. */
  async function declaring(
    quote: ReplacementOut | "refused" = PRICED,
    {
      settings = EUR_SETTINGS,
      locale = Locale.en,
    }: { settings?: FeeSettingsOut; locale?: Locale } = {},
  ) {
    api.on(
      `/api/loans/${LOAN}/replacement`,
      quote === "refused" ? { status: 500, body: {} } : { body: quote },
    );
    api.on("/api/fees/settings", { body: settings });
    const given = actions({ chargeBox: LostCharge });
    const { queryClient } = renderWithProviders(
      <LoanLossVerbs loanId={LOAN} claimed={false} actions={given} />,
      { locale },
    );
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", {
        name: /^(Declare lost|Als verloren melden)$/,
      }),
    );
    return { given, user, queryClient, dialog: screen.getByRole("dialog") };
  }

  it("prefills the replacement from the copy's price and says so", async () => {
    await declaring();

    expect(await box()).toHaveValue("12.00");
    expect(
      screen.getByText("From the copy's purchase price."),
    ).toBeInTheDocument();
  });

  it("names the library's default as the replacement's source", async () => {
    await declaring({ ...PRICED, source: ReplacementSource.default });

    await box();
    expect(
      screen.getByText("The library's default replacement."),
    ).toBeInTheDocument();
  });

  it("says nothing is charged on its own where no amount would be", async () => {
    await declaring({
      amount_minor: null,
      processing_minor: null,
      source: null,
    });

    expect(await box()).toHaveValue("");
    expect(
      screen.getByText(/^Nothing is charged on its own/),
    ).toBeInTheDocument();
  });

  it("declares with no amount when the prefill is left as it was", async () => {
    const { given, user, dialog } = await declaring();

    await box();
    await user.click(confirm(dialog));

    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, undefined);
  });

  it("still names the price once the quote is read again with a new amount", async () => {
    // Read against a prefill recomputed from the new quote, the untouched box
    // would say its amount was typed.
    const { queryClient } = await declaring();
    await box();

    act(() =>
      queryClient.setQueryData(getLostChargeQueryKey(LOAN), {
        ...PRICED,
        amount_minor: 1500,
        processing_minor: 300,
      }),
    );

    // The new processing fee shows the box drew the new quote.
    await screen.findByText(
      `Beside it, a processing fee of ${formatFee(300, "EUR", 2, Locale.en)}.`,
      { normalizer: (text) => text },
    );
    expect(
      screen.getByText("From the copy's purchase price."),
    ).toBeInTheDocument();
  });

  it("declares an amount typed over the prefill in minor units", async () => {
    const { given, user, dialog } = await declaring();

    await user.clear(await box());
    await user.type(screen.getByRole("textbox"), "15.50");
    expect(screen.getByText("Charged as typed.")).toBeInTheDocument();
    await user.click(confirm(dialog));

    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, 1550);
  });

  it("declares with no replacement once the box is cleared", async () => {
    const { given, user, dialog } = await declaring();

    await user.clear(await box());
    expect(screen.getByText("No replacement is charged.")).toBeInTheDocument();
    await user.click(confirm(dialog));

    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, null);
  });

  it("holds the declare shut while the box cannot be read", async () => {
    const { given, user, dialog } = await declaring();

    await user.type(await box(), "x");

    expect(confirm(dialog)).toBeDisabled();
    expect(screen.getByText(/^This amount cannot be read/)).toBeInTheDocument();
    await user.click(confirm(dialog));
    expect(given.declareLost).not.toHaveBeenCalled();
  });

  it("shows the processing fee beside a replacement charged", async () => {
    await declaring();

    await box();
    expect(
      screen.getByText(
        `Beside it, a processing fee of ${formatFee(250, "EUR", 2, Locale.en)}.`,
        { normalizer: (text) => text },
      ),
    ).toBeInTheDocument();
  });

  it("drops the processing fee once no replacement is charged", async () => {
    const { user } = await declaring();

    await user.clear(await box());

    expect(screen.queryByText(/processing fee/)).not.toBeInTheDocument();
  });

  it("offers no box while fees are not in force", async () => {
    const { queryClient } = await declaring(PRICED, {
      settings: { ...EUR_SETTINGS, enabled: false, in_force: false },
    });

    await waitFor(() => {
      expect(
        queryClient.getQueryData(getGetFeeSettingsQueryKey()),
      ).toBeDefined();
      expect(
        queryClient.getQueryData(getLostChargeQueryKey(LOAN)),
      ).toBeDefined();
    });
    await act(async () => {});
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("says the charge could not be read, and declares the computed one", async () => {
    const { given, user, dialog } = await declaring("refused");

    expect(
      await screen.findByText(/^What the declare charges could not be read/),
    ).toBeInTheDocument();
    await user.click(confirm(dialog));
    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, undefined);
  });

  it("asks nothing of the charge of a reader who may not type it", async () => {
    api.on("/api/fees/settings", { body: EUR_SETTINGS });
    renderWithProviders(
      <LoanLossVerbs loanId={LOAN} claimed={false} actions={actions()} />,
    );

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Declare lost" }));

    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(api.calls).toEqual([]);
  });

  it("prefills and reads the replacement in German", async () => {
    const { given, user } = await declaring(PRICED, { locale: Locale.de });

    expect(await box()).toHaveValue("12,00");
    expect(
      screen.getByText("Aus dem Kaufpreis des Exemplars."),
    ).toBeInTheDocument();
    await user.clear(screen.getByRole("textbox"));
    await user.type(screen.getByRole("textbox"), "15,50");
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Als verloren melden",
      }),
    );

    expect(given.declareLost).toHaveBeenCalledExactlyOnceWith(LOAN, 1550);
  });
});
