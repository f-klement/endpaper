/** Tests for src/pages/PatronsPage/components/GuarantorBox.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Locale, type PatronOut } from "../../../../src/api/generated/model";
import GuarantorBox from "../../../../src/pages/PatronsPage/components/GuarantorBox";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const GUARANTOR = "/api/patrons/7/guarantor";

const ADA = {
  id: 3,
  surname: "Lovelace",
  given_names: "Ada",
  card_number: "A-1003",
};

function makePatron(overrides: Partial<PatronOut> = {}): PatronOut {
  return {
    id: 7,
    card_number: "A-1007",
    surname: "Byron",
    given_names: "Lena",
    enrolled_at: "2026-01-01T12:00:00Z",
    ...overrides,
  };
}

let api: MockApi;

beforeEach(() => {
  api = mockApi()
    .on(GUARANTOR, { body: makePatron({ guaranteed_by: ADA }) }, "PUT")
    .on(GUARANTOR, { body: makePatron() }, "DELETE");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function refusedWith(code: string) {
  api.on(
    GUARANTOR,
    { status: 409, body: { detail: { message: "Refused.", code } } },
    "PUT",
  );
}

async function nameByCard(card: string, locale: Locale = Locale.en) {
  const user = userEvent.setup();
  renderWithProviders(<GuarantorBox patron={makePatron()} />, { locale });
  const words =
    locale === Locale.de
      ? {
          name: "Bürgschaft eintragen",
          card: "Ausweisnummer der bürgenden Person",
          save: "Speichern",
        }
      : {
          name: "Name a guarantor",
          card: "The guarantor's card number",
          save: "Save",
        };
  await user.click(screen.getByRole("button", { name: words.name }));
  await user.type(screen.getByLabelText(words.card), card);
  await user.click(screen.getByRole("button", { name: words.save }));
}

describe("GuarantorBox", () => {
  it("names a guarantor by the card the desk types", async () => {
    await nameByCard(" A-1003 ");

    await vi.waitFor(() =>
      expect(api.lastCall(GUARANTOR, "PUT")?.body).toEqual({
        card_number: "A-1003",
      }),
    );
  });

  it("closes the card field once the guarantor is named", async () => {
    await nameByCard("A-1003");

    expect(
      await screen.findByRole("button", { name: "Name a guarantor" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("The guarantor's card number")).toBeNull();
  });

  it("says who answers for the patron, with their card", () => {
    renderWithProviders(
      <GuarantorBox patron={makePatron({ guaranteed_by: ADA })} />,
    );

    expect(
      screen.getByText("Answered for by Ada Lovelace (A-1003)"),
    ).toBeInTheDocument();
  });

  it("removes the guarantor only once the desk confirms", async () => {
    const asked = vi.fn<(message: string) => boolean>(() => false);
    vi.stubGlobal("confirm", asked);
    const user = userEvent.setup();
    renderWithProviders(
      <GuarantorBox patron={makePatron({ guaranteed_by: ADA })} />,
    );
    const remove = screen.getByRole("button", { name: "Remove the guarantor" });

    await user.click(remove);
    expect(api.lastCall(GUARANTOR, "DELETE")).toBeUndefined();
    expect(asked).toHaveBeenCalledWith(
      "Remove Ada Lovelace as guarantor of Lena Byron? Notices then go to Lena Byron again.",
    );

    asked.mockReturnValue(true);
    await user.click(remove);
    await vi.waitFor(() =>
      expect(api.lastCall(GUARANTOR, "DELETE")).toBeDefined(),
    );
  });

  it("says whom a guarantor answers for and offers them no guarantor", () => {
    const lena = {
      id: 7,
      surname: "Byron",
      given_names: "Lena",
      card_number: "A-1007",
    };
    const max = {
      id: 8,
      surname: "Byron",
      given_names: null,
      card_number: "A-1008",
    };
    renderWithProviders(
      <GuarantorBox patron={makePatron({ id: 3, guarantees: [lena, max] })} />,
    );

    expect(
      screen.getByText("Answers for Lena Byron (A-1007); Byron (A-1008)"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Name a guarantor" }),
    ).toBeNull();
  });

  it.each([
    ["guarantor_unknown", "No patron carries this card number."],
    ["own_guarantor", "A patron cannot answer for themselves."],
    [
      "guarantor_has_a_guarantor",
      "This card's patron has a guarantor of their own and cannot be one.",
    ],
    [
      "child_guarantees_others",
      "This patron answers for others and cannot have a guarantor.",
    ],
    ["card_withdrawn", "This card was replaced: ask for the current one."],
  ])("words the refusal %s", async (code, words) => {
    refusedWith(code);
    await nameByCard("A-1003");

    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it("words a refusal in German", async () => {
    refusedWith("own_guarantor");
    await nameByCard("A-1007", Locale.de);

    expect(
      await screen.findByText("Niemand kann für sich selbst bürgen."),
    ).toBeInTheDocument();
  });
});
