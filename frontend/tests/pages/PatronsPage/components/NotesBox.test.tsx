/** Tests for src/pages/PatronsPage/components/NotesBox.tsx: the staff notes on a patron's record. */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  Locale,
  type PatronNoteOut,
} from "../../../../src/api/generated/model";
import NotesBox from "../../../../src/pages/PatronsPage/components/NotesBox";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const NOTES = "/api/patron-records/7/notes";

let api: MockApi;

/** Who reads, and in which language. */
interface Shown {
  isAdmin?: boolean;
  locale?: Locale;
}

beforeEach(() => {
  api = mockApi();
});

function note(overrides: Partial<PatronNoteOut> = {}): PatronNoteOut {
  return {
    id: 3,
    body: "Prefers large print.",
    written_by: "desk",
    written_at: "2026-11-20T10:00:00Z",
    edited_at: null,
    ...overrides,
  };
}

function renderNotes(
  notes: PatronNoteOut[],
  { isAdmin = false, locale = Locale.en }: Shown = {},
) {
  return renderWithProviders(
    <NotesBox patronId={7} notes={notes} isAdmin={isAdmin} />,
    { locale },
  );
}

describe("NotesBox", () => {
  it("shows each note with who wrote it", () => {
    renderNotes([note()]);

    expect(screen.getByText("Prefers large print.")).toBeInTheDocument();
    expect(screen.getByText(/^desk, /)).toBeInTheDocument();
  });

  it("says on the field that the patron may ask to read the note", () => {
    renderNotes([]);

    expect(
      screen.getByRole("textbox", { name: "Add a note" }),
    ).toHaveAccessibleDescription("The patron may ask to read this.");
  });

  it("sends a new note trimmed, from a member", async () => {
    api.on(NOTES, { body: note({ id: 4, body: "Moved." }) }, "POST");
    renderNotes([]);

    fireEvent.change(screen.getByRole("textbox", { name: "Add a note" }), {
      target: { value: "  Moved.  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.lastCall(NOTES, "POST")?.body).toEqual({ body: "Moved." }),
    );
  });

  it("sends no blank note", () => {
    renderNotes([]);

    fireEvent.change(screen.getByRole("textbox", { name: "Add a note" }), {
      target: { value: "   " },
    });

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("offers a member neither edit nor delete", () => {
    renderNotes([note()]);

    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("lets an admin correct a note, the field still saying the patron may read it", async () => {
    api.on(`${NOTES}/3`, { body: note({ body: "Large print." }) }, "PATCH");
    renderNotes([note()], { isAdmin: true });

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const field = screen.getByRole("textbox", { name: "Edit the note" });
    expect(field).toHaveAccessibleDescription(
      "The patron may ask to read this.",
    );
    fireEvent.change(field, { target: { value: "Large print." } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    await waitFor(() =>
      expect(api.lastCall(`${NOTES}/3`, "PATCH")?.body).toEqual({
        body: "Large print.",
      }),
    );
  });

  it("deletes a note for an admin only once confirmed", async () => {
    api.on(`${NOTES}/3`, { status: 204 }, "DELETE");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderNotes([note()], { isAdmin: true });

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(api.lastCall(`${NOTES}/3`, "DELETE")).toBeUndefined();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(api.lastCall(`${NOTES}/3`, "DELETE")).toBeDefined(),
    );
  });

  it("shows the refusal when a note is not saved", async () => {
    api.on(NOTES, { status: 500, body: { detail: "Broken" } }, "POST");
    renderNotes([]);

    fireEvent.change(screen.getByRole("textbox", { name: "Add a note" }), {
      target: { value: "Moved." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("says in German that the patron may ask to read the note", () => {
    renderNotes([], { locale: Locale.de });

    expect(
      screen.getByText("Die Person kann verlangen, dies zu lesen."),
    ).toBeInTheDocument();
  });
});
