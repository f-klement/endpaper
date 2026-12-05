/** Tests for src/pages/PublicCataloguePage/LegalPage.tsx: one legal page at `/legal/:page`, on a library alone. */

import { screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { LegalPage } from "../../../src/pages/PublicCataloguePage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const LEGAL = "/api/library/legal/public";

let api: MockApi;

function features(libraryMode: boolean) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: libraryMode,
      public_catalogue_published: false,
    },
  });
}

function renderAt(route: string, locale: Locale = Locale.en) {
  return renderWithProviders(
    <Routes>
      <Route path="/legal/:page" element={<LegalPage />} />
    </Routes>,
    { route, locale },
  );
}

beforeEach(() => {
  api = mockApi().on(LEGAL, {
    body: {
      address: "",
      imprint: { text: "Run by the town of **Exampleton**.", link: "" },
      privacy: { text: "", link: "" },
      accessibility: { text: "", link: "", conformance: "full" },
    },
  });
});

describe("LegalPage", () => {
  it("draws a written page under its name", async () => {
    features(true);
    renderAt("/legal/imprint");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Imprint" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Exampleton")).toBeInTheDocument();
  });

  it("says a page with neither text nor link is not written", async () => {
    features(true);
    renderAt("/legal/privacy");
    expect(
      await screen.findByText("This page has not been written yet."),
    ).toBeInTheDocument();
  });

  it("states the conformance status in German", async () => {
    features(true);
    renderAt("/legal/accessibility", Locale.de);
    expect(
      await screen.findByText(
        "Diese Website ist mit den Anforderungen an die Barrierefreiheit vollständig vereinbar.",
      ),
    ).toBeInTheDocument();
  });

  it("asks nothing in a household and finds no page", async () => {
    features(false);
    renderAt("/legal/imprint");
    expect(
      await screen.findByText("This page has not been written yet."),
    ).toBeInTheDocument();
    expect(api.lastCall(LEGAL)).toBeUndefined();
  });

  it("finds no page under a name that is not one", async () => {
    features(true);
    renderAt("/legal/terms");
    expect(
      await screen.findByText("This page has not been written yet."),
    ).toBeInTheDocument();
  });
});
