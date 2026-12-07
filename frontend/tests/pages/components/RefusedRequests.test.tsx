/**
 * Tests for src/pages/components/RefusedRequests.tsx: a request typed at a
 * Lectern that filed nothing, by its title, its day and why (Q291).
 */

import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { RefusedRequests } from "../../../src/pages/components";
import { renderWithProviders } from "../../utils";

const REFUSED = {
  title: "Momo",
  refusal: "card_expired",
  refused_at: "2026-11-10T10:00:00Z",
} as const;

describe("RefusedRequests", () => {
  it("names the title, the day and why", () => {
    renderWithProviders(<RefusedRequests refused={[REFUSED]} />);

    expect(screen.getByText("Momo")).toBeInTheDocument();
    expect(screen.getByText(/: the card had expired$/)).toHaveTextContent(/10/);
  });

  it("stands in for a title the viewer cannot see", () => {
    renderWithProviders(
      <RefusedRequests refused={[{ ...REFUSED, title: null }]} />,
    );

    expect(screen.getByText("A title you cannot see")).toBeInTheDocument();
  });

  it("says why in German, addressing nobody", () => {
    renderWithProviders(<RefusedRequests refused={[REFUSED]} />, {
      locale: Locale.de,
    });

    expect(
      screen.getByText(/: der Ausweis war abgelaufen$/),
    ).toBeInTheDocument();
  });
});
