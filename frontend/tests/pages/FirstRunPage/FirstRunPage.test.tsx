/**
 * Tests for src/pages/FirstRunPage/FirstRunPage.tsx: household or library,
 * and the one write each Done sends.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale, type SettingsOut } from "../../../src/api/generated/model";
import FirstRunPage from "../../../src/pages/FirstRunPage";
import {
  expectRequest,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";

let api: MockApi;

function makeSettings(overrides: Partial<SettingsOut> = {}): SettingsOut {
  return {
    default_locale: Locale.en,
    goodreads_lookup_enabled: true,
    google_books_api_key_preview: "",
    google_books_enabled: false,
    has_google_books_api_key: false,
    setup_pending: true,
    ...overrides,
  };
}

function render(settings: Partial<SettingsOut> = {}) {
  api.on(/\/api\/settings$/, { body: makeSettings(settings) }, "GET");
  api.on(
    /\/api\/settings$/,
    { body: makeSettings({ setup_pending: false }) },
    "PUT",
  );
  return renderWithProviders(<FirstRunPage />, { route: "/setup" });
}

beforeEach(() => {
  api = mockApi();
});

describe("FirstRunPage", () => {
  it("writes library mode off and nothing else for a household", async () => {
    render();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Household/ }));

    await waitFor(() =>
      expect(expectRequest(api, /\/api\/settings$/, "PUT").body).toEqual({
        library_mode: false,
      }),
    );
  });

  it("writes the kind's switches as changed before Done", async () => {
    render();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^Library/ }));
    await user.click(
      screen.getByRole("button", { name: /School or institution/ }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: /Remind card holders by mail/ }),
    );
    await user.click(screen.getByRole("button", { name: "Done" }));

    await waitFor(() =>
      expect(expectRequest(api, /\/api\/settings$/, "PUT").body).toEqual({
        library_mode: true,
        public_catalogue_enabled: false,
        public_availability_enabled: false,
        public_catalogue_indexing_enabled: false,
        overdue_patron_mail_enabled: false,
      }),
    );
  });

  it("asks before Done puts the catalogue online, and writes nothing until confirmed", async () => {
    render();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^Library/ }));
    await user.click(screen.getByRole("button", { name: /Public library/ }));
    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(api.lastCall(/\/api\/settings$/, "PUT")).toBeUndefined();
    await user.click(screen.getByRole("button", { name: "Put it online" }));
    await waitFor(() =>
      expect(expectRequest(api, /\/api\/settings$/, "PUT").body).toMatchObject({
        library_mode: true,
        public_catalogue_enabled: true,
      }),
    );
  });

  it("asks before a library run again becomes a household", async () => {
    render({ setup_pending: false, library_mode: true });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Household/ }));

    expect(api.lastCall(/\/api\/settings$/, "PUT")).toBeUndefined();
    await user.click(
      screen.getByRole("button", { name: "Run as a household" }),
    );
    await waitFor(() =>
      expect(expectRequest(api, /\/api\/settings$/, "PUT").body).toEqual({
        library_mode: false,
      }),
    );
  });

  it("starts a run again from the switches as stored", async () => {
    render({
      setup_pending: false,
      library_mode: true,
      public_catalogue_indexing_enabled: true,
    });

    expect(
      await screen.findByRole("checkbox", {
        name: /Let search engines index it/,
      }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: /Catalogue online/ }),
    ).not.toBeChecked();
  });
});
