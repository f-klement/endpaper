/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/OpenAccessRunSection.tsx.
 *
 * The section against a stubbed API: what it says of a run, and what an accept
 * sends. What the server keeps is `backend/tests/routers/test_open_access.py`'s.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { getGetBookQueryKey } from "../../../../../src/api/generated/endpoints/books/books";
import type { OpenAccessRunOut } from "../../../../../src/api/generated/model";
import OpenAccessRunSection from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/OpenAccessRunSection";
import { ACCEPT_PER_REQUEST } from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/hooks";
import { boundOf, propertiesOf } from "../../../../committedSchema";
import {
  createTestQueryClient,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../../utils";

const RUN = "/api/open-access/run";

let api: MockApi;

const FINISHED: OpenAccessRunOut = {
  state: "finished",
  total: 3,
  done: 3,
  failed: 1,
  started_at: "2026-12-04T10:00:00",
  finished_at: "2026-12-04T10:00:03",
  offers: [
    {
      book_id: 7,
      title: "Sesame",
      author: null,
      isbn: "9781783742387",
      doi: "10.11647/obp.0095",
      open_copy: { url: "https://doi.org/10.11647/obp.0095" },
      copy_asked: true,
    },
    {
      book_id: 8,
      title: "Lilies",
      author: null,
      isbn: "9780140449136",
      doi: "10.1000/lilies",
      open_copy: null,
      copy_asked: true,
    },
  ],
};

beforeEach(() => {
  api = mockApi();
});

describe("before any run", () => {
  it("offers to start one and says a restart ends it", async () => {
    api.on(RUN, { body: null }, "GET");

    renderWithProviders(<OpenAccessRunSection />);

    expect(
      await screen.findByRole("button", { name: "Start a run" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/A server restart ends it/)).toBeInTheDocument();
  });
});

describe("a run going", () => {
  it("shows its progress and offers to stop it", async () => {
    api.on(
      RUN,
      { body: { ...FINISHED, state: "running", done: 1, offers: [] } },
      "GET",
    );

    renderWithProviders(<OpenAccessRunSection />);

    expect(
      await screen.findByText("1 of 3 books asked, 1 refused by a service."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Stop the run" }),
    ).toBeInTheDocument();
  });
});

describe("a finished run's offers", () => {
  beforeEach(() => {
    api.on(RUN, { body: FINISHED }, "GET");
    api.on(`${RUN}/accept`, { body: { kept: [7], not_kept: [] } }, "POST");
  });

  it("keeps one offer by its own button, with both halves", async () => {
    renderWithProviders(<OpenAccessRunSection />);
    const keeps = await screen.findAllByRole("button", { name: "Keep" });

    await userEvent.click(keeps[0]!);

    expect(api.lastCall(`${RUN}/accept`, "POST")?.body).toEqual({
      book_ids: [7],
      doi: true,
      link: true,
    });
  });

  it("keeps the selected offers together, with only the halves ticked", async () => {
    renderWithProviders(<OpenAccessRunSection />);
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Select every offer" }),
    );
    await userEvent.click(screen.getByRole("checkbox", { name: "Keep links" }));

    await userEvent.click(
      screen.getByRole("button", { name: "Keep the selected" }),
    );

    expect(api.lastCall(`${RUN}/accept`, "POST")?.body).toEqual({
      book_ids: [7, 8],
      doi: true,
      link: false,
    });
  });

  it("offers no keep of the selected while nothing is selected", async () => {
    renderWithProviders(<OpenAccessRunSection />);

    expect(
      await screen.findByRole("button", { name: "Keep the selected" }),
    ).toBeDisabled();
  });

  it("says what an accept kept", async () => {
    renderWithProviders(<OpenAccessRunSection />);
    const keeps = await screen.findAllByRole("button", { name: "Keep" });

    await userEvent.click(keeps[0]!);

    expect(await screen.findByText("1 kept, 0 not kept.")).toBeInTheDocument();
  });

  it("keeps every offer selected over the cap in requests within it", async () => {
    const many = Array.from({ length: ACCEPT_PER_REQUEST + 1 }, (_, at) => ({
      ...FINISHED.offers[1]!,
      book_id: at + 1,
    }));
    api.on(RUN, { body: { ...FINISHED, offers: many } }, "GET");
    api.on(
      `${RUN}/accept`,
      (_url, init) => ({
        body: {
          kept: (JSON.parse(String(init.body)) as { book_ids: number[] })
            .book_ids,
          not_kept: [],
        },
      }),
      "POST",
    );
    renderWithProviders(<OpenAccessRunSection />);
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Select every offer" }),
    );

    await userEvent.click(
      screen.getByRole("button", { name: "Keep the selected" }),
    );

    expect(
      await screen.findByText("501 kept, 0 not kept."),
    ).toBeInTheDocument();
    const sent = api.calls
      .filter((call) => call.url.includes(`${RUN}/accept`))
      .map((call) => (call.body as { book_ids: number[] }).book_ids.length);
    expect(sent).toEqual([ACCEPT_PER_REQUEST, 1]);
  });

  it("drops a kept book's cached record, which now carries a DOI", async () => {
    const queryClient = createTestQueryClient();
    // Kept past the test client's `gcTime` of 0, as an open page keeps it.
    queryClient.setQueryDefaults(getGetBookQueryKey(7), { gcTime: Infinity });
    queryClient.setQueryData(getGetBookQueryKey(7), { id: 7 });
    renderWithProviders(<OpenAccessRunSection />, { queryClient });
    const keeps = await screen.findAllByRole("button", { name: "Keep" });

    await userEvent.click(keeps[0]!);

    await screen.findByText("1 kept, 0 not kept.");
    expect(
      queryClient.getQueryState(getGetBookQueryKey(7))?.isInvalidated,
    ).toBe(true);
  });

  it("keeps the requests of an accept at the schema's bound", () => {
    const bookIds = propertiesOf("OpenAccessRunAcceptIn")["book_ids"]!;

    expect(ACCEPT_PER_REQUEST).toBe(boundOf(bookIds, "maxItems"));
  });

  it("names a book with no free copy known", async () => {
    renderWithProviders(<OpenAccessRunSection />);

    expect(await screen.findByText(/No free copy known/)).toBeInTheDocument();
  });
});
