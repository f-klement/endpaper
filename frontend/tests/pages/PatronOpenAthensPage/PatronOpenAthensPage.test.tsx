/** Tests for src/pages/PatronOpenAthensPage: where OpenAthens sends a patron, who signs in, is told what goes to OpenAthens, and is sent on. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { clearPatronToken, setPatronToken } from "../../../src/api/mutator";
import PatronOpenAthensPage from "../../../src/pages/PatronOpenAthensPage";
import {
  heldOpen,
  mockApi,
  onALibraryWithAnImprint,
  renderWithProviders,
  type MockApi,
} from "../../utils";

const SESSION = "/api/patron/openathens/session";
const ROUTE = "/patron/openathens?returnData=opaque%2Bpacket";

let api: MockApi;

beforeEach(() => {
  clearPatronToken();
  api = onALibraryWithAnImprint(mockApi())
    .on("/api/patron/sign-in", { body: { access_token: "patron-jwt" } }, "POST")
    .on("/api/patron/me", {
      body: {
        first_name: "Anna",
        surname: "Kern",
        given_names: "Anna",
        card_last_four: "4711",
        password_set_at: null,
        password_set_via: null,
      },
    });
});

function renderPage(route = ROUTE, locale: Locale = Locale.en) {
  return renderWithProviders(<PatronOpenAthensPage />, { route, locale });
}

describe("PatronOpenAthensPage", () => {
  it("says what OpenAthens is told before the patron signs in", async () => {
    renderPage();

    expect(
      await screen.findByText(/never your name or card number/),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes(SESSION))).toBe(false);
  });

  it("sends the returnData on once the patron has signed in", async () => {
    api.on(SESSION, heldOpen().respond, "POST");
    renderPage();
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Username"), "anna.k");
    await user.type(screen.getByLabelText("Password"), "a long passphrase");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Taking you to OpenAthens",
    );
    expect(api.lastCall(SESSION, "POST")?.body).toEqual({
      return_data: "opaque+packet",
    });
  });

  it("offers nothing to sign in to without a returnData", async () => {
    setPatronToken("patron-jwt");
    renderPage("/patron/openathens");

    expect(
      await screen.findByText(/There is nothing to sign in to here/),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes(SESSION))).toBe(false);
  });

  it("tells a patron with an expired card why they were not sent on", async () => {
    api.on(
      SESSION,
      { status: 403, body: { detail: "The library card has expired." } },
      "POST",
    );
    setPatronToken("patron-jwt");
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your library card has expired.",
    );
  });

  it("is drawn in German", async () => {
    renderPage(ROUTE, Locale.de);

    expect(
      await screen.findByRole("heading", { name: "Bei OpenAthens anmelden" }),
    ).toBeInTheDocument();
  });
});
