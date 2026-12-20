/**
 * Tests for src/pages/SettingsPage/RecordSetsSettingsPage.
 *
 * The vendor record sets page (ticket 896). The load is the arm that matters:
 * the server answers a step at a time, and the page must keep asking until a
 * step says it is done, or a package of 250,000 records stops at the first
 * few thousand with nothing on the screen saying so.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RecordSetsSettingsPage from "../../../../src/pages/SettingsPage/RecordSetsSettingsPage";
import { Locale } from "../../../../src/api/generated/model";
import {
  mockApi,
  renderWithProviders,
  type MockApi,
  type StubResponse,
} from "../../../utils";

let api: MockApi;

const SET = {
  id: 1,
  name: "Vendor ebooks",
  vendor: "Acme",
  published: false,
  sru: false,
  oai: false,
  public_note: null,
  books: 12,
  withdrawn_books: 0,
  created_at: "2026-12-01T00:00:00Z",
};

const LOAD = {
  id: 9,
  record_set_id: 1,
  kind: "full",
  source: "upload",
  file_name: "acme.mrc",
  serialisation: "iso2709",
  charset: null,
  position: 0,
  records_seen: 0,
  added: 0,
  updated: 0,
  withdrawn: 0,
  refused: 0,
  started_at: "2026-12-01T00:00:00Z",
  finished_at: null,
};

function sets(...rows: Record<string, unknown>[]) {
  api.on(/\/api\/record-sets$/, { body: rows }, "GET");
}

function loads(...rows: Record<string, unknown>[]) {
  api.on(/\/api\/record-sets\/1\/loads$/, { body: rows }, "GET");
}

function step(position: number, truncated: boolean) {
  return {
    body: {
      load: {
        ...LOAD,
        position,
        finished_at: truncated ? null : "2026-12-01T00:05:00Z",
      },
      total_records: 300,
      truncated,
    },
  };
}

/**
 * Upload a file, read its preview and confirm the load; the first step stops
 * at record 100 and asks for more. Each continue is answered by `next`.
 */
async function loadAFile(next: () => StubResponse) {
  api.on(
    /\/api\/record-sets\/1\/preview/,
    {
      body: {
        serialisation: "iso2709",
        total_records: 300,
        would_add: 300,
        would_update: 0,
        would_withdraw: 0,
        refused: 0,
        rows: [],
      },
    },
    "POST",
  );
  api.on(/\/api\/record-sets\/1\/loads(\?|$)/, step(100, true), "POST");
  api.on(/\/continue$/, next, "POST");
  await userEvent.upload(
    await screen.findByLabelText("Choose a MARC file"),
    new File(["records"], "acme.mrc"),
  );
  // From here the loads list holds the load cut at record 100, as the server's
  // would once the first step committed.
  loads({ ...LOAD, position: 100 });
  await userEvent.click(await screen.findByRole("button", { name: "Load" }));
}

/** Press the purge, then confirm it in the dialog it raises. */
async function confirmThePurge() {
  await userEvent.click(
    await screen.findByRole("button", { name: "Purge the withdrawn ebooks" }),
  );
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Purge the withdrawn ebooks",
    }),
  );
}

function callsTo(path: RegExp, method: string) {
  return api.calls.filter(
    (call) => path.test(call.url) && call.method === method,
  );
}

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: true,
    },
  });
  api.on(
    /\/api\/settings$/,
    { body: { library_mode: true, home_lists_record_sets: false } },
    "GET",
  );
  api.on(/\/api\/record-sets\/folder$/, { body: { files: [] } }, "GET");
  sets(SET);
  loads();
});

describe("RecordSetsSettingsPage", () => {
  it("says record sets need library mode, and asks for none outside it", async () => {
    api.on("/api/settings/features", {
      body: { goodreads_lookup_enabled: false, default_locale: "en" },
    });
    renderWithProviders(<RecordSetsSettingsPage />);

    expect(
      await screen.findByText(/Record sets are part of library mode/),
    ).toBeInTheDocument();
    expect(callsTo(/\/api\/record-sets/, "GET")).toEqual([]);
  });

  it("lists each set with what it holds", async () => {
    sets({ ...SET, withdrawn_books: 3 });
    renderWithProviders(<RecordSetsSettingsPage />);

    expect(await screen.findByText("Vendor ebooks")).toBeInTheDocument();
    expect(
      screen.getByText("On the shelf: 12. Withdrawn: 3."),
    ).toBeInTheDocument();
  });

  it("makes a set under the name and vendor typed, trimmed", async () => {
    api.on(/\/api\/record-sets$/, { status: 201, body: SET }, "POST");
    renderWithProviders(<RecordSetsSettingsPage />);

    const heading = await screen.findByText("New record set");
    const form = within(heading.closest("section")!);
    await userEvent.type(form.getByLabelText("Name"), "  Open titles ");
    await userEvent.type(form.getByLabelText("Vendor"), "Acme");
    await userEvent.click(form.getByRole("button", { name: "Make the set" }));

    expect(api.lastCall(/\/api\/record-sets$/, "POST")?.body).toEqual({
      name: "Open titles",
      vendor: "Acme",
    });
  });

  it("holds SRU and OAI shut while the set is out of the catalogue", async () => {
    renderWithProviders(<RecordSetsSettingsPage />);

    expect(
      await screen.findByRole("checkbox", { name: "Over SRU" }),
    ).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Over OAI" })).toBeDisabled();
  });

  it("closes both doors in the write that takes a set out of the catalogue", async () => {
    sets({ ...SET, published: true, sru: true, oai: true });
    api.on(/\/api\/record-sets\/1$/, { body: SET }, "PATCH");
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.click(
      await screen.findByRole("checkbox", { name: "In the public catalogue" }),
    );

    expect(api.lastCall(/\/api\/record-sets\/1$/, "PATCH")?.body).toEqual({
      published: false,
      sru: false,
      oai: false,
    });
  });

  it("previews a file before loading it, and loads until the server says it is done", async () => {
    api.on(
      /\/api\/record-sets\/1\/preview/,
      {
        body: {
          serialisation: "iso2709",
          total_records: 300,
          would_add: 280,
          would_update: 15,
          would_withdraw: 5,
          refused: 0,
          rows: [
            { key: "acme-1", title: "First title", author: null, isbn: null },
          ],
        },
      },
      "POST",
    );
    api.on(/\/api\/record-sets\/1\/loads(\?|$)/, step(100, true), "POST");
    const steps = [step(200, true), step(300, false)];
    api.on(/\/continue$/, () => steps.shift() ?? step(300, false), "POST");
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.upload(
      await screen.findByLabelText("Choose a MARC file"),
      new File(["records"], "acme.mrc"),
    );

    expect(
      await screen.findByText(
        "Records: 300. To add: 280. To update: 15. To withdraw: 5. Refused: 0.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("First title")).toBeInTheDocument();
    expect(callsTo(/\/loads(\?|$)/, "POST")).toEqual([]);

    await userEvent.click(screen.getByRole("button", { name: "Load" }));

    await vi.waitFor(() =>
      expect(callsTo(/\/continue$/, "POST")).toHaveLength(2),
    );
    expect(callsTo(/\/loads(\?|$)/, "POST")).toHaveLength(1);
  });

  it("offers to carry on a load cut short, from where it stopped", async () => {
    loads({ ...LOAD, position: 120 });
    api.on(
      /\/api\/record-sets\/1\/loads\/9\/continue$/,
      step(300, false),
      "POST",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    expect(
      await screen.findByText("The load of acme.mrc stopped after record 120."),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Carry on loading" }),
    );

    await vi.waitFor(() =>
      expect(callsTo(/\/loads\/9\/continue$/, "POST")).toHaveLength(1),
    );
  });

  it("stops a load whose step moved no record, and offers to carry it on", async () => {
    renderWithProviders(<RecordSetsSettingsPage />);

    // A page that asked again would be answered the same until a last step
    // finishes, so the count below fails rather than the run never ending.
    const answers = [step(100, true), step(100, true)];
    await loadAFile(() => answers.shift() ?? step(300, false));

    expect(
      await screen.findByText("The load of acme.mrc stopped after record 100."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Carry on loading" }),
    ).toBeInTheDocument();
    expect(callsTo(/\/continue$/, "POST")).toHaveLength(1);
  });

  it("says a step failed, and offers to carry the load on", async () => {
    renderWithProviders(<RecordSetsSettingsPage />);

    await loadAFile(() => ({ status: 500 }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Carry on loading" }),
    ).toBeInTheDocument();
  });

  it("clears a failed step's error once carrying the load on finishes it", async () => {
    const answers: StubResponse[] = [{ status: 500 }, step(300, false)];
    renderWithProviders(<RecordSetsSettingsPage />);
    await loadAFile(() => answers.shift() ?? step(300, false));
    await screen.findByRole("alert");

    loads({ ...LOAD, position: 300, finished_at: "2026-12-01T00:05:00Z" });
    await userEvent.click(
      await screen.findByRole("button", { name: "Carry on loading" }),
    );

    await vi.waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(callsTo(/\/continue$/, "POST")).toHaveLength(2);
  });

  it("stops withdrawing at a step that withdrew nothing", async () => {
    // As above: a second request would be answered with the end, so asking
    // again shows as a count rather than as a walk that never stops.
    const answers = [
      { body: { updated: 0, unchanged: 5, skipped: 0, truncated: true } },
    ];
    api.on(
      /\/api\/books\/record-sets\/1$/,
      () =>
        answers.shift() ?? {
          body: { updated: 0, unchanged: 0, skipped: 0, truncated: false },
        },
      "DELETE",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw every ebook" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Withdraw every ebook",
      }),
    );

    expect(await screen.findByText("Ebooks withdrawn: 0.")).toBeInTheDocument();
    expect(callsTo(/\/api\/books\/record-sets\/1$/, "DELETE")).toHaveLength(1);
  });

  it("withdraws a set only once confirmed, a step at a time, and says how many", async () => {
    const answers = [
      { body: { updated: 10, unchanged: 0, skipped: 0, truncated: true } },
      { body: { updated: 2, unchanged: 0, skipped: 0, truncated: false } },
    ];
    api.on(
      /\/api\/books\/record-sets\/1$/,
      () => answers.shift() ?? { body: {} },
      "DELETE",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw every ebook" }),
    );
    expect(callsTo(/\/api\/books\/record-sets\/1$/, "DELETE")).toEqual([]);
    const dialog = screen.getByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Withdraw every ebook" }),
    );

    expect(
      await screen.findByText("Ebooks withdrawn: 12."),
    ).toBeInTheDocument();
    expect(callsTo(/\/api\/books\/record-sets\/1$/, "DELETE")).toHaveLength(2);
  });

  it("offers the purge once the set's ebooks are all withdrawn", async () => {
    sets({ ...SET, books: 0, withdrawn_books: 4 });
    renderWithProviders(<RecordSetsSettingsPage />);

    expect(
      await screen.findByRole("button", { name: "Purge the withdrawn ebooks" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Delete the set" }),
    ).not.toBeInTheDocument();
  });

  it("purges the withdrawn ebooks a step at a time, and says how many", async () => {
    sets({ ...SET, books: 0, withdrawn_books: 12 });
    const answers = [
      { body: { purged: 10, truncated: true } },
      { body: { purged: 2, truncated: false } },
    ];
    api.on(
      /\/api\/books\/record-sets\/1\/trash$/,
      () => answers.shift() ?? { body: { purged: 0, truncated: false } },
      "DELETE",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    await confirmThePurge();

    expect(await screen.findByText("Ebooks purged: 12.")).toBeInTheDocument();
    expect(
      callsTo(/\/api\/books\/record-sets\/1\/trash$/, "DELETE"),
    ).toHaveLength(2);
  });

  it("stops purging at a step that failed, and says so", async () => {
    sets({ ...SET, books: 0, withdrawn_books: 12 });
    // Past the failure the server would answer the end, so a walk that kept
    // going shows as a third request and a count on screen.
    const answers: StubResponse[] = [
      { body: { purged: 10, truncated: true } },
      { status: 500 },
    ];
    api.on(
      /\/api\/books\/record-sets\/1\/trash$/,
      () => answers.shift() ?? { body: { purged: 0, truncated: false } },
      "DELETE",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    await confirmThePurge();

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(
      callsTo(/\/api\/books\/record-sets\/1\/trash$/, "DELETE"),
    ).toHaveLength(2);
    expect(screen.queryByText(/Ebooks purged/)).not.toBeInTheDocument();
  });

  it("deletes an emptied set once confirmed", async () => {
    sets({ ...SET, books: 0, withdrawn_books: 0 });
    api.on(/\/api\/record-sets\/1$/, { status: 204 }, "DELETE");
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.click(
      await screen.findByRole("button", { name: "Delete the set" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Delete the set",
      }),
    );

    await vi.waitFor(() =>
      expect(callsTo(/\/api\/record-sets\/1$/, "DELETE")).toHaveLength(1),
    );
  });

  it("saves whether Home lists the sets' ebooks", async () => {
    api.on(
      /\/api\/settings$/,
      { body: { library_mode: true, home_lists_record_sets: true } },
      "PUT",
    );
    renderWithProviders(<RecordSetsSettingsPage />);

    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "List the sets' ebooks on Home",
      }),
    );

    expect(api.lastCall(/\/api\/settings$/, "PUT")?.body).toEqual({
      home_lists_record_sets: true,
    });
  });

  it("speaks German", async () => {
    renderWithProviders(<RecordSetsSettingsPage />, { locale: Locale.de });

    expect(
      await screen.findByText("Im Bestand: 12. Zurückgezogen: 0."),
    ).toBeInTheDocument();
  });
});
