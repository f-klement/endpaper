/** Tests for src/pages/PatronResetPage: a patron asks for a reset code and spends it on a new password. */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { clearPatronToken, patronToken } from "../../../src/api/mutator";
import PatronResetPage from "../../../src/pages/PatronResetPage";
import {
  mockApi,
  onALibraryWithAnImprint,
  renderWithProviders,
  type MockApi,
} from "../../utils";

const REQUEST = "/api/patron/reset/request";
/** The reset alone: a string would match the request beneath it too. */
const RESET = /\/api\/patron\/reset$/;
const SIGN_IN = "/api/patron/sign-in";
const CODE = "ABCD-EFGH-JKMN";

let api: MockApi;

beforeEach(() => {
  clearPatronToken();
  api = mockApi()
    .on(REQUEST, { status: 202 }, "POST")
    .on(RESET, { status: 204 }, "POST");
});

/** Shows where the router is, so a test can see the fragment go. */
function Where() {
  const { pathname, hash } = useLocation();
  return <div aria-label="where">{pathname + hash}</div>;
}

function renderPage(route = "/patron/reset", locale: Locale = Locale.en) {
  return renderWithProviders(
    <>
      <PatronResetPage />
      <Where />
    </>,
    { route, locale },
  );
}

async function askFor(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.type(screen.getByLabelText("Username or email address"), name);
  await user.click(screen.getByRole("button", { name: "Send a code" }));
  await screen.findByRole("status");
}

async function choose(
  user: ReturnType<typeof userEvent.setup>,
  password: string,
  again = password,
) {
  await user.type(screen.getByLabelText("New password"), password);
  await user.type(screen.getByLabelText("Password again"), again);
}

/**
 * Record every key and value written to `storage` while `body` runs. On the
 * instance and put back in a `finally`, as `tests/storageRefusal.ts` explains.
 */
async function writesTo(
  storage: Storage,
  body: () => Promise<void>,
): Promise<string[]> {
  const original = storage.setItem;
  const writes: string[] = [];
  Object.defineProperty(storage, "setItem", {
    configurable: true,
    writable: true,
    value: (key: string, value: string) => {
      writes.push(`${key}=${value}`);
      original.call(storage, key, value);
    },
  });
  try {
    await body();
  } finally {
    Object.defineProperty(storage, "setItem", {
      configurable: true,
      writable: true,
      value: original,
    });
  }
  return writes;
}

describe("PatronResetPage, asking for a code", () => {
  it("shows the same page for a known name and an unknown one, as the server answers both alike", async () => {
    const user = userEvent.setup();
    const known = renderPage();
    await askFor(user, "anna.k");
    const afterKnown = known.container.innerHTML.replace("anna.k", "NAME");
    known.unmount();

    const unknown = renderPage();
    await askFor(user, "nobody");
    const afterUnknown = unknown.container.innerHTML.replace("nobody", "NAME");

    expect(afterUnknown).toBe(afterKnown);
    expect(screen.getByRole("status")).toHaveTextContent(
      "If an account matches, a code is on its way to its email address. No email on file? Ask at the desk.",
    );
  });

  it("sends the name typed, trimmed", async () => {
    const user = userEvent.setup();
    renderPage();

    await askFor(user, "  anna@example.org ");

    expect(api.lastCall(REQUEST, "POST")?.body).toEqual({
      name: "anna@example.org",
    });
  });

  it("says too many requests in words that name nobody", async () => {
    const user = userEvent.setup();
    api.on(REQUEST, { status: 429, body: { detail: "Slow down." } }, "POST");
    renderPage();

    await user.type(screen.getByLabelText("Username or email address"), "x");
    await user.click(screen.getByRole("button", { name: "Send a code" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again later, or ask at the desk.",
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("turns to the new password form for a patron already holding a code", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole("button", { name: "I have a code" }));

    expect(screen.getByLabelText("Reset code")).toHaveValue("");
  });
});

describe("PatronResetPage, setting a new password", () => {
  it("fills the code from the link's fragment and takes it off the address", async () => {
    renderPage(`/patron/reset#code=${CODE}`);

    expect(screen.getByLabelText("Reset code")).toHaveValue(CODE);
    await waitFor(() =>
      expect(screen.getByLabelText("where")).toHaveTextContent(
        /^\/patron\/reset$/,
      ),
    );
  });

  it("sends the code and both passwords, says it is set, and signs nobody in", async () => {
    const user = userEvent.setup();
    renderPage(`/patron/reset#code=${CODE}`);

    await choose(user, "a long passphrase");
    await user.click(screen.getByRole("button", { name: "Set password" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Your new password is set.",
    );
    expect(api.lastCall(RESET, "POST")?.body).toEqual({
      code: CODE,
      password: "a long passphrase",
      password_again: "a long passphrase",
    });
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/patron",
    );
    expect(patronToken()).toBeNull();
    expect(api.lastCall(SIGN_IN)).toBeUndefined();
  });

  it("offers no submit for a password shorter than eight characters", async () => {
    const user = userEvent.setup();
    renderPage(`/patron/reset#code=${CODE}`);

    await choose(user, "seven77");

    expect(screen.getByRole("button", { name: "Set password" })).toBeDisabled();
  });

  it("offers no submit while the two passwords differ, and says so", async () => {
    const user = userEvent.setup();
    renderPage(`/patron/reset#code=${CODE}`);

    await choose(user, "a long passphrase", "another passphrase");

    expect(screen.getByText("The two passwords differ.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set password" })).toBeDisabled();
  });

  it.each([
    [400, "too_common", "That password is one of the most common."],
    [400, "is_username", "The password may not be your username."],
    [400, "is_card_number", "The password may not be your card number."],
  ])(
    "refuses a password the server's rules refuse (%i %s), empties both fields and signs nobody in",
    async (status, code, sentence) => {
      const user = userEvent.setup();
      api.on(
        RESET,
        { status, body: { detail: { message: "server words", code } } },
        "POST",
      );
      renderPage(`/patron/reset#code=${CODE}`);

      await choose(user, "password1");
      await user.click(screen.getByRole("button", { name: "Set password" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
      expect(screen.getByLabelText("New password")).toHaveValue("");
      expect(screen.getByLabelText("Password again")).toHaveValue("");
      expect(screen.getByLabelText("Reset code")).toHaveValue(CODE);
      expect(patronToken()).toBeNull();
    },
  );

  it("says a used or expired code sets nothing, in one sentence whatever the reason", async () => {
    const user = userEvent.setup();
    api.on(RESET, { status: 403, body: { detail: "No." } }, "POST");
    renderPage(`/patron/reset#code=${CODE}`);

    await choose(user, "a long passphrase");
    await user.click(screen.getByRole("button", { name: "Set password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This code does not set a password. It may have expired or been used already; ask for a new one.",
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(patronToken()).toBeNull();
  });

  it("writes neither the name asked for nor the code nor the password nor a token to storage", async () => {
    let session: string[] = [];
    const local = await writesTo(localStorage, async () => {
      session = await writesTo(sessionStorage, async () => {
        const user = userEvent.setup();
        const asking = renderPage();
        await askFor(user, "anna@example.org");
        asking.unmount();
        renderPage(`/patron/reset#code=${CODE}`);
        await choose(user, "a long passphrase");
        await user.click(screen.getByRole("button", { name: "Set password" }));
        await screen.findByRole("status");
      });
    });

    for (const write of [...local, ...session]) {
      expect(write).not.toContain("anna@example.org");
      expect(write).not.toContain(CODE);
      expect(write).not.toContain("a long passphrase");
      expect(write).not.toContain("endpaper.patron-token");
    }
  });

  it("speaks German to a German reader", () => {
    renderPage("/patron/reset", Locale.de);

    expect(
      screen.getByRole("heading", { name: "Neues Passwort setzen" }),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Benutzername oder Mailadresse"),
    ).toBeInTheDocument();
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
