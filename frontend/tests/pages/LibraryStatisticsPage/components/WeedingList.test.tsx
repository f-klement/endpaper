/** Tests for src/pages/LibraryStatisticsPage/components/WeedingList.tsx: the list, its horizon and its CSV. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  StatisticsIdleOut,
  StatisticsWeedingOut,
} from "../../../../src/api/generated/model";
import { BOM } from "../../../../src/lib/csv";
import WeedingList from "../../../../src/pages/LibraryStatisticsPage/components/WeedingList";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const WEEDING = "/api/statistics/weeding";

let api: MockApi;

function copy(rest: Partial<StatisticsIdleOut> = {}): StatisticsIdleOut {
  return {
    book_id: 1,
    title: "Dusty",
    accession: "2019-0001",
    location: "Shelf A",
    collection: "Fiction",
    added_at: "2019-03-04T10:00:00Z",
    last_lent: "2021-05-01",
    loans: 3,
    condition: "fair",
    ...rest,
  };
}

function list(
  copies: StatisticsIdleOut[],
  total = copies.length,
): StatisticsWeedingOut {
  return { months: 24, total, copies };
}

/** The text the download handed the browser, read from the Blob it was made from. */
async function downloaded(): Promise<{ text: string; name: string }> {
  const blobs: Blob[] = [];
  vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
    blobs.push(blob as Blob);
    return "blob:weeding";
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  const names: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    names.push(this.download);
  });
  await userEvent
    .setup()
    .click(await screen.findByRole("button", { name: /CSV/ }));
  return { text: await blobs[0]!.text(), name: names[0]! };
}

beforeEach(() => {
  api = mockApi();
  api.on(WEEDING, { body: list([copy()]) });
});

describe("WeedingList", () => {
  it("lists each idle copy with its accession number and title", async () => {
    renderWithProviders(<WeedingList />);
    expect(await screen.findByText("Dusty")).toBeInTheDocument();
    expect(screen.getByText("2019-0001")).toBeInTheDocument();
  });

  it("asks for two years when it opens", async () => {
    renderWithProviders(<WeedingList />);
    await screen.findByText("Dusty");
    expect(api.lastCall(WEEDING)?.url).toContain("months=24");
  });

  it("asks again for the horizon chosen", async () => {
    renderWithProviders(<WeedingList />);
    await screen.findByText("Dusty");
    await userEvent
      .setup()
      .selectOptions(screen.getByRole("combobox"), "60 months");
    expect(api.lastCall(WEEDING)?.url).toContain("months=60");
  });

  it("says how many of the idle copies it shows", async () => {
    api.on(WEEDING, { body: list([copy()], 7000) });
    renderWithProviders(<WeedingList />);
    expect(
      await screen.findByText("1 of 7,000 copies shown"),
    ).toBeInTheDocument();
  });

  it("says so when every copy was lent within the horizon", async () => {
    api.on(WEEDING, { body: list([]) });
    renderWithProviders(<WeedingList />);
    expect(
      await screen.findByText("Every copy was lent within that time."),
    ).toBeInTheDocument();
  });

  it("downloads the list as CSV with a header and one row per copy", async () => {
    renderWithProviders(<WeedingList />);
    const { text, name } = await downloaded();
    expect(name).toBe("weeding-list-24.csv");
    expect(text.split("\r\n").slice(0, 2)).toEqual([
      `${BOM}Accession number,Title,Location,Collection,Added,Last lent,Loans in all,Condition`,
      "2019-0001,Dusty,Shelf A,Fiction,2019-03-04,2021-05,3,Fair",
    ]);
  });

  it("ends the CSV saying how many copies it holds when the list was cut short", async () => {
    api.on(WEEDING, { body: list([copy()], 7000) });
    renderWithProviders(<WeedingList />);
    const { text } = await downloaded();
    expect(text.split("\r\n").at(-2)).toBe('"1 of 7,000 copies shown"');
  });

  it("downloads with semicolons in German", async () => {
    renderWithProviders(<WeedingList />, { locale: "de" });
    const { text } = await downloaded();
    expect(text.split("\r\n")[1]).toBe(
      "2019-0001;Dusty;Shelf A;Fiction;2019-03-04;2021-05;3;Gebraucht",
    );
  });

  it("makes a title that reads as a formula inert in the CSV", async () => {
    api.on(WEEDING, { body: list([copy({ title: "=HYPERLINK(1)" })]) });
    renderWithProviders(<WeedingList />);
    const { text } = await downloaded();
    expect(text).toContain(",'=HYPERLINK(1),");
  });

  it("leaves the last loan empty in the CSV for a copy never lent", async () => {
    api.on(WEEDING, { body: list([copy({ last_lent: null, loans: 0 })]) });
    renderWithProviders(<WeedingList />);
    const { text } = await downloaded();
    expect(text.split("\r\n")[1]).toContain(",2019-03-04,,0,");
  });
});
