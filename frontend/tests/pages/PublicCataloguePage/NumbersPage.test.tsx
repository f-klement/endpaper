/** Tests for src/pages/PublicCataloguePage/NumbersPage.tsx: "the library in numbers" at `/catalogue/numbers`. */

import { screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { NumbersPage } from "../../../src/pages/PublicCataloguePage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const YEARS = /\/api\/public\/numbers$/;
const YEAR = /\/api\/public\/numbers\/\d{4}$/;

let api: MockApi;

function features(shown: boolean) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: true,
      public_catalogue_published: true,
      public_numbers_shown: shown,
    },
  });
}

function renderAt(route: string) {
  return renderWithProviders(
    <Routes>
      <Route path="/catalogue/numbers" element={<NumbersPage />} />
    </Routes>,
    { route },
  );
}

beforeEach(() => {
  api = mockApi()
    .on(YEARS, { body: { years: [2025, 2024] } })
    .on(YEAR, (url) => ({
      body: {
        year: Number(url.slice(-4)),
        lines: [
          { key: "loans", value: 1234, complete: true, fewer_than: null },
          { key: "visits", value: 80, complete: false, fewer_than: null },
          { key: "active_users", value: 0, complete: true, fewer_than: 5 },
        ],
      },
    }));
});

describe("NumbersPage", () => {
  it("draws the newest year's totals, a partial one as a floor", async () => {
    features(true);
    renderAt("/catalogue/numbers");
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "The library in numbers, 2025",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText("1,234")).toBeInTheDocument();
    expect(screen.getByText("at least 80")).toBeInTheDocument();
    expect(api.lastCall(YEAR)?.url).toMatch(/\/2025$/);
  });

  it("reads the year the address names", async () => {
    features(true);
    renderAt("/catalogue/numbers?year=2024");
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "The library in numbers, 2024",
      }),
    ).toBeInTheDocument();
    expect(api.lastCall(YEAR)?.url).toMatch(/\/2024$/);
  });

  it("says nothing is published and asks nothing while switched off", async () => {
    features(false);
    renderAt("/catalogue/numbers");
    expect(
      await screen.findByText("This library does not publish its figures."),
    ).toBeInTheDocument();
    expect(api.lastCall(YEARS)).toBeUndefined();
    expect(api.lastCall(YEAR)).toBeUndefined();
  });

  it("says fewer than five where too few users would name somebody", async () => {
    features(true);
    renderAt("/catalogue/numbers");
    expect(await screen.findByText("fewer than 5")).toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });

  it("says nothing is published for a year the server does not serve", async () => {
    features(true);
    api.on(YEAR, { status: 404, body: { detail: "Year not found" } });
    renderAt("/catalogue/numbers?year=2019");
    expect(
      await screen.findByText("This library does not publish its figures."),
    ).toBeInTheDocument();
  });
});
