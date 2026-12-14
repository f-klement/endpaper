/**
 * Tests for src/pages/SettingsPage/DevicesSettingsPage/DevicesSettingsPage.tsx.
 *
 * The register is an admin's and is refused under proxy auth, so what matters
 * is the request **not** made: a member, or any reader under proxy auth, is
 * never asked about the stations or the print roles their printers share.
 */

import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { getGetSettingsQueryKey } from "../../../../src/api/generated/endpoints/settings/settings";
import { AuthMode } from "../../../../src/api/generated/model";
import DevicesSettingsPage from "../../../../src/pages/SettingsPage/DevicesSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

const SETTINGS = {
  google_books_enabled: false,
  google_books_api_key_preview: "",
  has_google_books_api_key: false,
  goodreads_lookup_enabled: false,
  default_locale: "en",
  library_mode: true,
};

const JOINED = {
  id: 3,
  kind: "station",
  label: "Shelf phone",
  state: "enrolled",
  member: "kim",
  enrolled_by: "admin",
  created_at: "2026-11-20T10:00:00Z",
  enrolled_at: "2026-11-20T10:01:00Z",
  expires_at: null,
  pass_ends_at: "2026-12-20T10:01:00Z",
  last_seen_at: null,
  online: true,
  judged_at: "2026-11-20T12:00:00Z",
  printers: [],
  reported_at: null,
  reported_browser: null,
  reported_cameras: null,
  reported_usb_printers: null,
  wedge_seen_at: null,
};

beforeEach(() => {
  api = mockApi();
  api.on("/api/settings/features", {
    body: { goodreads_lookup_enabled: false, default_locale: "en" },
  });
  api.on(/\/api\/settings$/, { body: SETTINGS });
  api.on("/api/stations", { body: [JOINED] }, "GET");
  api.on(/\/api\/users$/, { body: [] });
  api.on("/api/labels/stocks", { body: [] });
  api.on("/api/print/roles", { body: [] }, "GET");
});

const stationCalls = () =>
  api.calls.filter(
    (call) =>
      call.url.includes("/api/stations") || call.url.includes("/api/print/"),
  );

describe("DevicesSettingsPage", () => {
  it("draws the joined devices for an admin", async () => {
    renderWithProviders(<DevicesSettingsPage mode={AuthMode.local} />);
    expect(await screen.findByText("Online now")).toBeInTheDocument();
  });

  it("draws the print roles for an admin", async () => {
    api.on(
      "/api/print/roles",
      {
        body: [
          {
            role: "pickup_slip",
            paper: "a4",
            stock: null,
            slip_format: "a4_four_strips",
            slip_layout: "tail",
            slip_layouts: ["tail", "flag", "both_ends"],
            automatic: false,
            holders: [],
            waiting: 2,
            online: 0,
            per_sheet: 1,
            timing: {},
          },
        ],
      },
      "GET",
    );
    renderWithProviders(<DevicesSettingsPage mode={AuthMode.local} />);
    expect(
      await screen.findByText("2 waiting, no printer online."),
    ).toBeInTheDocument();
  });

  it("saves an automatic print switch to the settings record", async () => {
    api.on(
      "/api/settings",
      { body: { ...SETTINGS, print_card_at_issue: true } },
      "PUT",
    );
    renderWithProviders(<DevicesSettingsPage mode={AuthMode.local} />);
    fireEvent.click(
      await screen.findByRole("checkbox", {
        name: /^Queue a card when a card number is issued/,
      }),
    );
    expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
    expect(api.lastCall("/api/settings", "PUT")?.body).toEqual({
      print_card_at_issue: true,
    });
  });

  it("asks nothing about the stations under proxy auth", async () => {
    const { queryClient } = renderWithProviders(
      <DevicesSettingsPage mode={AuthMode.proxy} />,
    );
    // The record has landed once its own query holds data; the zero delay
    // turn after it lets the page hear of it, as it hears on a timer, and
    // render. A render enabling the list would ask for it inside that turn.
    await waitFor(() =>
      expect(queryClient.getQueryData(getGetSettingsQueryKey())).toBeDefined(),
    );
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(stationCalls()).toEqual([]);
  });

  it("says under proxy auth why the page holds no devices", async () => {
    renderWithProviders(<DevicesSettingsPage mode={AuthMode.proxy} />);
    expect(
      await screen.findByText(/No device joins while a proxy signs people in/),
    ).toBeInTheDocument();
  });

  it("tells a member the page is an admin's and asks nothing about the stations", async () => {
    api.on(/\/api\/settings$/, { status: 403, body: { detail: "no" } });
    renderWithProviders(<DevicesSettingsPage mode={AuthMode.local} />);
    expect(
      await screen.findByText("Only an admin can change these."),
    ).toBeInTheDocument();
    expect(stationCalls()).toEqual([]);
  });
});
