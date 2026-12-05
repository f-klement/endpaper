/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/LinkResolverSection.tsx.
 *
 * The section alone, with `onSave` as a spy, so what reaches the server is
 * read off the patch. The server refuses a scheme other than http or https,
 * which `backend/tests/routers/test_settings.py` holds.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
  type SettingsUpdate,
} from "../../../../../src/api/generated/model";
import LinkResolverSection from "../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/LinkResolverSection";
import { renderLocalised } from "../../../../utils";

const RESOLVER = "https://resolver.library.invalid/openurl";

function renderSection(stored = "") {
  const onSave = vi.fn<(patch: SettingsUpdate) => void>();
  const settings: SettingsOut = {
    google_books_enabled: false,
    google_books_api_key_preview: "",
    has_google_books_api_key: false,
    goodreads_lookup_enabled: true,
    default_locale: Locale.en,
    link_resolver_url: stored,
  };
  renderLocalised(
    <LinkResolverSection
      settings={settings}
      isSaving={false}
      onSave={onSave}
    />,
  );
  return onSave;
}

describe("the link resolver address", () => {
  it("saves the address trimmed by its own button", async () => {
    const onSave = renderSection();

    fireEvent.change(screen.getByLabelText("Link resolver address (OpenURL)"), {
      target: { value: ` ${RESOLVER} ` },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));

    expect(onSave).toHaveBeenCalledWith({ link_resolver_url: RESOLVER });
  });

  it("clears the address when the box is emptied", async () => {
    const onSave = renderSection(RESOLVER);

    fireEvent.change(screen.getByLabelText("Link resolver address (OpenURL)"), {
      target: { value: "" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));

    expect(onSave).toHaveBeenCalledWith({ link_resolver_url: "" });
  });

  it("offers no save while the box holds the stored address", () => {
    renderSection(RESOLVER);

    expect(screen.queryByRole("button", { name: "Save address" })).toBeNull();
  });
});
