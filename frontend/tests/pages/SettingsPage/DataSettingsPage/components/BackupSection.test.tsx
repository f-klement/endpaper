/**
 * Tests for src/pages/SettingsPage/components/BackupSection.tsx.
 *
 * Restoring is the one action in the app that destroys data it was not given
 * the id of, so what is pinned here is the friction in front of it.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import BackupSection from "../../../../../src/pages/SettingsPage/DataSettingsPage/components/BackupSection";
import { renderLocalised } from "../../../../utils";

type SectionProps = React.ComponentProps<typeof BackupSection>;

function renderSection(overrides: Partial<SectionProps> = {}) {
  const props = {
    // The page owns the fold; these tests are about what is inside it.
    isDownloading: false,
    downloadError: null,
    onDownload: vi.fn<SectionProps["onDownload"]>(),
    isRestoring: false,
    restoreError: null,
    restored: null,
    onRestore: vi.fn<SectionProps["onRestore"]>(),
    scheduled: null,
    ...overrides,
  };
  renderLocalised(<BackupSection {...props} />);
  return props;
}

const ARCHIVE = new File([new Uint8Array([80, 75, 3, 4])], "backup.zip", {
  type: "application/zip",
});

describe("BackupSection", () => {
  it("downloads when asked", async () => {
    const props = renderSection();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Download a backup" }));

    expect(props.onDownload).toHaveBeenCalledOnce();
  });

  it("says the CSV export is not a backup", () => {
    // Somebody who believes it is has no copy of their notes, loans or covers.
    renderSection();
    expect(screen.getByText(/The CSV export is not this/)).toBeInTheDocument();
  });

  it("warns that restoring replaces everything", () => {
    renderSection();
    expect(
      screen.getByText(/Restoring replaces everything/),
    ).toBeInTheDocument();
  });

  it("offers no restore button until a file is chosen", () => {
    renderSection();
    expect(
      screen.queryByRole("button", { name: /Restore from/ }),
    ).not.toBeInTheDocument();
  });

  it("asks before restoring", async () => {
    const props = renderSection();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();

    await user.upload(screen.getByLabelText("Backup file"), ARCHIVE);
    await user.click(screen.getByRole("button", { name: /Restore from/ }));

    expect(confirmSpy).toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
  });

  it("restores once confirmed", async () => {
    const props = renderSection();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();

    await user.upload(screen.getByLabelText("Backup file"), ARCHIVE);
    await user.click(screen.getByRole("button", { name: /Restore from/ }));

    expect(props.onRestore).toHaveBeenCalledWith(ARCHIVE);
  });

  it("empties the picker once a restore is sent", async () => {
    // Otherwise choosing the same archive again fires no change, and the
    // button that restores it never comes back.
    renderSection();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    const picker = screen.getByLabelText<HTMLInputElement>("Backup file");

    await user.upload(picker, ARCHIVE);
    expect(picker.value).not.toBe("");
    await user.click(screen.getByRole("button", { name: /Restore from/ }));

    expect(picker.value).toBe("");
  });

  it("names the file on the button, so the wrong one is visible first", async () => {
    renderSection();
    await userEvent
      .setup()
      .upload(screen.getByLabelText("Backup file"), ARCHIVE);

    expect(
      screen.getByRole("button", { name: "Restore from backup.zip" }),
    ).toBeInTheDocument();
  });

  it("reports what a restore put back", () => {
    renderSection({ restored: { books: 42, covers: 7 } });
    expect(
      screen.getByText("Restored 42 books and 7 covers."),
    ).toBeInTheDocument();
  });

  it("surfaces a refused archive", () => {
    renderSection({ restoreError: new Error("That file is not a backup.") });
    expect(screen.getByRole("alert")).toHaveTextContent("not a backup");
  });

  it("warns where the server calls its own backup stale", () => {
    renderSection({ scheduled: { at: null, stale: true } });
    expect(screen.getByRole("alert")).toHaveTextContent("over two days old");
    expect(
      screen.getByText("The server has not taken its own daily backup yet."),
    ).toBeInTheDocument();
  });

  it("names the day of a fresh server backup without a warning", () => {
    renderSection({ scheduled: { at: "2026-11-20T02:00:00Z", stale: false } });
    expect(
      screen.getByText(/last took its own daily backup on .*2026/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
