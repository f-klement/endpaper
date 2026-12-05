/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/OpenAccessSection.tsx.
 *
 * The section alone, with `onSave` as a spy, so what reaches the server is
 * read off the patch.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
  type SettingsUpdate,
} from "../../../../../src/api/generated/model";
import OpenAccessSection from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/OpenAccessSection";
import { renderLocalised } from "../../../../utils";

function renderSection(stored = "") {
  const onSave = vi.fn<(patch: SettingsUpdate) => void>();
  const settings: SettingsOut = {
    google_books_enabled: false,
    google_books_api_key_preview: "",
    has_google_books_api_key: false,
    goodreads_lookup_enabled: true,
    default_locale: Locale.en,
    open_access_email: stored,
  };
  renderLocalised(
    <OpenAccessSection settings={settings} isSaving={false} onSave={onSave} />,
  );
  return onSave;
}

describe("the open access contact address", () => {
  it("saves the address trimmed by its own button", async () => {
    const onSave = renderSection();

    fireEvent.change(screen.getByLabelText("Contact address for Unpaywall"), {
      target: { value: " desk@library.example " },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));

    expect(onSave).toHaveBeenCalledWith({
      open_access_email: "desk@library.example",
    });
  });

  it("offers no save while the box holds the stored address", () => {
    renderSection("desk@library.example");

    expect(screen.queryByRole("button", { name: "Save address" })).toBeNull();
  });
});
