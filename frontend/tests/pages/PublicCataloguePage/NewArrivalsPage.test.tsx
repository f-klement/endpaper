/** Tests for src/pages/PublicCataloguePage/NewArrivalsPage.tsx: "new on the shelf" at `/catalogue/new`. */

import { screen, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { NewArrivalsPage } from "../../../src/pages/PublicCataloguePage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const NEW = /\/api\/public\/new$/;

let api: MockApi;

function book(id: number, title: string) {
  return {
    id,
    title,
    author: "Ann Lee",
    authors: ["Ann Lee"],
    year: 1999,
    cover_url: null,
    tags: [],
    classifications: [],
    categories: [],
  };
}

function features(shown: boolean) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: true,
      public_catalogue_published: true,
      public_new_arrivals_shown: shown,
    },
  });
}

function renderPage() {
  return renderWithProviders(
    <Routes>
      <Route path="/catalogue/new" element={<NewArrivalsPage />} />
    </Routes>,
    { route: "/catalogue/new" },
  );
}

beforeEach(() => {
  api = mockApi().on(NEW, {
    body: [book(9, "Newest Book"), book(4, "Older Book")],
  });
});

describe("NewArrivalsPage", () => {
  it("lists the titles in the order the server sends, each linked to its record", async () => {
    features(true);
    renderPage();
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "New on the shelf",
      }),
    ).toBeInTheDocument();
    const links = within(await screen.findByRole("list")).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/catalogue/9",
      "/catalogue/4",
    ]);
  });

  it("says nothing is listed and asks nothing while switched off", async () => {
    features(false);
    renderPage();
    expect(
      await screen.findByText("This library does not list its new titles."),
    ).toBeInTheDocument();
    expect(api.lastCall(NEW)).toBeUndefined();
  });

  it("says nothing is listed when the server answers not found", async () => {
    features(true);
    api.on(NEW, { status: 404, body: { detail: "Not found" } });
    renderPage();
    expect(
      await screen.findByText("This library does not list its new titles."),
    ).toBeInTheDocument();
  });

  it("says so when nothing has been added", async () => {
    features(true);
    api.on(NEW, { body: [] });
    renderPage();
    expect(
      await screen.findByText("Nothing has been added yet."),
    ).toBeInTheDocument();
  });
});
