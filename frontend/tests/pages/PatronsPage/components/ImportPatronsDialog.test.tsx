/** Tests for src/pages/PatronsPage/components/ImportPatronsDialog: another system's patrons imported from a CSV, each category code mapped first, and the report of what the file did. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  PatronImportOut,
  PatronImportPreviewOut,
} from "../../../../src/api/generated/model";
import ImportPatronsDialog from "../../../../src/pages/PatronsPage/components/ImportPatronsDialog";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const IMPORT = /\/api\/patrons\/import$/;
const PREVIEW = /\/api\/patrons\/import\/preview$/;
const READ: PatronImportPreviewOut = { rows: 2, codes: [] };
const RETIRED = "Patron category 5 is retired, so no patron can be given it.";
const DONE: PatronImportOut = {
  imported: 2,
  cards_issued: 1,
  refused: [
    {
      row: 3,
      reason: "taken",
      card_number: "K1",
      fields: [],
      category_code: null,
    },
    {
      row: 5,
      reason: "invalid",
      card_number: null,
      fields: ["surname"],
      category_code: null,
    },
  ],
  possible_duplicates: [4],
  ignored_columns: ["branchcode"],
};
const CODES: PatronImportPreviewOut = {
  rows: 5,
  codes: [
    { category_code: "PT", rows: 3, named_category_id: null },
    { category_code: "Child", rows: 2, named_category_id: 4 },
  ],
};

let api: MockApi;

beforeEach(() => {
  api = mockApi()
    .on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
        public_catalogue_published: false,
        patron_accounts_offered: false,
      },
    })
    .on("/api/fees/categories", {
      body: [
        { id: 3, name: "Adult", patron_count: 0, created_at: "2026-01-01" },
        { id: 4, name: "Child", patron_count: 0, created_at: "2026-01-01" },
        {
          id: 5,
          name: "Pensioner",
          patron_count: 0,
          created_at: "2026-01-01",
          retired_at: "2026-06-01",
        },
      ],
    })
    .on(PREVIEW, { body: READ }, "POST")
    .on(IMPORT, { body: DONE }, "POST");
});

async function chooseAFile() {
  renderWithProviders(<ImportPatronsDialog onClose={vi.fn<() => void>()} />);
  const user = userEvent.setup();
  const file = new File(["surname\nRoe\n"], "patrons.csv", {
    type: "text/csv",
  });
  await user.upload(screen.getByLabelText("CSV file"), file);
  return user;
}

async function sendAFile() {
  const user = await chooseAFile();
  const start = screen.getByRole("button", { name: "Import" });
  await vi.waitFor(() => expect(start).toBeEnabled());
  await user.click(start);
  return user;
}

describe("ImportPatronsDialog", () => {
  it("holds the import until a file is chosen", () => {
    renderWithProviders(<ImportPatronsDialog onClose={vi.fn<() => void>()} />);
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("sends the chosen file and reports the counts", async () => {
    await sendAFile();

    expect(
      await screen.findByText(
        "Imported: 2. Card numbers issued: 1. Refused: 2.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(IMPORT, "POST")?.body).toBeInstanceOf(FormData);
  });

  it("lists each refused row with its card and why, a field by the form's own label", async () => {
    await sendAFile();

    const taken = await screen.findByRole("row", { name: /^3 K1/ });
    expect(taken).toHaveTextContent("Another patron carries this card number");
    expect(screen.getByRole("row", { name: /^5/ })).toHaveTextContent(
      "The form would refuse it: Surname",
    );
  });

  it("lists each category code of the file with its rows, the category its name is picked already", async () => {
    api.on(PREVIEW, { body: CODES }, "POST");
    await chooseAFile();

    expect(
      await screen.findByRole("row", { name: /^PT 3/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("combobox", { name: "Category for PT" }),
    ).toHaveDisplayValue("Not imported");
    await vi.waitFor(() =>
      expect(
        screen.getByRole("combobox", { name: "Category for Child" }),
      ).toHaveDisplayValue("Child"),
    );
  });

  it("offers no retired category for a code", async () => {
    api.on(PREVIEW, { body: CODES }, "POST");
    await chooseAFile();

    const pick = await screen.findByRole("combobox", {
      name: "Category for PT",
    });
    const offered = () =>
      [...pick.querySelectorAll("option")].map((option) => option.textContent);
    await vi.waitFor(() =>
      expect(offered()).toEqual(["Not imported", "Adult", "Child"]),
    );
  });

  it("sends the category picked for each code, and none for a code left not imported", async () => {
    api.on(PREVIEW, { body: CODES }, "POST");
    const user = await chooseAFile();
    await screen.findAllByRole("option", { name: "Adult" });
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Category for Child" }),
      "Not imported",
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Category for PT" }),
      "Adult",
    );
    await user.click(screen.getByRole("button", { name: "Import" }));

    await screen.findByRole("status");
    const sent = api.lastCall(IMPORT, "POST")?.body as FormData;
    expect(JSON.parse(String(sent.get("categories")))).toEqual({ PT: 3 });
  });

  it("says a row refused for a code left not imported was given no category, and what to do", async () => {
    api.on(
      IMPORT,
      {
        body: {
          ...DONE,
          refused: [
            {
              row: 6,
              reason: "unmapped_category",
              card_number: "K9",
              fields: [],
              category_code: "PT",
            },
          ],
        },
      },
      "POST",
    );
    await sendAFile();

    expect(await screen.findByRole("row", { name: /^6 K9/ })).toHaveTextContent(
      "No category was picked for its code PT: pick one and send the file again",
    );
  });

  it("names the possible duplicates by row and the columns not read", async () => {
    await sendAFile();

    expect(
      await screen.findByText(/same name or email address: rows 4\./),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Columns not read: branchcode."),
    ).toBeInTheDocument();
  });

  it("words a file refused whole by its code as soon as it is chosen, in the reader's language", async () => {
    api.on(
      PREVIEW,
      {
        status: 400,
        body: { detail: { message: "No surname.", code: "no_surname" } },
      },
      "POST",
    );
    await chooseAFile();

    expect(
      await screen.findByText(
        "That file has no surname column, so no patron in it can be registered.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("shows the server's words for a refusal it sends no known code for", async () => {
    api.on(
      IMPORT,
      {
        status: 400,
        body: { detail: RETIRED },
      },
      "POST",
    );
    await sendAFile();

    expect(await screen.findByText(RETIRED)).toBeInTheDocument();
  });
});
