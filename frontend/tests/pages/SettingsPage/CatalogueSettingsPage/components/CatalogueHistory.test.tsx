/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/CatalogueHistory.tsx.
 *
 * Who changed the catalogue configuration and what, in words, in library mode
 * only.
 */

import { screen } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import type {
  CatalogueRosterEventOut,
  SettingsOut,
} from "../../../../../src/api/generated/model";
import CatalogueHistory from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/CatalogueHistory";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

const LIBRARY = { library_mode: true } as SettingsOut;

function event(
  over: Partial<CatalogueRosterEventOut>,
): CatalogueRosterEventOut {
  return {
    id: 1,
    changed_at: "2026-11-25T10:00:00Z",
    actor_name: "Ada",
    action: "plan_changed",
    subject: null,
    before: null,
    after: null,
    ...over,
  };
}

function serve(events: CatalogueRosterEventOut[]) {
  api.on("/api/settings/catalogue-history", { body: events }, "GET");
}

it("says who changed a timeout, on which catalogue, from what to what", async () => {
  serve([
    event({
      action: "fork_edited",
      subject: "dnb",
      before: { timeout_seconds: 3 },
      after: { timeout_seconds: 6 },
    }),
  ]);
  renderWithProviders(<CatalogueHistory settings={LIBRARY} />);
  expect(
    await screen.findByText(
      /Ada changed the timeout of German National Library from 3 to 6 seconds\./,
    ),
  ).toBeInTheDocument();
});

it("names a registry pick in the reader's language", async () => {
  serve([
    event({
      action: "picked",
      subject: "nls",
      after: { name: "National Library of Scotland", base_url: "x" },
    }),
  ]);
  renderWithProviders(<CatalogueHistory settings={LIBRARY} />, {
    locale: "de",
  });
  expect(
    await screen.findByText(
      /Ada hat Schottische Nationalbibliothek ausgewählt\./,
    ),
  ).toBeInTheDocument();
});

it("names a subject the catalogue does not know by the name it recorded", async () => {
  serve([
    event({
      action: "added",
      subject: "added_7",
      after: { name: "Regional union catalogue" },
    }),
  ]);
  renderWithProviders(<CatalogueHistory settings={LIBRARY} />);
  expect(
    await screen.findByText(
      /Ada added the catalogue Regional union catalogue\./,
    ),
  ).toBeInTheDocument();
});

it("still draws an action a newer build recorded", async () => {
  serve([event({ action: null })]);
  renderWithProviders(<CatalogueHistory settings={LIBRARY} />);
  expect(
    await screen.findByText(/Ada made a change this version cannot describe\./),
  ).toBeInTheDocument();
});

it("asks nothing and draws nothing outside library mode", () => {
  renderWithProviders(
    <CatalogueHistory settings={{ library_mode: false } as SettingsOut} />,
  );
  expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  expect(api.calls).toHaveLength(0);
});
