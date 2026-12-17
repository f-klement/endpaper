/**
 * The OpenAthens card: drawn in library mode alone, naming the callback
 * address and what OpenAthens is told, saved trimmed with the API key sent
 * only by its own Save or Remove, and a refusal shown.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import type { OpenAthensSettingsOut } from "../../../../../src/api/generated/model";
import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

const SETTINGS = "/api/openathens/settings";

let api: MockApi;

const STORED: OpenAthensSettingsOut = {
  connection_uri:
    "https://login.openathens.net/api/v1/example.org/organisation/123/local-auth/session",
  connection_id: "conn-1",
  has_api_key: true,
  api_key_unreadable: false,
  pseudonym_key_unreadable: false,
  configured: true,
};

function libraryMode(on: boolean) {
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: on,
    },
  });
}

function lastWrite() {
  return api.lastCall(SETTINGS, "PUT")?.body;
}

beforeEach(() => {
  api = mockApi();
  libraryMode(true);
  api.on(/\/api\/settings$/, {
    body: {
      google_books_enabled: false,
      google_books_api_key_preview: "",
      has_google_books_api_key: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
    },
  });
  api.on("/api/lcp/settings", {
    body: {
      version: "v1",
      license_server_url: "",
      status_server_url: "",
      username: "",
      has_password: false,
      password_unreadable: false,
      provider_uri: "",
      configured: false,
    },
  });
  api.on(SETTINGS, { body: STORED }, "GET");
  api.on(SETTINGS, { body: STORED }, "PUT");
});

describe("OpenAthensSection", () => {
  it("is not drawn and not asked for in a household", async () => {
    libraryMode(false);
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Overdue reminders" });
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );
    expect(screen.queryByText("OpenAthens")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes(SETTINGS))).toBe(false);
  });

  it("names the callback address to enter at OpenAthens", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        new RegExp(`${window.location.origin}/patron/openathens`),
      ),
    ).toBeInTheDocument();
  });

  it("says what OpenAthens is told about a patron", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        /the name of the patron's category\. Never a name, a card number or an address/,
      ),
    ).toBeInTheDocument();
  });

  it("never shows the stored API key", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(await screen.findByLabelText("API key")).toHaveValue("");
  });

  it("saves the connection trimmed and leaves the API key to its own Save", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const id = await screen.findByLabelText("Connection ID");
    await user.clear(id);
    await user.type(id, "  conn-2  ");
    await user.type(screen.getByLabelText("API key"), "typed, not saved");
    await user.click(
      screen.getByRole("button", { name: "Save OpenAthens settings" }),
    );

    await waitFor(() =>
      expect(lastWrite()).toEqual({
        connection_uri: STORED.connection_uri,
        connection_id: "conn-2",
      }),
    );
  });

  it("saves a typed API key beside the drafted connection", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("API key"), "k3y");
    await user.click(screen.getByRole("button", { name: "Save the API key" }));

    await waitFor(() =>
      expect(lastWrite()).toEqual({
        connection_uri: STORED.connection_uri,
        connection_id: "conn-1",
        api_key: "k3y",
      }),
    );
  });

  it("clears the stored API key only through its own button", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Remove the stored API key" }),
    );

    await waitFor(() => expect(lastWrite()).toMatchObject({ api_key: "" }));
  });

  it("shows the server's refusal of a value", async () => {
    api.on(
      SETTINGS,
      {
        status: 422,
        body: { detail: "Enter the Connection URI as OpenAthens shows it." },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Save OpenAthens settings" }),
    );

    expect(
      await screen.findByText(
        "Enter the Connection URI as OpenAthens shows it.",
      ),
    ).toBeInTheDocument();
  });

  it("says it stays off until every setting is filled", async () => {
    api.on(
      SETTINGS,
      { body: { ...STORED, has_api_key: false, configured: false } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        /OpenAthens stays off until every setting is filled/,
      ),
    ).toBeInTheDocument();
  });

  it("warns that saving an API key gives every patron a new account while the pseudonym key cannot be opened", async () => {
    api.on(
      SETTINGS,
      { body: { ...STORED, pseudonym_key_unreadable: true } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        /every patron then reaches OpenAthens as a new account/,
      ),
    ).toHaveAttribute("role", "alert");
  });

  it("is drawn in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: "de" });

    expect(
      await screen.findByRole("button", {
        name: "OpenAthens-Einstellungen speichern",
      }),
    ).toBeInTheDocument();
  });
});
