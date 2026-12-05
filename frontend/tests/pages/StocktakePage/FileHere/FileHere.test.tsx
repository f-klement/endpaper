/**
 * Filing a walk's unexpected copies on the checked shelf, as the member's
 * route draws the stocktake: on a location, and into a collection walked where
 * its mark lets the reader (owner, Q263 of ticket 824).
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  CollectionAccess,
  type StocktakeOut,
} from "../../../../src/api/generated/model";
import StocktakePage from "../../../../src/pages/StocktakePage";
import FileHere from "../../../../src/pages/StocktakePage/FileHere";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

function walk(unexpected: StocktakeOut["report"]["unexpected"]): StocktakeOut {
  return {
    id: 3,
    location: "Hall",
    started_at: "2026-11-27T10:00:00Z",
    closed_at: null,
    report: {
      sightings: unexpected.length,
      missing: [],
      on_loan: [],
      seen_while_out: [],
      unexpected,
      unknown: [],
    },
  };
}

beforeEach(() => {
  api = mockApi();
});

/** A walk on Hall that saw Piranesi by its label and Kindred by its ISBN. */
function seenTwoWays() {
  api.on(
    "/api/stocktakes/3",
    {
      body: walk([
        {
          book_id: 9,
          title: "Piranesi",
          location: "Attic",
          matched_by: "label",
        },
        { book_id: 12, title: "Kindred", location: null, matched_by: "isbn" },
      ]),
    },
    "GET",
  );
  api.on("/api/books/bulk", {
    body: { updated: 1, unchanged: 0, skipped: 0 },
  });
  renderWithProviders(<StocktakePage fileHere={FileHere} />, {
    route: "/stocktake?id=3",
  });
}

function bulkWrites() {
  return api.calls.filter((call) => call.url.endsWith("/api/books/bulk"));
}

describe("FileHere", () => {
  it("lists every copy that would move and moves nothing before it is confirmed", async () => {
    seenTwoWays();
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "File these here" }));

    expect(
      screen.getByRole("group", {
        name: "Tick the copies to file on Hall",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Piranesi/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Kindred/ })).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: /Kindred/ }),
    ).toHaveAccessibleName(/Matched by its ISBN alone/);
    expect(bulkWrites()).toEqual([]);
  });

  it("files the ticked copies on the checked shelf and reads the report again", async () => {
    seenTwoWays();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "File these here" }),
    );
    await user.click(
      screen.getByRole("button", { name: "File the ticked copies here (1)" }),
    );

    await waitFor(() =>
      expect(api.lastCall("/api/books/bulk", "POST")?.body).toEqual({
        action: "set_location",
        book_ids: [9],
        value: "Hall",
      }),
    );
    await waitFor(() =>
      expect(
        api.calls.filter(
          (call) =>
            call.method === "GET" && call.url.endsWith("/api/stocktakes/3"),
        ),
      ).toHaveLength(2),
    );
    expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
  });

  it("offers a copy the walker chose from a search ticked", async () => {
    api.on(
      "/api/stocktakes/3",
      {
        body: walk([{ book_id: 5, title: "Nachsommer", matched_by: "search" }]),
      },
      "GET",
    );
    renderWithProviders(<StocktakePage fileHere={FileHere} />, {
      route: "/stocktake?id=3",
    });
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "File these here" }));

    expect(screen.getByRole("checkbox", { name: /Nachsommer/ })).toBeChecked();
  });

  it("files a copy matched by its ISBN once the walker ticks it", async () => {
    seenTwoWays();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "File these here" }),
    );
    await user.click(screen.getByRole("checkbox", { name: /Kindred/ }));
    await user.click(
      screen.getByRole("button", { name: "File the ticked copies here (2)" }),
    );

    await waitFor(() =>
      expect(api.lastCall("/api/books/bulk", "POST")?.body).toMatchObject({
        book_ids: [9, 12],
      }),
    );
  });

  it("files the ticked copies into an open collection walked through the walk's own route", async () => {
    walkingACollection(CollectionAccess.open, false);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "File these here" }),
    );
    expect(
      screen.getByRole("group", {
        name: "Tick the copies to file in the collection Reserve",
      }),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "File the ticked copies here (1)" }),
    );

    await waitFor(() =>
      expect(api.lastCall("/api/stocktakes/3/file", "POST")?.body).toEqual({
        book_ids: [9],
      }),
    );
    expect(bulkWrites()).toEqual([]);
  });

  it.each([
    CollectionAccess.reserved,
    CollectionAccess.approval,
    CollectionAccess.reading_room,
  ])(
    "offers a member no filing into a %s collection walked",
    async (access) => {
      walkingACollection(access, false);
      expect(
        await screen.findByRole("region", {
          name: "Seen here, though shelved elsewhere",
        }),
      ).toHaveTextContent("Piranesi");
      expect(
        screen.queryByRole("button", { name: "File these here" }),
      ).not.toBeInTheDocument();
    },
  );

  it("offers an admin filing into a restricted collection walked", async () => {
    walkingACollection(CollectionAccess.restricted, true);
    expect(
      await screen.findByRole("button", { name: "File these here" }),
    ).toBeInTheDocument();
  });

  it("offers no filing on a walk of a collection no longer named", async () => {
    walkingACollection(null, true);
    expect(
      await screen.findByRole("region", {
        name: "Seen here, though shelved elsewhere",
      }),
    ).toHaveTextContent("Piranesi");
    expect(
      screen.queryByRole("button", { name: "File these here" }),
    ).not.toBeInTheDocument();
  });
});

/** A walk of the Reserve collection carrying `access`, or of one no longer named, that saw Piranesi by its label. */
function walkingACollection(access: CollectionAccess | null, isAdmin: boolean) {
  api.on(
    "/api/stocktakes/3",
    {
      body: {
        ...walk([
          {
            book_id: 9,
            title: "Piranesi",
            location: "Attic",
            matched_by: "label",
          },
        ]),
        location: null,
        collection: access == null ? null : { id: 4, name: "Reserve", access },
      },
    },
    "GET",
  );
  api.on("/api/stocktakes/3/file", {
    body: { updated: 1, unchanged: 0, skipped: 0 },
  });
  renderWithProviders(<StocktakePage fileHere={FileHere} isAdmin={isAdmin} />, {
    route: "/stocktake?id=3",
  });
}
