/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/SourceFork.tsx.
 *
 * A library's own timeout on one seeded source: what is shown beside it, what
 * reaches the server, and the way back.
 */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import type { CatalogueSourceOut } from "../../../../../src/api/generated/model";
import SourceFork from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/SourceFork";
import { statedBound, propertiesOf } from "../../../../committedSchema";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

function dnb(over: Partial<CatalogueSourceOut> = {}): CatalogueSourceOut {
  return {
    source: "dnb",
    enabled: true,
    answers_lookup: true,
    answers_search: true,
    slow: false,
    asked_first: true,
    needs_a_key: false,
    has_key: true,
    ready: true,
    serves_groups: [],
    protocol: "sru",
    protocol_version: "1.1",
    record_schema: "MARC21-xml",
    encrypted: true,
    credential: "none",
    classification_schemes: [],
    forked: false,
    shipped_timeout: 3,
    timeout: 3,
    measured_p90: 1.25,
    ...over,
  };
}

const FIELD = "Timeout for DNB, in seconds, at most 10";

it("shows the bound in force beside the shipped bound and the measured time", () => {
  renderWithProviders(
    <SourceFork row={dnb({ forked: true, timeout: 6 })} name="DNB" />,
  );
  expect(
    screen.getByText(/Each request to it waits up to 6 seconds\./),
  ).toBeInTheDocument();
  expect(screen.getByText("Changed by this library.")).toBeInTheDocument();
  expect(
    screen.getByText(
      "As shipped: 3 seconds. Measured: nine lookups in ten answered within 1.25 seconds.",
    ),
  ).toBeInTheDocument();
});

it("says so when a source was never measured", () => {
  renderWithProviders(
    <SourceFork row={dnb({ measured_p90: null })} name="DNB" />,
  );
  expect(
    screen.getByText(/Its lookup time was not measured\./),
  ).toBeInTheDocument();
});

it("sends the typed timeout as this library's own bound", async () => {
  api.on(
    "/api/settings/catalogue-sources/dnb/fork",
    { body: { catalogue_sources: [] } },
    "PUT",
  );
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);

  // `fireEvent`: a number field typed key by key passes through "4.", which
  // the DOM may report as empty.
  fireEvent.change(screen.getByLabelText(FIELD), { target: { value: "4.5" } });
  await userEvent.click(
    screen.getByRole("button", { name: "Set the timeout for DNB" }),
  );

  const sent = api.calls.find((call) => call.method === "PUT");
  expect(sent?.body).toEqual({ timeout_seconds: 4.5 });
});

it("offers no way past the ceiling the server holds", () => {
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);
  fireEvent.change(screen.getByLabelText(FIELD), { target: { value: "11" } });
  expect(
    screen.getByRole("button", { name: "Set the timeout for DNB" }),
  ).toBeDisabled();
});

it("puts a forked source back on its shipped timeout", async () => {
  api.on(
    "/api/settings/catalogue-sources/dnb/fork",
    { body: { catalogue_sources: [] } },
    "DELETE",
  );
  renderWithProviders(
    <SourceFork row={dnb({ forked: true, timeout: 6 })} name="DNB" />,
  );

  await userEvent.click(
    screen.getByRole("button", {
      name: "Put DNB back on its shipped timeout",
    }),
  );

  expect(api.calls.some((call) => call.method === "DELETE")).toBe(true);
});

it("offers no way back for a source this library never changed", () => {
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);
  expect(
    screen.queryByRole("button", {
      name: "Put DNB back on its shipped timeout",
    }),
  ).not.toBeInTheDocument();
});

it("holds the field to the bounds the server states", () => {
  // The screen's copies of `SourceForkIn`'s bounds, read against the
  // committed schema: a bound moved on the server reds here rather than the
  // screen silently refusing what the server would take.
  const field = propertiesOf("SourceForkIn")["timeout_seconds"];
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);
  const input = screen.getByLabelText(FIELD);
  expect([
    Number(input.getAttribute("min")),
    Number(input.getAttribute("max")),
  ]).toEqual([
    statedBound(field, "minimum", "SourceForkIn/timeout_seconds"),
    statedBound(field, "maximum", "SourceForkIn/timeout_seconds"),
  ]);
});

it("offers no way under the floor the server holds", () => {
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);
  fireEvent.change(screen.getByLabelText(FIELD), { target: { value: "0.05" } });
  expect(
    screen.getByRole("button", { name: "Set the timeout for DNB" }),
  ).toBeDisabled();
});

it("offers nothing to send for the bound already in force", () => {
  renderWithProviders(<SourceFork row={dnb()} name="DNB" />);
  fireEvent.change(screen.getByLabelText(FIELD), { target: { value: "3" } });
  expect(
    screen.getByRole("button", { name: "Set the timeout for DNB" }),
  ).toBeDisabled();
});

it("draws nothing for a source with no timeout to show", () => {
  renderWithProviders(<SourceFork row={dnb({ timeout: null })} name="DNB" />);
  expect(screen.queryByLabelText(FIELD)).not.toBeInTheDocument();
  expect(screen.queryByText(/As shipped/)).not.toBeInTheDocument();
});

it("stops showing a refused bound once a revert has worked", async () => {
  api.on(
    "/api/settings/catalogue-sources/dnb/fork",
    { status: 400, body: { detail: "Refused." } },
    "PUT",
  );
  api.on(
    "/api/settings/catalogue-sources/dnb/fork",
    { body: { catalogue_sources: [] } },
    "DELETE",
  );
  renderWithProviders(
    <SourceFork row={dnb({ forked: true, timeout: 6 })} name="DNB" />,
  );

  fireEvent.change(screen.getByLabelText(FIELD), { target: { value: "5" } });
  await userEvent.click(
    screen.getByRole("button", { name: "Set the timeout for DNB" }),
  );
  expect(await screen.findByRole("alert")).toBeInTheDocument();

  await userEvent.click(
    screen.getByRole("button", { name: "Put DNB back on its shipped timeout" }),
  );
  await waitFor(() =>
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(true),
  );
  await waitFor(() =>
    expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
  );
});
