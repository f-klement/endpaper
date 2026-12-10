/**
 * Tests for src/pages/SettingsPage/AccountSettingsPage/AccountSettingsPage.tsx.
 *
 * One field for the member, and the whole list for an admin. What is worth
 * pinning here is the boundary rather than the form: **a member is shown no
 * member list at all, not a refusal**, because announcing that other people's
 * addresses exist somewhere is the disclosure this feature was scoped to avoid.
 *
 * And the 409, which is the one refusal this screen explains rather than
 * reports: an admin has every right and still cannot write an address the
 * directory owns, so an error banner would send them looking for a permission
 * that does not exist.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it } from "vitest";

import AccountSettingsPage from "../../../../src/pages/SettingsPage/AccountSettingsPage";
import { makeUser } from "../../../factories";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../utils";
import { answersOf } from "../../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../../property";
import { forget, overSchema } from "../../../schemaPage";

let api: MockApi;

const MINE = {
  id: 1,
  username: "kim",
  email: null as string | null,
  editable: true,
  from_directory: false,
};

function render(isAdmin = false) {
  return renderWithProviders(
    <AccountSettingsPage currentUser={makeUser({ is_admin: isAdmin })} />,
  );
}

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on("/api/users/me/email", { body: MINE });
  // Stubbed as a 403 so that a member reaching it would meet the real answer.
  // Nothing should reach it: see the request count assertion below.
  api.on("/api/users/emails", { status: 403, body: { detail: "Admins only" } });
  api.on("/api/kosync/account", {
    body: { username: "kim", has_password: false, password_set_at: null },
  });
  api.on("/api/kosync/inbox", { body: [] });
  api.on("/api/readwise/account", { body: READWISE_NONE });
  api.on("/api/users/me/reports", {
    body: { monthly: false, weekly: false, yearly: false },
  });
});

const READWISE_NONE = {
  has_token: false,
  token_set_at: null,
  last_run_at: null,
  last_outcome: null,
  waiting_count: 0,
  waiting: [],
};

describe("AccountSettingsPage Readwise", () => {
  it("sends the token once and keeps no copy of it on the page", async () => {
    const user = userEvent.setup();
    api.on(
      "/api/readwise/token",
      {
        body: {
          ...READWISE_NONE,
          has_token: true,
          token_set_at: "2026-10-15T08:00:00Z",
        },
      },
      "PUT",
    );
    render();

    const field = await screen.findByLabelText("Readwise access token");
    await user.type(field, "rw0123456789abcdef");
    await user.click(screen.getByRole("button", { name: "Save token" }));

    await screen.findByRole("button", { name: "Fetch now" });
    expect(api.lastCall("/api/readwise/token", "PUT")?.body).toEqual({
      token: "rw0123456789abcdef",
    });
    expect(field).toHaveValue("");
  });

  it("lists the Readwise books no book here matched", async () => {
    api.on("/api/readwise/account", {
      body: {
        ...READWISE_NONE,
        has_token: true,
        last_run_at: "2026-10-15T08:00:00Z",
        last_outcome: "synced",
        waiting_count: 1,
        waiting: [{ title: "Dune", author: "Frank Herbert" }],
      },
    });
    render();

    expect(await screen.findByText("Dune, Frank Herbert")).toBeInTheDocument();
    expect(
      screen.getByText(/match no single book here: 1\./),
    ).toBeInTheDocument();
  });
});

describe("AccountSettingsPage KOReader sync", () => {
  it("shows a minted password once, beside the username a device uses", async () => {
    const user = userEvent.setup();
    api.on(
      "/api/kosync/account/password",
      { status: 201, body: { username: "kim", password: "abcdefghjkmnpqrs" } },
      "POST",
    );
    render();

    await user.click(
      await screen.findByRole("button", { name: "Make a sync password" }),
    );

    expect(await screen.findByText("abcdefghjkmnpqrs")).toBeInTheDocument();
    expect(screen.getByText(/shown only this once/)).toBeInTheDocument();
  });

  it("says plainly when no sync password was ever made", async () => {
    render();

    expect(
      await screen.findByText("You have no sync password yet."),
    ).toBeInTheDocument();
  });

  it("offers no sign out before a sync password exists", async () => {
    render();
    await screen.findByText("You have no sync password yet.");

    expect(
      screen.queryByRole("button", { name: "Sign out every device" }),
    ).not.toBeInTheDocument();
  });

  it("says when the sync password was made, and offers a new one or a sign out", async () => {
    api.on("/api/kosync/account", {
      body: {
        username: "kim",
        has_password: true,
        password_set_at: "2026-10-15T08:00:00Z",
      },
    });
    render();

    expect(
      await screen.findByText(/Your sync password was made on/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Make a new sync password" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sign out every device" }),
    ).toBeInTheDocument();
  });

  it("counts the documents waiting for a book", async () => {
    api.on("/api/kosync/inbox", {
      body: [
        {
          document: "0123456789abcdef0123456789abcdef",
          percentage: 0.1,
          device: "Kobo",
          pushed_at: "2026-10-15T08:00:00Z",
          title: null,
          authors: null,
          filename: null,
          book_id: null,
        },
      ],
    });
    render();

    expect(
      await screen.findByText(/Documents waiting for a book: 1\./),
    ).toBeInTheDocument();
  });
});

describe("AccountSettingsPage", () => {
  it("offers the caller their own address", async () => {
    render();

    expect(await screen.findByLabelText("Your address")).toHaveValue("");
  });

  it("shows a member no member list and no refusal about one", async () => {
    render();
    await screen.findByLabelText("Your address");

    expect(screen.queryByText("Member addresses")).not.toBeInTheDocument();
    expect(screen.queryByText(/Only an admin/)).not.toBeInTheDocument();
  });

  it("does not ask an admin endpoint on a member's behalf", async () => {
    // It did, and the 403 was thrown away: a guaranteed refusal per page load,
    // in the server log and the browser console, on the one settings screen
    // every member is meant to use. The prop gates the request; `require_admin`
    // is still what allows it.
    render();
    await screen.findByLabelText("Your address");

    expect(
      api.calls.filter((call) => call.url.includes("/api/users/emails")),
    ).toEqual([]);
  });

  it("sends what was typed", async () => {
    render();
    const field = await screen.findByLabelText("Your address");

    await userEvent.type(field, "kim@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(api.lastCall("/api/users/me/email", "PUT")?.body).toEqual({
        email: "kim@example.org",
      });
    });
  });

  it("sends null for an emptied field, which is what clears it", async () => {
    api.on("/api/users/me/email", {
      body: { ...MINE, email: "kim@example.org" },
    });
    render();
    const field = await screen.findByLabelText("Your address");
    await waitFor(() => expect(field).toHaveValue("kim@example.org"));

    await userEvent.clear(field);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(api.lastCall("/api/users/me/email", "PUT")?.body).toEqual({
        email: null,
      });
    });
  });

  it("cannot save a field nobody has changed", async () => {
    api.on("/api/users/me/email", {
      body: { ...MINE, email: "kim@example.org" },
    });
    render();
    await waitFor(() =>
      expect(screen.getByLabelText("Your address")).toHaveValue(
        "kim@example.org",
      ),
    );

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("draws a directory owned address as text with where to change it", async () => {
    api.on("/api/users/me/email", {
      body: { ...MINE, email: "kim@directory.example", editable: false },
    });
    render();

    expect(
      await screen.findByText("kim@directory.example"),
    ).toBeInTheDocument();
    expect(screen.getByText(/comes from the directory/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Your address")).not.toBeInTheDocument();
  });

  // #103. An empty editable box left "nobody set one" and "it did not load"
  // looking the same, and the member who was never asked for an address is the
  // one who most needs telling that the field is theirs.
  it("says plainly when no address is set", async () => {
    api.on("/api/users/me/email", { body: MINE });
    render();

    expect(await screen.findByText("None set.")).toBeInTheDocument();
  });

  it("says nothing about none when an address is set", async () => {
    api.on("/api/users/me/email", {
      body: { ...MINE, email: "kim@example.org" },
    });
    render();

    await screen.findByDisplayValue("kim@example.org");
    expect(screen.queryByText(/None set/)).not.toBeInTheDocument();
  });

  it("tells a directory member the directory supplies none and this is theirs", async () => {
    // Editable **and** from a directory: the account appeared at a first sign
    // in and the directory carries no address attribute. `editable` alone reads
    // the same as a local account that has not set one.
    api.on("/api/users/me/email", {
      body: { ...MINE, from_directory: true },
    });
    render();

    expect(
      await screen.findByText(/The directory supplies none/),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Your address")).toBeInTheDocument();
  });

  it("explains a 409 rather than reporting it as an error", async () => {
    api.on(
      "/api/users/me/email",
      {
        status: 409,
        body: { detail: "This address comes from the directory." },
      },
      "PUT",
    );
    render();
    const field = await screen.findByLabelText("Your address");

    await userEvent.type(field, "kim@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(/the directory's to set/),
    ).toBeInTheDocument();
  });

  it("draws no error banner beside the explained 409", async () => {
    api.on(
      "/api/users/me/email",
      {
        status: 409,
        body: { detail: "This address comes from the directory." },
      },
      "PUT",
    );
    render();
    const field = await screen.findByLabelText("Your address");

    await userEvent.type(field, "kim@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText(/the directory's to set/);

    // The server's own sentence is what an error banner would print. Other
    // sections on this page draw alerts of their own, so a role is no witness.
    expect(
      screen.queryByText("This address comes from the directory."),
    ).not.toBeInTheDocument();
  });

  describe("as an admin", () => {
    beforeEach(() => {
      api.on("/api/users/emails", {
        body: [
          MINE,
          {
            id: 2,
            username: "sam",
            email: null,
            editable: true,
            from_directory: false,
          },
          {
            id: 3,
            username: "alex",
            email: "alex@directory.example",
            editable: false,
            from_directory: true,
          },
          // The middle case, and the admin list had no row of it, which is why
          // nothing caught the sentence being second person: sam is local and
          // empty, alex is a directory row the directory owns.
          {
            id: 4,
            username: "robin",
            email: null,
            editable: true,
            from_directory: true,
          },
        ],
      });
    });

    // #103. An admin looking for the row whose reminders go nowhere reads a
    // word rather than hunting for the box that happens to be empty.
    it("names the rows that have no address", async () => {
      render(true);

      // **Three, not two**, and the third is the reason to say so here: an
      // admin's own address is drawn twice on this page, once in their own
      // section and once as their row of the member list, which is every
      // member and includes them. So the plain "None set." rows are the
      // caller's own twice and sam's once. Alex has an address, and robin's
      // row carries the directory sentence instead.
      expect(await screen.findAllByText("None set.")).toHaveLength(3);
      expect(
        screen.getByText(/The directory supplies none/),
      ).toBeInTheDocument();
    });

    it("lists every member beside their address", async () => {
      render(true);

      expect(await screen.findByText("Member addresses")).toBeInTheDocument();
      expect(screen.getByLabelText("sam")).toHaveValue("");
      expect(screen.getByText("alex@directory.example")).toBeInTheDocument();
    });

    it("writes one member's address to that member's route", async () => {
      render(true);
      const field = await screen.findByLabelText("sam");

      await userEvent.type(field, "sam@example.org");
      // **Sam's own Save, found through sam's own form**, rather than the last
      // of the "Save" buttons on the page. That positional locator meant this
      // test asserted about whichever member the fixture happened to list last,
      // and it broke the moment a fourth member was added for a different
      // reason. Every row draws the same accessible name, so the form is the
      // only handle that says which row.
      const row = field.closest("form");
      expect(row).not.toBeNull();
      await userEvent.click(within(row!).getByRole("button", { name: "Save" }));

      await waitFor(() => {
        expect(api.lastCall("/api/users/2/email", "PUT")?.body).toEqual({
          email: "sam@example.org",
        });
      });
    });

    it("offers no field at all for a directory owned row", async () => {
      render(true);
      await screen.findByText("Member addresses");

      expect(screen.queryByLabelText("alex")).not.toBeInTheDocument();
    });
  });
});

/** A field of an answer, or `undefined` for one that is not an object. */
const field = (body: unknown, key: string) =>
  (body as Record<string, unknown> | undefined)?.[key];

describe("AccountSettingsPage report mail", () => {
  const OFF = { monthly: false, weekly: false, yearly: false };

  it("shows a member no report mail and asks for none", async () => {
    render();
    await screen.findByLabelText("Your address");

    expect(screen.queryByText("Report mail")).not.toBeInTheDocument();
    expect(
      api.calls.filter((call) => call.url.includes("/api/users/me/reports")),
    ).toEqual([]);
  });

  it("offers an admin a switch for each report, all off", async () => {
    render(true);
    await screen.findByLabelText("Monthly report");

    for (const name of ["Monthly report", "Weekly report", "Yearly report"]) {
      expect(screen.getByLabelText(name)).not.toBeChecked();
    }
  });

  it("sends all three switches with the one turned on", async () => {
    api.on("/api/users/me/reports", { body: { ...OFF, monthly: true } });
    render(true);

    await userEvent.click(await screen.findByLabelText("Weekly report"));

    await waitFor(() => {
      expect(api.lastCall("/api/users/me/reports", "PUT")?.body).toEqual({
        monthly: true,
        weekly: true,
        yearly: false,
      });
    });
  });
});

function libraryMode(on: boolean) {
  api.on("/api/settings/features", {
    body: {
      google_books_ready: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: on,
      public_catalogue_published: false,
      patron_accounts_offered: false,
    },
  });
}

const lcpCalls = () =>
  api.calls.filter((call) => call.url.includes("/api/lcp/passphrase"));

// The section is the hook's three answers drawn: hidden on a 404, which is a
// library whose LCP server is not configured; shown with the refusal on any
// other error; and never asked outside library mode.
describe("AccountSettingsPage LCP passphrase", () => {
  it("offers the passphrase in a library whose LCP server is configured", async () => {
    libraryMode(true);
    api.on("/api/lcp/passphrase", {
      body: { has_passphrase: false, hint: null },
    });
    render();

    expect(await screen.findByText("LCP passphrase")).toBeInTheDocument();
  });

  it("hides the section, with no refusal, when the server answers 404", async () => {
    libraryMode(true);
    const answer = heldOpen();
    api.on("/api/lcp/passphrase", answer.respond);
    render();

    // Drawn while the question is out, so its going away is the 404's doing.
    await screen.findByText("LCP passphrase");
    answer.release({ status: 404, body: { detail: "LCP is not configured" } });

    await waitFor(() => {
      expect(screen.queryByText("LCP passphrase")).not.toBeInTheDocument();
    });
    expect(screen.queryByText("LCP is not configured")).not.toBeInTheDocument();
  });

  it("reports any other refusal inside the section", async () => {
    libraryMode(true);
    api.on("/api/lcp/passphrase", {
      status: 500,
      body: { detail: "The passphrase store is unavailable" },
    });
    render();

    expect(
      await screen.findByText("The passphrase store is unavailable"),
    ).toBeInTheDocument();
    expect(screen.getByText("LCP passphrase")).toBeInTheDocument();
  });

  it("asks nothing and draws nothing outside library mode", async () => {
    libraryMode(false);
    render();
    await screen.findByLabelText("Your address");
    await waitFor(() => {
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true);
    });

    expect(screen.queryByText("LCP passphrase")).not.toBeInTheDocument();
    expect(lcpCalls()).toEqual([]);
  });
});

describe("AccountSettingsPage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do. Every
  // request this page makes for a signed in account declares a 401 beside its
  // 200, and an admin only one a 403, so both are drawn as well.
  it("is drawn an account with an address and one without", async () => {
    await witness(answersOf("get_my_email"), {
      "has no address": (answer) => field(answer.body, "email") === null,
      "has an address": (answer) =>
        typeof field(answer.body, "email") === "string",
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.record({ admin: fc.boolean(), answers: fc.gen() }),
        async ({ admin, answers }) => {
          try {
            const rendered = await overSchema(
              <AccountSettingsPage
                currentUser={makeUser({ is_admin: admin })}
              />,
              answers,
            );
            expect(rendered.problems).toEqual([]);
            return rendered;
          } finally {
            forget();
          }
        },
        {
          "showed a value an answer carried": (_, rendered) =>
            rendered.echoed > 0,
        },
      ),
    ).toBe(PROFILE.runs);
  });
});
