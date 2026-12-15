/**
 * Tests for src/pages/components/CatalogueFilters.tsx: the filters the
 * published catalogue and a station's Catalogue mode share.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  BookFormat,
  Locale,
  PublicBookSort,
  TagCategory,
} from "../../../src/api/generated/model";
import CatalogueFilters, {
  NO_CATALOGUE_FILTERS,
  catalogueParams,
  type CatalogueFilterValues,
} from "../../../src/pages/components/CatalogueFilters";
import { renderLocalised } from "../../utils";

const POETRY = { id: 4, name: "Poetry", category: TagCategory.custom };
const ESSAYS = { id: 9, name: "Essays", category: TagCategory.custom };

function draw(
  books: Parameters<typeof CatalogueFilters>[0]["books"],
  value: CatalogueFilterValues = NO_CATALOGUE_FILTERS,
  locale: Locale = Locale.en,
) {
  const onChange = vi.fn<(next: CatalogueFilterValues) => void>();
  renderLocalised(
    <CatalogueFilters value={value} onChange={onChange} books={books} />,
    { locale },
  );
  return onChange;
}

function options(label: string): string[] {
  return within(screen.getByLabelText(label))
    .getAllByRole("option")
    .map((option) => option.textContent ?? "");
}

describe("CatalogueFilters", () => {
  it("offers the tags of the loaded records once each, by name", () => {
    draw([{ tags: [POETRY, ESSAYS] }, { tags: [POETRY] }]);

    expect(options("Tags")).toEqual(["Any tag", "Essays", "Poetry"]);
  });

  it("offers the series of the loaded records once each, by name", () => {
    draw([
      { series_name: "Earthsea" },
      { series_name: "Dune" },
      { series_name: "Earthsea" },
      { series_name: null },
    ]);

    expect(options("Series")).toEqual(["Any series", "Dune", "Earthsea"]);
  });

  it("offers a language stored under two codes once, by name, narrowing to both", async () => {
    const onChange = draw([
      { language: "fr" },
      { language: "eng" },
      { language: "de" },
      { language: "en" },
    ]);

    await userEvent.selectOptions(screen.getByLabelText("Language"), "English");

    expect([options("Language"), onChange.mock.lastCall?.[0]]).toEqual([
      ["Any language", "English", "French", "German"],
      { ...NO_CATALOGUE_FILTERS, language: ["en", "eng"] },
    ]);
  });

  it("keeps the chosen tag and series offered when the list is empty", () => {
    draw([], { ...NO_CATALOGUE_FILTERS, tag: POETRY, series: "Dune" });

    expect(screen.getByLabelText<HTMLSelectElement>("Tags").value).toBe("4");
    expect(screen.getByLabelText<HTMLSelectElement>("Series").value).toBe(
      "Dune",
    );
  });

  it("offers only the sorts the public listing accepts", () => {
    draw([]);

    expect(
      within(screen.getByLabelText("Sort books"))
        .getAllByRole<HTMLOptionElement>("option")
        .map((option) => option.value),
    ).toEqual(Object.values(PublicBookSort));
  });

  it("hands back the whole tag chosen", async () => {
    const onChange = draw([{ tags: [POETRY] }]);

    await userEvent.selectOptions(screen.getByLabelText("Tags"), "Poetry");

    expect(onChange).toHaveBeenCalledWith({
      ...NO_CATALOGUE_FILTERS,
      tag: POETRY,
    });
  });

  it("clears a format back to none", async () => {
    const onChange = draw([], {
      ...NO_CATALOGUE_FILTERS,
      format: BookFormat.comic,
    });

    await userEvent.selectOptions(screen.getByLabelText("Format"), "");

    expect(onChange).toHaveBeenCalledWith(NO_CATALOGUE_FILTERS);
  });

  it("labels the group in German", () => {
    draw([], NO_CATALOGUE_FILTERS, Locale.de);

    expect(
      screen.getByRole("group", { name: "Katalog eingrenzen" }),
    ).toBeInTheDocument();
  });
});

describe("catalogueParams", () => {
  it("leaves every unset filter out", () => {
    expect(catalogueParams(NO_CATALOGUE_FILTERS)).toEqual({
      sort: PublicBookSort.title_asc,
    });
  });

  it("sends a tag as its id and the rest as chosen", () => {
    expect(
      catalogueParams({
        tag: POETRY,
        format: BookFormat.paperback,
        series: "Dune",
        language: ["de"],
        sort: PublicBookSort.year_desc,
      }),
    ).toEqual({
      tags: "4",
      format: BookFormat.paperback,
      series: "Dune",
      language: ["de"],
      sort: PublicBookSort.year_desc,
    });
  });
});
