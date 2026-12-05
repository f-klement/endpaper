/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues/AddedCataloguesSection.tsx.
 *
 * The section hides itself where the server does not offer typed catalogues,
 * lists each one, switches and removes it by its key, and words a refusal in
 * the reader's language.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import {
  getGetCatalogueHistoryQueryKey,
  getListAddedCataloguesQueryKey,
} from "../../../../../../src/api/generated/endpoints/settings/settings";
import { Locale } from "../../../../../../src/api/generated/model";
import { de } from "../../../../../../src/i18n";
import AddedCataloguesSection from "../../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues";
import {
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../../../utils";

const LIST = "/api/settings/added-catalogues";
const ROW = /\/api\/settings\/added-catalogues\/added_1$/;

let api: MockApi;

function catalogue(over: Record<string, unknown> = {}) {
  return {
    key: "added_1",
    label: "Regional catalogue",
    enabled: true,
    added_at: "2026-11-26T12:00:00",
    base_url: "https://catalogue.example.org/sru",
    transport: "sru",
    reader: "marc_plain",
    timeout_seconds: 5,
    lookup_records: 1,
    retries_as_isbn10: false,
    sru_version: "1.1",
    query_language: "cql",
    record_schema: "marcxml",
    isbn_index: "bath.isbn",
    record_charset: null,
    ...over,
  };
}

beforeEach(() => {
  api = mockApi();
});

it("draws nothing once the server answers that it offers none", async () => {
  api.on(LIST, { status: 404, body: { detail: "Not Found" } });
  const { queryClient } = renderWithProviders(<AddedCataloguesSection />);

  await waitFor(() =>
    expect(
      queryClient.getQueryState(getListAddedCataloguesQueryKey())?.status,
    ).toBe("error"),
  );
  expect(screen.queryByText("Catalogues added by address")).toBeNull();
});

it("shows a list that failed for any other reason", async () => {
  api.on(LIST, { status: 500, body: { detail: "The database is gone." } });
  renderWithProviders(<AddedCataloguesSection />);

  expect(await screen.findByText("The database is gone.")).toBeInTheDocument();
});

it("lists a catalogue with its protocol, address and date", async () => {
  api.on(LIST, { body: [catalogue()] });
  renderWithProviders(<AddedCataloguesSection />);

  expect(
    await screen.findByText(
      "SRU at https://catalogue.example.org/sru. Added on 11/26/2026.",
    ),
  ).toBeInTheDocument();
});

it("says when none has been added", async () => {
  api.on(LIST, { body: [] });
  renderWithProviders(<AddedCataloguesSection />);

  expect(
    await screen.findByText("No catalogue has been added."),
  ).toBeInTheDocument();
});

it("switches a catalogue off by its key", async () => {
  api.on(LIST, { body: [catalogue()] });
  api.on(ROW, { body: catalogue({ enabled: false }) }, "PATCH");
  renderWithProviders(<AddedCataloguesSection />);

  const toggle = await screen.findByRole("checkbox", {
    name: "Regional catalogue",
  });
  await userEvent.click(toggle);

  await waitFor(() => expect(toggle).not.toBeChecked());
  expect(api.lastCall(ROW, "PATCH")?.body).toEqual({ enabled: false });
});

it("drops the catalogue history once a switch is taken", async () => {
  api.on(LIST, { body: [catalogue()] });
  api.on(ROW, { body: catalogue({ enabled: false }) }, "PATCH");
  const { queryClient } = renderWithProviders(<AddedCataloguesSection />);
  const refreshed = vi.spyOn(queryClient, "invalidateQueries");

  await userEvent.click(
    await screen.findByRole("checkbox", { name: "Regional catalogue" }),
  );

  await waitFor(() =>
    expect(refreshed).toHaveBeenCalledWith({
      queryKey: getGetCatalogueHistoryQueryKey(),
    }),
  );
});

it("words a refused switch in the reader's language and leaves it off", async () => {
  api.on(LIST, { body: [catalogue({ enabled: false })] });
  api.on(
    ROW,
    {
      status: 400,
      body: { detail: { message: "That host answers...", code: "not_public" } },
    },
    "PATCH",
  );
  renderWithProviders(<AddedCataloguesSection />, { locale: Locale.de });

  const toggle = await screen.findByRole("checkbox", {
    name: "Regional catalogue",
  });
  await userEvent.click(toggle);

  expect(
    await screen.findByText(de["catalogues.added.refused.not_public"]),
  ).toBeInTheDocument();
  expect(toggle).not.toBeChecked();
});

it("removes a catalogue once the removal is confirmed", async () => {
  api.on(LIST, { body: [catalogue()] });
  api.on(ROW, { status: 204 }, "DELETE");
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderWithProviders(<AddedCataloguesSection />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Remove Regional catalogue" }),
  );

  await waitFor(() =>
    expect(
      screen.queryByRole("checkbox", { name: "Regional catalogue" }),
    ).toBeNull(),
  );
  expect(api.lastCall(ROW, "DELETE")).toBeDefined();
});

it("keeps a catalogue when the removal is not confirmed", async () => {
  api.on(LIST, { body: [catalogue()] });
  vi.spyOn(window, "confirm").mockReturnValue(false);
  renderWithProviders(<AddedCataloguesSection />);

  const list = await screen.findByRole("list");
  await userEvent.click(
    within(list).getByRole("button", { name: "Remove Regional catalogue" }),
  );

  expect(api.lastCall(ROW, "DELETE")).toBeUndefined();
});
