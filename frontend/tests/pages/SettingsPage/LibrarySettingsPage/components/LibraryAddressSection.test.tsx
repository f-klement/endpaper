/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/LibraryAddressSection.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
} from "../../../../../src/api/generated/model";
import LibraryAddressSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LibraryAddressSection";
import { renderLocalised } from "../../../../utils";

type SectionProps = React.ComponentProps<typeof LibraryAddressSection>;

function renderSection(stored = "", locale: Locale = Locale.en) {
  const props: SectionProps = {
    settings: { library_web_address: stored } as SettingsOut,
    isSaving: false,
    saveError: null,
    onSave: vi.fn<SectionProps["onSave"]>(),
  };
  renderLocalised(<LibraryAddressSection {...props} />, { locale });
  return props;
}

describe("LibraryAddressSection", () => {
  it("shows the stored address and offers no save until it changes", () => {
    renderSection("https://library.example.org");

    expect(screen.getByLabelText("Web address")).toHaveValue(
      "https://library.example.org",
    );
    expect(
      screen.queryByRole("button", { name: "Save address" }),
    ).not.toBeInTheDocument();
  });

  it("saves the typed address, trimmed", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.type(
      screen.getByLabelText("Web address"),
      " https://library.example.org ",
    );
    await user.click(screen.getByRole("button", { name: "Save address" }));

    expect(props.onSave).toHaveBeenCalledWith({
      library_web_address: "https://library.example.org",
    });
  });

  it("saves an emptied field as a clear", async () => {
    const user = userEvent.setup();
    const props = renderSection("https://library.example.org");

    await user.clear(screen.getByLabelText("Web address"));
    await user.click(screen.getByRole("button", { name: "Save address" }));

    expect(props.onSave).toHaveBeenCalledWith({ library_web_address: "" });
  });

  it("speaks German to a German reader", () => {
    renderSection("", Locale.de);

    expect(screen.getByLabelText("Webadresse")).toBeInTheDocument();
  });
});
