/**
 * Tests for AccountSettingsPage/components/LcpPassphrase.tsx.
 *
 * Presentational, so it is drawn from a state object built by hand, as the
 * Readwise card's test does; the verbs are spies.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Locale } from "../../../../../src/api/generated/model";
import LcpPassphrase from "../../../../../src/pages/SettingsPage/AccountSettingsPage/components/LcpPassphrase";
import type { UseLcpPassphraseResult } from "../../../../../src/pages/SettingsPage/AccountSettingsPage/hooks";
import { renderLocalised } from "../../../../utils";

function stateOf(
  overrides: Partial<UseLcpPassphraseResult> = {},
): UseLcpPassphraseResult {
  return {
    isOffered: true,
    passphrase: { has_passphrase: false, hint: null },
    isLoading: false,
    error: null,
    save: vi.fn<UseLcpPassphraseResult["save"]>(),
    isSaving: false,
    saveError: null,
    ...overrides,
  };
}

function draw(state: UseLcpPassphraseResult, locale: Locale = Locale.en) {
  return renderLocalised(<LcpPassphrase state={state} />, { locale });
}

const passphrase = () => screen.getByLabelText("Passphrase");
const hint = () => screen.getByLabelText("Hint");

describe("LcpPassphrase", () => {
  it("draws nothing while LCP is not offered", () => {
    const { container } = draw(stateOf({ isOffered: false }));

    expect(container).toBeEmptyDOMElement();
  });

  it("says it is experimental and that no passphrase is set yet", () => {
    draw(stateOf());

    expect(
      screen.getByText(/verified against the test profile only/),
    ).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(
      "No passphrase is set",
    );
    expect(
      screen.getByRole("button", { name: "Save passphrase" }),
    ).toBeDisabled();
  });

  it("shows the hint of a passphrase set, never the passphrase", () => {
    draw(
      stateOf({ passphrase: { has_passphrase: true, hint: "Our first cat" } }),
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "A passphrase is set. Its hint: Our first cat",
    );
    expect(passphrase()).toHaveValue("");
    expect(
      screen.getByRole("button", { name: "Replace passphrase" }),
    ).toBeVisible();
  });

  it("keeps saving refused until both fields are filled", async () => {
    draw(stateOf());

    await userEvent.type(passphrase(), "a long passphrase");
    await userEvent.type(hint(), "   ");

    expect(
      screen.getByRole("button", { name: "Save passphrase" }),
    ).toBeDisabled();
  });

  it("saves the passphrase as typed and empties both fields once taken", async () => {
    const save = vi.fn<UseLcpPassphraseResult["save"]>(
      (_passphrase, _hint, onSaved) => onSaved(),
    );
    draw(stateOf({ save }));

    await userEvent.type(passphrase(), " a long passphrase ");
    await userEvent.type(hint(), " Our first cat ");
    await userEvent.click(
      screen.getByRole("button", { name: "Save passphrase" }),
    );

    expect(save).toHaveBeenCalledWith(
      " a long passphrase ",
      "Our first cat",
      expect.any(Function),
    );
    expect(passphrase()).toHaveValue("");
    expect(hint()).toHaveValue("");
  });

  it("reports a refused passphrase in the server's words", () => {
    draw(
      stateOf({
        saveError: "Choose a passphrase that is not your account password.",
      }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choose a passphrase that is not your account password.",
    );
  });

  it("speaks German", () => {
    draw(stateOf(), Locale.de);

    expect(screen.getByRole("status")).toHaveTextContent(
      "Es ist keine Passphrase gesetzt",
    );
  });
});
