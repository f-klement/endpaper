/**
 * Tests for src/pages/StationPage/components/Catalogue.tsx: the catalogue in
 * the building, as a station's Catalogue mode draws it.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../../src/api/generated/model";
import Catalogue from "../../../../src/pages/StationPage/components/Catalogue";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

function record(overrides: Record<string, unknown> = {}) {
  return {
    id: 1,
    title: "Piranesi",
    authors: ["Susanna Clarke"],
    year: 2020,
    tags: [],
    classifications: [{ scheme: "ddc", number: "823.92" }],
    categories: [],
    copies: 3,
    copies_in: 2,
    locations: ["A1", "B2"],
    ...overrides,
  };
}

function page(items: unknown[], total = items.length) {
  return { items, total, page: 1, page_size: 24 };
}

beforeEach(() => {
  api = mockApi();
  api.on(/\/api\/visit\/books/, { body: page([record()]) });
});

describe("the station's Catalogue mode", () => {
  it("draws the screen's action under each title, for that title", async () => {
    renderWithProviders(
      <Catalogue
        rowAction={(book) => <button>{`Ask for ${book.id}`}</button>}
      />,
    );

    expect(
      await screen.findByRole("button", { name: "Ask for 1" }),
    ).toBeInTheDocument();
  });

  it("draws each title with its copies in and where they stand", async () => {
    renderWithProviders(<Catalogue />);

    expect(await screen.findByText("Piranesi")).toBeInTheDocument();
    expect(screen.getByText("2 of 3 in · Shelf: A1, B2")).toBeInTheDocument();
  });

  it("draws a held copy's call number beside where it stands", async () => {
    api.on(/\/api\/visit\/books/, {
      body: page([
        record({ call_numbers: [{ prefix: "REF", number: "920 SMI" }] }),
      ]),
    });
    renderWithProviders(<Catalogue />);

    expect(
      await screen.findByText(
        "2 of 3 in · Shelf: A1, B2 · Call number: REF 920 SMI",
      ),
    ).toBeInTheDocument();
  });

  it("draws the call number beside the author and the year", async () => {
    renderWithProviders(<Catalogue />);

    expect(
      await screen.findByText(/by Susanna Clarke · 2020 · .* 823\.92/),
    ).toBeInTheDocument();
  });

  it("says when the library holds no copy on its shelves", async () => {
    api.on(/\/api\/visit\/books/, {
      body: page([record({ copies: 0, copies_in: 0, locations: [] })]),
    });
    renderWithProviders(<Catalogue />);

    expect(
      await screen.findByText("No copy on the shelves"),
    ).toBeInTheDocument();
  });

  it("asks only for titles with a copy in once that is ticked", async () => {
    renderWithProviders(<Catalogue />);
    await screen.findByText("Piranesi");

    await userEvent.click(
      screen.getByRole("checkbox", { name: "Only titles on the shelf now" }),
    );

    await screen.findByText("Piranesi");
    expect(api.lastCall(/\/api\/visit\/books/)?.url).toContain("copy_in=true");
  });

  it("sends no copy_in while it is unticked", async () => {
    renderWithProviders(<Catalogue />);
    await screen.findByText("Piranesi");

    expect(api.lastCall(/\/api\/visit\/books/)?.url).not.toContain("copy_in");
  });

  it("says the catalogue answers only in library mode on a 404", async () => {
    api.on(/\/api\/visit\/books/, {
      status: 404,
      body: { detail: "Not found" },
    });
    renderWithProviders(<Catalogue />);

    expect(
      await screen.findByText(
        "The catalogue in the building answers only while library mode is on.",
      ),
    ).toBeInTheDocument();
  });

  it("counts copies in German", async () => {
    renderWithProviders(<Catalogue />, { locale: Locale.de });

    expect(
      await screen.findByText("2 von 3 da · Standort: A1, B2"),
    ).toBeInTheDocument();
  });

  it("shows the server's words when the catalogue fails for another reason", async () => {
    api.on(/\/api\/visit\/books/, {
      status: 500,
      body: { detail: "The catalogue broke" },
    });
    renderWithProviders(<Catalogue />);

    expect(await screen.findByText("The catalogue broke")).toBeInTheDocument();
  });

  it("says the catalogue is empty when nothing narrows it", async () => {
    api.on(/\/api\/visit\/books/, { body: page([]) });
    renderWithProviders(<Catalogue />);

    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
  });

  it("says the copy in filter found nothing rather than that the catalogue is empty", async () => {
    renderWithProviders(<Catalogue />);
    await screen.findByText("Piranesi");
    api.on(/\/api\/visit\/books/, { body: page([]) });

    await userEvent.click(
      screen.getByRole("checkbox", { name: "Only titles on the shelf now" }),
    );

    expect(
      await screen.findByText(
        "Try fewer words, a different spelling, or fewer filters.",
      ),
    ).toBeInTheDocument();
  });

  it("offers no way to load more once every title is shown", async () => {
    renderWithProviders(<Catalogue />);
    await screen.findByText("Piranesi");

    expect(
      screen.queryByRole("button", { name: "Show more" }),
    ).not.toBeInTheDocument();
  });

  it("adds the next page under the first when the button is pressed", async () => {
    api.on(/\/api\/visit\/books/, (url: string) => ({
      body: url.includes("page=2")
        ? page([record({ id: 2, title: "Jonathan Strange" })], 2)
        : page([record()], 2),
    }));
    renderWithProviders(<Catalogue />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Show more" }),
    );

    expect(await screen.findByText("Jonathan Strange")).toBeInTheDocument();
    expect(screen.getByText("Piranesi")).toBeInTheDocument();
  });

  it("reads loading and asks once while the next page is on its way", async () => {
    let release: (() => void) | undefined;
    api.on(/\/api\/visit\/books/, (url: string) => {
      if (!url.includes("page=2")) return { body: page([record()], 2) };
      return new Promise<{ body: unknown }>((resolve) => {
        release = () =>
          resolve({ body: page([record({ id: 2, title: "Ladies" })], 2) });
      });
    });
    renderWithProviders(<Catalogue />);
    const button = await screen.findByRole("button", { name: "Show more" });

    await userEvent.click(button);
    await waitFor(() => expect(button).toHaveTextContent("Loading..."));
    await userEvent.click(button);

    expect(button).toHaveAttribute("aria-busy", "true");
    expect(
      api.calls.filter((call) => call.url.includes("page=2")),
    ).toHaveLength(1);
    release?.();
    expect(await screen.findByText("Ladies")).toBeInTheDocument();
  });
});
