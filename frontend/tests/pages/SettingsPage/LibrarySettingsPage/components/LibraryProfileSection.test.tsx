/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/LibraryProfileSection.tsx. */

import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type LibraryEditorOut,
} from "../../../../../src/api/generated/model";
import LibraryProfileSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LibraryProfileSection";
import type { UseLibraryProfileResult } from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/hooks";
import { renderLocalised } from "../../../../utils";

const TWO_SPANS = [
  { opens: "09:00", closes: "13:00" },
  { opens: "14:00", closes: "18:00" },
];

function setup(): UseLibraryProfileResult {
  return {
    profile: undefined,
    save: vi.fn<UseLibraryProfileResult["save"]>((_profile, onDone) =>
      onDone?.(),
    ),
    isSaving: false,
    error: null,
    refused: false,
    moveLoans: vi.fn<UseLibraryProfileResult["moveLoans"]>((_days, onDone) =>
      onDone(2),
    ),
    isMoving: false,
  };
}

/** The last row of the page: with no span on any weekday, the last exception or closure. */
function lastRow(): HTMLElement {
  const last = screen.getAllByRole("listitem").at(-1);
  if (!last) throw new Error("no row");
  return last;
}

/** The section on `profile`, whose zone is Vienna's unless it names one. */
function render(
  profile: Omit<LibraryEditorOut, "time_zone"> & { time_zone?: string },
  value = setup(),
  locale: Locale = Locale.en,
) {
  const stored = { time_zone: "Europe/Vienna", ...profile };
  renderLocalised(<LibraryProfileSection profile={stored} setup={value} />, {
    locale,
  });
  return value;
}

describe("LibraryProfileSection", () => {
  it("saves the name and two spans added to Monday, the second after the first", async () => {
    const user = userEvent.setup();
    const value = render({ name: "", opening_hours: null });

    await user.type(screen.getByLabelText("Library name"), "Stadtbibliothek");
    await user.click(screen.getByLabelText("Publish opening hours"));
    const monday = screen.getByRole("group", { name: "Monday" });
    await user.click(
      within(monday).getByRole("button", { name: "Add a span" }),
    );
    await user.click(
      within(monday).getByRole("button", { name: "Add a span" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Save name and hours" }),
    );

    expect(value.save).toHaveBeenCalledWith(
      {
        name: "Stadtbibliothek",
        time_zone: "Europe/Vienna",
        opening_hours: {
          week: {
            mon: [
              { opens: "09:00", closes: "13:00" },
              { opens: "13:00", closes: "18:00" },
            ],
          },
          exceptions: [],
        },
      },
      expect.any(Function),
    );
  });

  it.each([
    {
      fault: "a span closing before it opens",
      hours: { week: { mon: [{ opens: "13:00", closes: "09:00" }] } },
      row: () => screen.getByRole("group", { name: "Monday" }),
      text: "A span here closes before it opens.",
    },
    {
      fault: "two spans overlapping",
      hours: {
        week: {
          mon: [
            { opens: "09:00", closes: "13:00" },
            { opens: "12:00", closes: "14:00" },
          ],
        },
      },
      row: () => screen.getByRole("group", { name: "Monday" }),
      text: "Two spans here overlap.",
    },
    {
      fault: "a date listed twice",
      hours: {
        week: {},
        exceptions: [
          { on: "2030-12-24", spans: [] },
          { on: "2030-12-24", spans: [] },
        ],
      },
      row: lastRow,
      text: "This date is listed twice.",
    },
    {
      fault: "a closure ending before it starts",
      hours: {
        week: {},
        closures: [{ first: "2030-08-10", last: "2030-08-01" }],
      },
      row: lastRow,
      text: "This closure ends before it starts.",
    },
  ])(
    "marks $fault in its row and does not save",
    async ({ hours, row, text }) => {
      const user = userEvent.setup();
      const value = render({ name: "", opening_hours: hours });

      expect(within(row()).getByRole("alert")).toHaveTextContent(text);
      await user.click(
        screen.getByRole("button", { name: "Save name and hours" }),
      );

      expect(value.save).not.toHaveBeenCalled();
    },
  );

  it("saves a closure added over New Year to repeat every year", async () => {
    const user = userEvent.setup();
    const value = render({ name: "", opening_hours: { week: {} } });

    await user.click(screen.getByRole("button", { name: "Add a closure" }));
    fireEvent.change(screen.getByLabelText("From"), {
      target: { value: "2026-12-24" },
    });
    fireEvent.change(screen.getByLabelText("To"), {
      target: { value: "2027-01-06" },
    });
    await user.click(screen.getByLabelText("Every year"));
    await user.click(
      screen.getByRole("button", { name: "Save name and hours" }),
    );

    expect(value.save).toHaveBeenCalledWith(
      expect.objectContaining({
        opening_hours: {
          week: {},
          closures: [{ first: "2026-12-24", last: "2027-01-06", yearly: true }],
        },
      }),
      expect.any(Function),
    );
  });

  it("offers no further closure once the sixty the server takes are listed", () => {
    // The server refuses a table of more than `CLOSURES_MAX` closures.
    const closures = Array.from({ length: 60 }, () => ({
      first: "2030-08-01",
      last: null,
      yearly: false,
    }));
    render({ name: "", opening_hours: { week: {}, closures } });
    expect(
      screen.queryByRole("button", { name: "Add a closure" }),
    ).not.toBeInTheDocument();
  });

  it("says in the reader's language that the server refused the table", () => {
    render(
      { name: "", opening_hours: null },
      {
        ...setup(),
        error: new Error("Value error, Two spans of one day overlap."),
        refused: true,
      },
      Locale.de,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Der Server hat diese Öffnungszeiten oder diese Zeitzone abgelehnt.",
    );
  });

  it("sends no table once the switch is off", async () => {
    const user = userEvent.setup();
    const value = render({
      name: "Stadtbibliothek",
      opening_hours: { week: { mon: TWO_SPANS }, exceptions: [] },
    });

    await user.click(screen.getByLabelText("Publish opening hours"));
    await user.click(
      screen.getByRole("button", { name: "Save name and hours" }),
    );

    expect(value.save).toHaveBeenCalledWith(
      {
        name: "Stadtbibliothek",
        opening_hours: null,
        time_zone: "Europe/Vienna",
      },
      expect.any(Function),
    );
  });

  it("offers the zone the server sent and saves the one typed", async () => {
    const user = userEvent.setup();
    const value = render({
      name: "",
      opening_hours: null,
      time_zone: "America/Halifax",
    });

    const zone = screen.getByLabelText("Library time zone");
    expect(zone).toHaveValue("America/Halifax");
    await user.clear(zone);
    await user.type(zone, "Asia/Tokyo");
    await user.click(
      screen.getByRole("button", { name: "Save name and hours" }),
    );

    expect(value.save).toHaveBeenCalledWith(
      { name: "", opening_hours: null, time_zone: "Asia/Tokyo" },
      expect.any(Function),
    );
  });

  it("offers no third span on a day that has two", () => {
    render({ name: "", opening_hours: { week: { mon: TWO_SPANS } } });
    expect(screen.getAllByRole("button", { name: "Add a span" })).toHaveLength(
      6,
    );
  });

  it("names the weekdays through the locale", () => {
    render({ name: "", opening_hours: { week: {} } }, setup(), Locale.de);
    expect(screen.getByText("Montag")).toBeInTheDocument();
    expect(screen.getAllByText("Geschlossen")).toHaveLength(7);
  });

  // Keyed by index, removing the first row keeps the first row's inputs and
  // hands them the second row's values: the node asserted is what tells the two
  // apart, since the values read the same either way.
  it("keeps a span's own inputs when the span before it is removed", async () => {
    const user = userEvent.setup();
    render({ name: "", opening_hours: { week: { mon: TWO_SPANS } } });
    const monday = screen.getByRole("group", { name: "Monday" });
    const second = within(monday).getAllByLabelText("Opens")[1];

    await user.click(
      within(monday).getAllByRole("button", { name: "Remove this span" })[0]!,
    );

    expect(within(monday).getByLabelText("Opens")).toBe(second);
    expect(second).toHaveValue("14:00");
  });

  it("keeps a date's own input when the date before it is removed", async () => {
    const user = userEvent.setup();
    render({
      name: "",
      opening_hours: {
        week: {},
        exceptions: [
          { on: "2030-12-24", spans: [] },
          { on: "2030-12-31", spans: [] },
        ],
      },
    });
    const second = screen.getAllByLabelText("Date")[1];

    await user.click(
      screen.getAllByRole("button", { name: "Remove this date" })[0]!,
    );

    expect(screen.getByLabelText("Date")).toBe(second);
    expect(second).toHaveValue("2030-12-31");
  });

  it("offers to move the loans due on the closed dates the server names, and says how many moved", async () => {
    const user = userEvent.setup();
    const value = render({
      name: "",
      opening_hours: {
        week: {},
        exceptions: [{ on: "2099-12-24", spans: [] }],
      },
      closed_days_due: ["2099-12-24"],
    });

    expect(
      screen.getByText(
        "The library is closed on one day ahead. Loans due on it can move to the next open day.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Move those loans" }));

    expect(value.moveLoans).toHaveBeenCalledWith(
      ["2099-12-24"],
      expect.any(Function),
    );
    expect(
      screen.getByText("2 loans moved to the next open day."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Move those loans" }),
    ).not.toBeInTheDocument();
  });

  it("offers nothing for a closed date ahead the server names no loan due on", () => {
    // What the server answers once those loans moved, and always with no
    // library time zone chosen.
    render({
      name: "",
      opening_hours: {
        week: {},
        exceptions: [{ on: "2099-12-24", spans: [] }],
      },
      closed_days_due: [],
    });

    expect(
      screen.queryByRole("button", { name: "Move those loans" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the offer when the move fails", async () => {
    const user = userEvent.setup();
    const value = setup();
    value.moveLoans = vi.fn<UseLibraryProfileResult["moveLoans"]>();
    render(
      {
        name: "",
        opening_hours: {
          week: {},
          exceptions: [{ on: "2099-12-24", spans: [] }],
        },
        closed_days_due: ["2099-12-24"],
      },
      value,
    );

    await user.click(screen.getByRole("button", { name: "Move those loans" }));

    expect(
      screen.getByRole("button", { name: "Move those loans" }),
    ).toBeInTheDocument();
  });

  it("offers in German through the locale", () => {
    render(
      {
        name: "",
        opening_hours: {
          week: {},
          exceptions: [
            { on: "2099-12-24", spans: [] },
            { on: "2099-12-31", spans: [] },
          ],
        },
        closed_days_due: ["2099-12-24", "2099-12-31"],
      },
      setup(),
      Locale.de,
    );

    expect(
      screen.getByText(
        "Die Bibliothek ist an 2 kommenden Tagen geschlossen. Ausleihen, die an diesen Tagen fällig sind, lassen sich auf den nächsten Öffnungstag verschieben.",
      ),
    ).toBeInTheDocument();
  });
});
