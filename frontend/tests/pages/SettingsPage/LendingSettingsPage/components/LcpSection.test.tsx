/**
 * The Readium LCP card: drawn in library mode alone, saved whole with the
 * password sent only by its own Save or Remove, the Status Server dropped for a v2
 * server, a test offered once every setting is filled, a stored
 * password the key cannot open named, and a refused read shown.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import type { LcpSettingsOut } from "../../../../../src/api/generated/model";
import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

const STORED: LcpSettingsOut = {
  version: "v1",
  license_server_url: "http://10.0.0.5:8989",
  status_server_url: "http://10.0.0.5:8990",
  username: "endpaper",
  has_password: true,
  password_unreadable: false,
  provider_uri: "https://library.example.org",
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

function stored(changes: Partial<LcpSettingsOut> = {}) {
  api.on("/api/lcp/settings", { body: { ...STORED, ...changes } }, "GET");
}

function lastWrite() {
  return api.lastCall("/api/lcp/settings", "PUT")?.body;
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
  stored();
  api.on("/api/lcp/settings", { body: STORED }, "PUT");
});

describe("LcpSection", () => {
  it("is not drawn and not asked for in a household", async () => {
    libraryMode(false);
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Overdue reminders" });
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );
    expect(screen.queryByText("Readium LCP")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes("/api/lcp/"))).toBe(
      false,
    );
  });

  it("says it is experimental and verified against the test profile only", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(/verified against the test profile only/),
    ).toBeInTheDocument();
  });

  it("saves every field trimmed and leaves the password to its own Save", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const provider = await screen.findByLabelText("Provider URI");
    await user.clear(provider);
    await user.type(provider, "  urn:library  ");
    await user.type(screen.getByLabelText("Password"), "typed, not saved");
    await user.click(screen.getByRole("button", { name: "Save LCP settings" }));

    await waitFor(() =>
      expect(lastWrite()).toEqual({
        version: "v1",
        license_server_url: "http://10.0.0.5:8989",
        status_server_url: "http://10.0.0.5:8990",
        username: "endpaper",
        provider_uri: "urn:library",
      }),
    );
  });

  it("never shows the stored password", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(await screen.findByLabelText("Password")).toHaveValue("");
  });

  it("saves a typed password beside the drafted addresses", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const license = await screen.findByLabelText("License Server address");
    await user.clear(license);
    await user.type(license, "http://10.0.0.6:8989");
    await user.type(screen.getByLabelText("Password"), "s3cret");
    await user.click(screen.getByRole("button", { name: "Save the password" }));

    await waitFor(() =>
      expect(lastWrite()).toMatchObject({
        license_server_url: "http://10.0.0.6:8989",
        password: "s3cret",
      }),
    );
  });

  it("clears the stored password only through its own button", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", {
        name: "Remove the stored password",
      }),
    );

    await waitFor(() => expect(lastWrite()).toMatchObject({ password: "" }));
  });

  it("drops the Status Server for a v2 server", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Server version"),
      "v2",
    );

    expect(
      screen.queryByLabelText("Status Server address"),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save LCP settings" }));
    await waitFor(() =>
      expect(lastWrite()).toMatchObject({
        version: "v2",
        status_server_url: "",
      }),
    );
  });

  it("shows the server's refusal of a value", async () => {
    api.on(
      "/api/lcp/settings",
      {
        status: 422,
        body: {
          detail:
            "Enter an http or https address with no user name, query or fragment.",
        },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Save LCP settings" }),
    );

    expect(
      await screen.findByText(/no user name, query or fragment/),
    ).toBeInTheDocument();
  });

  it("asks for a password the key cannot open to be entered again", async () => {
    stored({ password_unreadable: true, configured: false });
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(/Stored under a different encryption key/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove the stored password" }),
    ).toBeInTheDocument();
  });

  it("shows a refused read rather than vanishing", async () => {
    api.on(
      "/api/lcp/settings",
      { status: 500, body: { detail: "The LCP settings could not be read." } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText("The LCP settings could not be read."),
    ).toBeInTheDocument();
  });

  it("offers no test until every setting is filled", async () => {
    stored({ provider_uri: "", configured: false });
    renderWithProviders(<LendingSettingsPage />);

    expect(await screen.findByText(/^Not configured/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Test the servers" }),
    ).not.toBeInTheDocument();
  });

  it("says how the servers answered a test", async () => {
    api.on("/api/lcp/test", { body: { outcome: "refused" } }, "POST");
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Test the servers" }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "A server refused the username or password.",
    );
  });

  it("is drawn in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: "de" });

    expect(
      await screen.findByRole("button", {
        name: "LCP-Einstellungen speichern",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/nur gegen das Testprofil geprüft/),
    ).toBeInTheDocument();
  });
});
