/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/LegalPagesSection.tsx. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type LegalPages,
} from "../../../../../src/api/generated/model";
import LegalPagesSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LegalPagesSection";
import type { UseLegalPagesResult } from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/hooks";
import { renderLocalised } from "../../../../utils";

const EMPTY: LegalPages = {
  address: "",
  imprint: { text: "", link: "" },
  privacy: { text: "", link: "" },
  accessibility: { text: "", link: "", conformance: null },
};

function setup(
  overrides: Partial<UseLegalPagesResult> = {},
): UseLegalPagesResult {
  return {
    pages: undefined,
    save: vi.fn<UseLegalPagesResult["save"]>(),
    isSaving: false,
    error: null,
    refused: false,
    ...overrides,
  };
}

function render(value = setup(), locale: Locale = Locale.en) {
  renderLocalised(<LegalPagesSection pages={EMPTY} setup={value} />, {
    locale,
  });
  return value;
}

describe("LegalPagesSection", () => {
  it("saves the address, an imprint's text, a privacy link and a conformance status", async () => {
    const user = userEvent.setup();
    const value = render();

    await user.type(screen.getByLabelText("Postal address"), "Town Library");
    const imprint = screen.getByRole("group", { name: "Imprint" });
    await user.type(within(imprint).getByLabelText("Text"), "The town");
    const privacy = screen.getByRole("group", { name: "Privacy notice" });
    await user.type(
      within(privacy).getByLabelText("Or the address where it is published"),
      "https://town.example/privacy",
    );
    const statement = screen.getByRole("group", {
      name: "Accessibility statement",
    });
    await user.selectOptions(
      within(statement).getByLabelText("Conformance status"),
      "Partially compliant",
    );
    await user.click(screen.getByRole("button", { name: "Save legal pages" }));

    expect(value.save).toHaveBeenCalledWith({
      address: "Town Library",
      imprint: { text: "The town", link: "" },
      privacy: { text: "", link: "https://town.example/privacy" },
      accessibility: { text: "", link: "", conformance: "partial" },
    });
  });

  it("offers a conformance status for the statement alone", () => {
    render();
    expect(screen.getAllByLabelText("Conformance status")).toHaveLength(1);
  });

  it("asks for the statement's conformance status until one is chosen", async () => {
    const user = userEvent.setup();
    render();
    const missing = /must state its conformance status/;
    expect(screen.getByText(missing)).toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText("Conformance status"),
      "Not compliant",
    );
    expect(screen.queryByText(missing)).toBeNull();
  });

  it("hints at every scheme the server takes for a link", () => {
    render();
    const imprint = screen.getByRole("group", { name: "Imprint" });
    expect(
      within(imprint).getByText(/Starts with http:\/\/ or https:\/\//),
    ).toBeInTheDocument();
  });

  it("says in its own words why the server refused a save", () => {
    render(setup({ error: new Error("422"), refused: true }));
    expect(
      screen.getByText(/A link must start with http:\/\/ or https:\/\//),
    ).toBeInTheDocument();
  });

  it("is labelled in German", () => {
    render(setup(), Locale.de);
    expect(screen.getByLabelText("Postanschrift")).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Erklärung zur Barrierefreiheit" }),
    ).toBeInTheDocument();
  });
});
