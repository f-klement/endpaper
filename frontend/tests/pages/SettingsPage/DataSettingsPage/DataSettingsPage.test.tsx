/**
 * Tests for src/pages/SettingsPage/DataSettingsPage/DataSettingsPage.tsx.
 *
 * The archive, and the accounts an admin uses to see the library the way an
 * ordinary member does. What matters most here is the request that is **not**
 * made: the test accounts endpoint is admin only, so a member who cannot use it
 * must never be asked, or every visit is a 403 for everybody.
 *
 * A switch is a sign in on another account, so it ends where a login ends: the
 * handler the login form uses, and away from a screen the new account is not an
 * admin of.
 */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthMode } from "../../../../src/api/generated/model";
import DataSettingsPage from "../../../../src/pages/SettingsPage/DataSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";
import { answersOf } from "../../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../../property";
import { forget, overSchema } from "../../../schemaPage";

let api: MockApi;

type PageProps = React.ComponentProps<typeof DataSettingsPage>;

function render(props: Partial<PageProps> = {}) {
  return renderWithProviders(
    <DataSettingsPage mode={AuthMode.local} onSignIn={() => {}} {...props} />,
  );
}

const SETTINGS = {
  google_books_enabled: false,
  google_books_api_key_preview: "",
  has_google_books_api_key: false,
  goodreads_lookup_enabled: false,
  default_locale: "en",
};

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
    },
  });
  api.on(/\/api\/settings$/, { body: SETTINGS });
  // Every test that reaches the admin block asks for these, and an
  // unstubbed request throws.
  api.on("/api/users/test-accounts", { body: [] });
  api.on("/api/users/password-resets", { body: [] });
  api.on("/api/users/verification", { body: [] });
  api.on("/api/backup/scheduled", { body: { at: null, stale: false } });
  api.on(/\/api\/users$/, { body: [] });
  // The reset queue is drawn only where this deployment resets a password at
  // all, and the answer is the server's rather than a derivation from `mode`.
  api.on("/auth/config", {
    body: {
      auth_mode: AuthMode.local,
      registration_enabled: true,
      password_reset_enabled: true,
      verification_required: false,
    },
  });
});

describe("DataSettingsPage", () => {
  describe("test accounts", () => {
    const TESTER = {
      id: 7,
      username: "tester",
      is_admin: false,
      created_at: "2026-01-01T12:00:00Z",
    };

    it("lists them for an admin", async () => {
      api.on("/api/users/test-accounts", { body: [TESTER] });
      render();

      expect(await screen.findByText("tester")).toBeInTheDocument();
    });

    it("is not asked for at all by a member who cannot use it", async () => {
      // The endpoint is admin only, and every member reaches this page for the
      // language switch. Asking anyway would be a 403 on every visit.
      api.on(
        /\/api\/settings$/,
        { status: 403, body: { detail: "Admins only" } },
        "GET",
      );
      render();

      await screen.findByText("Only an admin can change these.");
      expect(api.lastCall("/api/users/test-accounts")).toBeUndefined();
    });

    it("draws no card a member would be refused", async () => {
      // **This route's gate is the weakest of the six and this is what holds
      // it.** On the other admin screens every card consumes `settings`, so a
      // card moved out of `AdminSettings` and made a sibling does not compile.
      // Neither `BackupSection` nor `TestAccounts` takes that prop, so here the
      // same mistake typechecks and passes every other test on the file: a
      // member refused by `GET /api/settings` is then shown the sentence *and*,
      // above it, Download a backup and Restore. Both endpoints are
      // `require_admin`, so it is an offer the API refuses rather than a leak,
      // and an offer the API refuses is still a defect.
      api.on(
        /\/api\/settings$/,
        { status: 403, body: { detail: "Admins only" } },
        "GET",
      );
      render();

      await screen.findByText("Only an admin can change these.");
      expect(
        screen.queryByRole("heading", { name: "Backup" }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("heading", { name: "Test accounts" }),
      ).not.toBeInTheDocument();
    });

    it("creates one and asks for the list again", async () => {
      api.on("/api/users/test-accounts", { body: [] });
      render();
      const user = userEvent.setup();

      fireEvent.change(await screen.findByLabelText("Username"), {
        target: { value: "tester" },
      });
      fireEvent.change(screen.getByLabelText("Password"), {
        target: { value: "pw12345678" },
      });
      api.on("/api/users/test-accounts", { status: 201, body: TESTER }, "POST");
      await user.click(
        screen.getByRole("button", { name: "Create test account" }),
      );

      await waitFor(() =>
        expect(api.lastCall("/api/users/test-accounts", "POST")?.body).toEqual({
          username: "tester",
          password: "pw12345678",
        }),
      );
    });

    it("switches with the password the admin supplies", async () => {
      api.on("/api/users/test-accounts", { body: [TESTER] });
      api.on("/auth/switch", {
        body: {
          access_token: "switch-token",
          token_type: "bearer",
          user: TESTER,
        },
      });
      const onSignIn = vi.fn<PageProps["onSignIn"]>();
      render({ onSignIn });
      const user = userEvent.setup();

      await user.click(
        await screen.findByRole("button", { name: "Switch to tester" }),
      );
      fireEvent.change(screen.getByLabelText("Password for tester"), {
        target: { value: "pw12345678" },
      });
      await user.click(screen.getByRole("button", { name: "Switch" }));

      await waitFor(() =>
        expect(onSignIn).toHaveBeenCalledWith(TESTER, "switch-token"),
      );
      expect(api.lastCall("/auth/switch", "POST")?.body).toEqual({
        username: "tester",
        password: "pw12345678",
      });
    });

    it("reports a refused switch rather than pretending it worked", async () => {
      api.on("/api/users/test-accounts", { body: [TESTER] });
      api.on("/auth/switch", {
        status: 401,
        body: { detail: "Incorrect password for that account" },
      });
      const onSignIn = vi.fn<PageProps["onSignIn"]>();
      render({ onSignIn });
      const user = userEvent.setup();

      await user.click(
        await screen.findByRole("button", { name: "Switch to tester" }),
      );
      fireEvent.change(screen.getByLabelText("Password for tester"), {
        target: { value: "wrong" },
      });
      await user.click(screen.getByRole("button", { name: "Switch" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Incorrect password for that account",
      );
      expect(onSignIn).not.toHaveBeenCalled();
    });
  });

  describe("getting back in", () => {
    it("draws the queue where this deployment resets a password", async () => {
      render();

      expect(
        await screen.findByText("Password reset requests"),
      ).toBeInTheDocument();
    });

    it("draws nothing where the password is held elsewhere", async () => {
      // Under ldap and proxy every request into that queue is refused at the
      // route, so the section could only ever be empty beside a hint describing
      // a mechanism that cannot run.
      api.on("/auth/config", {
        body: {
          auth_mode: AuthMode.ldap,
          registration_enabled: false,
          password_reset_enabled: false,
          verification_required: false,
        },
      });
      render();

      expect(await screen.findByText("Test accounts")).toBeInTheDocument();
      expect(
        screen.queryByText("Password reset requests"),
      ).not.toBeInTheDocument();
    });
  });

  describe("the server's own backup", () => {
    it("warns an admin where the server calls it stale", async () => {
      api.on("/api/backup/scheduled", { body: { at: null, stale: true } });
      render();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "over two days old",
      );
    });

    it("is not asked for by a member who cannot read it", async () => {
      api.on(
        /\/api\/settings$/,
        { status: 403, body: { detail: "Admins only" } },
        "GET",
      );
      render();

      await screen.findByText("Only an admin can change these.");
      expect(api.lastCall("/api/backup/scheduled")).toBeUndefined();
    });
  });
});

/** How many entries an answer holds, or -1 for one that is not a list. */
const entries = (body: unknown) => (Array.isArray(body) ? body.length : -1);

describe("DataSettingsPage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do. Every
  // request this page makes for a signed in account declares a 401 beside its
  // 200, and an admin only one a 403, so both are drawn as well.
  it("is drawn no test account and one", async () => {
    await witness(answersOf("list_test_accounts"), {
      "is no test account": (answer) => entries(answer.body) === 0,
      "is a test account": (answer) => entries(answer.body) > 0,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.record({
          mode: fc.constantFrom(...Object.values(AuthMode)),
          answers: fc.gen(),
        }),
        async ({ mode, answers }) => {
          try {
            const rendered = await overSchema(
              <DataSettingsPage mode={mode} onSignIn={() => {}} />,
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
