/** Tests for src/pages/PatronsPage/components/BatchEditDialog: one category and one expiry set on many patrons. */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PatronBatchOut } from "../../../../src/api/generated/model";
import BatchEditDialog from "../../../../src/pages/PatronsPage/components/BatchEditDialog";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const BATCH = "/api/patrons/batch";
const DONE = { updated: 2, unchanged: 0, skipped: 0 };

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
        {
          id: 3,
          name: "Child",
          patron_count: 0,
          created_at: "2026-01-01T00:00:00Z",
        },
      ],
    })
    .on(BATCH, { body: DONE }, "POST");
});

function open(onDone = vi.fn<(done: PatronBatchOut) => void>()) {
  renderWithProviders(
    <BatchEditDialog
      patronIds={[7, 9]}
      onDone={onDone}
      onClose={vi.fn<() => void>()}
    />,
  );
  return onDone;
}

describe("BatchEditDialog", () => {
  it("sends the category and the date chosen for every patron and hands back the counts", async () => {
    const onDone = open();
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Category" }),
      await screen.findByRole("option", { name: "Child" }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Registered until" }),
      "set",
    );
    fireEvent.change(screen.getByLabelText("New expiry date"), {
      target: { value: "2027-12-31" },
    });
    await user.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(onDone).toHaveBeenCalledWith(DONE));
    expect(api.lastCall(BATCH, "POST")?.body).toEqual({
      patron_ids: [7, 9],
      category_id: 3,
      expires_on: "2027-12-31",
    });
  });

  it("holds the apply while every box is left as it is", async () => {
    open();
    await screen.findByRole("combobox", { name: "Category" });
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
  });

  it("sends a cleared expiry as null and leaves the category out", async () => {
    const onDone = open();
    const user = userEvent.setup();
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Registered until" }),
      "clear",
    );
    await user.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api.lastCall(BATCH, "POST")?.body).toEqual({
      patron_ids: [7, 9],
      expires_on: null,
    });
  });

  it("holds the apply while a new expiry is chosen with no date typed", async () => {
    open();
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Registered until" }),
      "set",
    );
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
  });

  it("sends no category as null and leaves the expiry out", async () => {
    const onDone = open();
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Category" }),
      await screen.findByRole("option", { name: "No category" }),
    );
    await user.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api.lastCall(BATCH, "POST")?.body).toEqual({
      patron_ids: [7, 9],
      category_id: null,
    });
  });

  it("words a retired category's refusal in the reader's language", async () => {
    api.on(
      BATCH,
      {
        status: 409,
        body: {
          detail: { message: "Retired.", code: "category_unavailable" },
        },
      },
      "POST",
    );
    open();
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Category" }),
      await screen.findByRole("option", { name: "Child" }),
    );
    await user.click(screen.getByRole("button", { name: "Apply" }));

    expect(
      await screen.findByText(
        "This category is retired or no longer exists. Choose another.",
      ),
    ).toBeInTheDocument();
  });
});
