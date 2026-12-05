/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/LibraryCardSection.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
} from "../../../../../src/api/generated/model";
import LibraryCardSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LibraryCardSection";
import { renderLocalised } from "../../../../utils";

type SectionProps = React.ComponentProps<typeof LibraryCardSection>;

function renderSection(shows = false, locale: Locale = Locale.en) {
  const props: SectionProps = {
    settings: { card_shows_valid_until: shows } as SettingsOut,
    isSaving: false,
    saveError: null,
    onSave: vi.fn<SectionProps["onSave"]>(),
  };
  renderLocalised(<LibraryCardSection {...props} />, { locale });
  return props;
}

describe("LibraryCardSection", () => {
  it("saves the end date switch on its own key", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(
      screen.getByRole("checkbox", {
        name: /^Print the registration's end date/,
      }),
    );

    expect(props.onSave).toHaveBeenCalledWith({ card_shows_valid_until: true });
  });

  it("shows the stored switch", () => {
    renderSection(true);

    expect(
      screen.getByRole("checkbox", {
        name: /^Print the registration's end date/,
      }),
    ).toBeChecked();
  });

  it("speaks German", () => {
    renderSection(false, Locale.de);

    expect(
      screen.getByRole("checkbox", { name: /^Ende der Anmeldung drucken/ }),
    ).toBeInTheDocument();
  });
});
