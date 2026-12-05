/** Tests for src/pages/PatronJoinPage: where a patron spends the desk's invite. */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import PatronJoinPage from "../../../src/pages/PatronJoinPage";
import {
  mockApi,
  onALibraryWithAnImprint,
  renderWithProviders,
  type MockApi,
} from "../../utils";

const JOIN = "/api/patron/join";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

/** Shows where the router is, so a test can see the fragment go. */
function Where() {
  const { pathname, hash } = useLocation();
  return <div aria-label="where">{pathname + hash}</div>;
}

function renderPage(route = "/patron/join", locale: Locale = Locale.en) {
  return renderWithProviders(
    <>
      <PatronJoinPage />
      <Where />
    </>,
    { route, locale },
  );
}

async function fillIn(
  user: ReturnType<typeof userEvent.setup>,
  { again = "a long passphrase" }: { again?: string } = {},
) {
  await user.type(screen.getByLabelText("Username"), "anna.k");
  await user.type(screen.getByLabelText("Password"), "a long passphrase");
  await user.type(screen.getByLabelText("Password again"), again);
}

describe("PatronJoinPage", () => {
  it("fills the code from the link's fragment and takes it off the address", async () => {
    renderPage("/patron/join#code=ABCD-EFGH-JKMN");

    expect(screen.getByLabelText("Invite code")).toHaveValue("ABCD-EFGH-JKMN");
    await waitFor(() =>
      expect(screen.getByLabelText("where")).toHaveTextContent(
        /^\/patron\/join$/,
      ),
    );
  });

  it("sends the code, the username and both passwords, and says the account is open", async () => {
    const user = userEvent.setup();
    api.on(JOIN, { status: 201, body: { username: "anna.k" } }, "POST");
    renderPage("/patron/join#code=ABCD-EFGH-JKMN");

    await fillIn(user);
    await user.click(screen.getByRole("button", { name: "Open account" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Your account anna.k is open.",
    );
    expect(api.lastCall(JOIN, "POST")?.body).toEqual({
      code: "ABCD-EFGH-JKMN",
      username: "anna.k",
      password: "a long passphrase",
      password_again: "a long passphrase",
    });
  });

  it("keeps nothing in storage, the code above all", async () => {
    const user = userEvent.setup();
    api.on(JOIN, { status: 201, body: { username: "anna.k" } }, "POST");
    renderPage("/patron/join#code=ABCD-EFGH-JKMN");

    await fillIn(user);
    await user.click(screen.getByRole("button", { name: "Open account" }));
    await screen.findByRole("status");

    for (const storage of [localStorage, sessionStorage]) {
      for (let index = 0; index < storage.length; index++) {
        const key = storage.key(index) ?? "";
        expect(storage.getItem(key) ?? "").not.toContain("ABCD-EFGH-JKMN");
      }
    }
  });

  it("offers no submit while the two passwords differ, and says so", async () => {
    const user = userEvent.setup();
    renderPage("/patron/join#code=ABCD-EFGH-JKMN");

    await fillIn(user, { again: "another passphrase" });

    expect(screen.getByText("The two passwords differ.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open account" })).toBeDisabled();
  });

  it.each([
    [403, undefined, "This code does not open an account."],
    [409, "taken", "That username is taken. Choose another."],
    [400, "too_common", "That password is one of the most common."],
    [400, "is_username", "The password may not be your username."],
    [400, "is_card_number", "The password may not be your card number."],
    [404, undefined, "This library does not offer patron accounts."],
  ])(
    "words a %i refusal with code %s in the page's own sentence",
    async (status, code, sentence) => {
      const user = userEvent.setup();
      api.on(
        JOIN,
        {
          status,
          body: { detail: code ? { message: "server words", code } : "x" },
        },
        "POST",
      );
      renderPage("/patron/join#code=ABCD-EFGH-JKMN");

      await fillIn(user);
      await user.click(screen.getByRole("button", { name: "Open account" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    },
  );

  it("speaks German to a German reader", () => {
    renderPage("/patron/join", Locale.de);

    expect(
      screen.getByRole("heading", {
        name: "Eigenen Zugang zur Bibliothek eröffnen",
      }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Einladungscode")).toHaveValue("");
  });
});

describe("the legal pages under the form", () => {
  it("links the library's imprint on a library", async () => {
    onALibraryWithAnImprint(api);
    renderPage();
    expect(
      await screen.findByRole("link", { name: "Imprint" }),
    ).toHaveAttribute("href", "/legal/imprint");
  });
});
