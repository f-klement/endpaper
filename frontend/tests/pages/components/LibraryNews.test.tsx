/** Tests for src/pages/components/LibraryNews.tsx: the library's news as a reader sees it. */

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { LibraryNews } from "../../../src/pages/components";
import { renderLocalised } from "../../utils";

const ITEM = {
  id: 1,
  title: "Summer hours",
  body: "Closed Mondays.",
  published_at: "2026-08-19T20:00:00Z",
};

describe("LibraryNews", () => {
  it("shows each item's headline, text and the day it was published", () => {
    renderLocalised(<LibraryNews items={[ITEM]} />);
    const news = screen.getByRole("region", { name: "News from the library" });

    expect(
      within(news).getByRole("heading", { name: "Summer hours" }),
    ).toBeInTheDocument();
    expect(news).toHaveTextContent("Closed Mondays.");
    expect(news).toHaveTextContent("August 19, 2026");
  });

  it("names the heading and the day in German", () => {
    renderLocalised(<LibraryNews items={[ITEM]} />, { locale: Locale.de });
    const news = screen.getByRole("region", {
      name: "Neues aus der Bibliothek",
    });

    expect(news).toHaveTextContent("19. August 2026");
  });

  it("draws nothing at all while there is no news", () => {
    renderLocalised(<LibraryNews items={[]} />);

    expect(screen.queryByText("News from the library")).toBeNull();
  });
});
