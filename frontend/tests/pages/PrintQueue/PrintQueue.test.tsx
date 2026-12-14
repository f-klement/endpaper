/**
 * Tests for src/pages/PrintQueue: the print queue a member prints by hand,
 * its jobs with their claim, Mark as printed, a mark that lost its race,
 * the slips printed as one PDF, an overdue notice job's letters, and what
 * waits per role with no printer online.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  Locale,
  PrintJobState,
  PrintRole,
  type PrintJobOut,
} from "../../../src/api/generated/model";
import PrintQueue from "../../../src/pages/PrintQueue";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

const PRINT_JOBS = "/api/print/jobs";

beforeEach(() => {
  api = mockApi();
  api.on(PRINT_JOBS, { body: [] }, "GET");
});

function job(overrides: Partial<PrintJobOut> = {}): PrintJobOut {
  return {
    id: 21,
    role: PrintRole.pickup_slip,
    state: PrintJobState.due,
    queued_at: "2026-12-01T09:30:00Z",
    items: 3,
    stranded: false,
    ...overrides,
  };
}

/** The print queue's own section, by its heading. */
async function printQueue() {
  return within(await screen.findByRole("region", { name: "Print queue" }));
}

/** Stubs what a download touches, so the PDF fetched is handed nowhere. */
function downloads() {
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:slips");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
}

describe("the print queue", () => {
  it("lists each job waiting with its role, what is in it and its claim", async () => {
    api.on(
      PRINT_JOBS,
      {
        body: [
          job(),
          job({
            id: 22,
            role: PrintRole.spine_label,
            state: PrintJobState.claimed,
            items: 1,
          }),
        ],
      },
      "GET",
    );
    renderWithProviders(<PrintQueue />);

    const queue = await printQueue();
    const [slips, labels] = queue.getAllByRole("listitem");
    expect(slips).toHaveTextContent("Pickup slips · 3 items");
    expect(slips).toHaveTextContent("Waiting for a printer");
    expect(labels).toHaveTextContent("Spine labels · One item");
    expect(labels).toHaveTextContent("A printer has taken it");
  });

  it("says a job held for its batch is held, not waiting for a printer", async () => {
    const held = job({
      role: PrintRole.spine_label,
      state: PrintJobState.waiting,
    });
    api.on(PRINT_JOBS, { body: [held] }, "GET");
    renderWithProviders(<PrintQueue />);

    const queue = await printQueue();
    expect(queue.getByRole("listitem")).toHaveTextContent(
      "Held to print with others on one sheet",
    );
  });

  it("counts what waits per role with no printer online, and says nothing of a role with one", async () => {
    const offline = { stranded: true };
    const jobs = [
      job(offline),
      job({ ...offline, id: 22, items: 2 }),
      job({ ...offline, id: 23, role: PrintRole.spine_label, items: 1 }),
      job({ id: 24, role: PrintRole.item_label, items: 4 }),
    ];
    api.on(PRINT_JOBS, { body: jobs }, "GET");
    renderWithProviders(<PrintQueue />);

    const queue = await printQueue();
    expect(
      queue.getByText("5 waiting, no printer online for Pickup slips"),
    ).toBeInTheDocument();
    expect(
      queue.getByText("One waiting, no printer online for Spine labels"),
    ).toBeInTheDocument();
    expect(queue.queryByText(/no printer online for Item labels/)).toBeNull();
  });

  it("counts what waits with no printer online in German", async () => {
    api.on(PRINT_JOBS, { body: [job({ stranded: true })] }, "GET");
    renderWithProviders(<PrintQueue />, { locale: Locale.de });

    expect(
      await screen.findByText(
        "3 Einträge warten, kein Drucker online für Abholzettel",
      ),
    ).toBeInTheDocument();
  });

  it("draws no print queue when nothing waits", async () => {
    renderWithProviders(<PrintQueue />);
    await waitFor(() => expect(api.lastCall(PRINT_JOBS, "GET")).toBeDefined());

    expect(screen.queryByRole("region", { name: "Print queue" })).toBeNull();
  });

  it("marks a job printed and asks the queue again", async () => {
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on("/api/print/jobs/21/printed", { status: 204 }, "POST");
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();
    const asked = () =>
      api.calls.filter(
        (call) => call.method === "GET" && call.url.endsWith(PRINT_JOBS),
      ).length;
    const before = asked();

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Mark as printed" }));

    await waitFor(() => expect(asked()).toBe(before + 1));
    expect(api.lastCall("/api/print/jobs/21/printed", "POST")).toBeDefined();
  });

  it("says a mark that lost its race lost it, rather than that it failed", async () => {
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on(
      "/api/print/jobs/21/printed",
      { status: 404, body: { detail: "No such print job" } },
      "POST",
    );
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Mark as printed" }));

    expect(await queue.findByRole("status")).toHaveTextContent(
      "That job is no longer waiting: somebody printed it first, or nothing in it is left to print.",
    );
    expect(queue.queryByText("No such print job")).toBeNull();
  });

  it("says it in German", async () => {
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on(
      "/api/print/jobs/21/printed",
      { status: 404, body: { detail: "No such print job" } },
      "POST",
    );
    renderWithProviders(<PrintQueue />, { locale: Locale.de });
    const queue = within(
      await screen.findByRole("region", { name: "Druckwarteschlange" }),
    );

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Als gedruckt markieren" }));

    expect(await queue.findByRole("status")).toHaveTextContent(
      "Dieser Auftrag wartet nicht mehr",
    );
  });
});

describe("printing the slips", () => {
  const SLIPS_PDF = "/api/print/slips/pdf";

  it("prints every slip job listed as one PDF, with the ready until caption", async () => {
    api.on(
      PRINT_JOBS,
      {
        body: [
          job(),
          job({ id: 22, role: PrintRole.spine_label }),
          job({ id: 23 }),
        ],
      },
      "GET",
    );
    api.on(
      SLIPS_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    downloads();
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Print slips" }));

    await waitFor(() =>
      expect(api.lastCall(SLIPS_PDF, "POST")?.body).toEqual({
        job_ids: [21, 23],
        until_caption: "Ready until",
      }),
    );
    expect(queue.getByText(/turn the stack over before cutting/)).toBeVisible();
  });

  it("prints the oldest 200 of more slip jobs, and says so", async () => {
    const waiting = Array.from({ length: 201 }, (_, index) =>
      job({ id: index + 1 }),
    );
    api.on(PRINT_JOBS, { body: waiting }, "GET");
    api.on(
      SLIPS_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    downloads();
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Print slips" }));

    await waitFor(() =>
      expect(api.lastCall(SLIPS_PDF, "POST")?.body).toMatchObject({
        job_ids: waiting.slice(0, 200).map((slip) => slip.id),
      }),
    );
    expect(
      queue.getByText("Prints the oldest 200 of 201 slip jobs.", {
        exact: false,
      }),
    ).toBeVisible();
  });

  it("marks the slips of the PDF printed with one confirmation", async () => {
    const SLIPS_PRINTED = "/api/print/slips/printed";
    api.on(
      PRINT_JOBS,
      { body: [job(), job({ id: 22, role: PrintRole.spine_label })] },
      "GET",
    );
    api.on(
      SLIPS_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    api.on(SLIPS_PRINTED, { status: 204 }, "POST");
    downloads();
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();
    const user = userEvent.setup();

    expect(
      queue.queryByRole("button", { name: "Mark these slips printed" }),
    ).toBeNull();
    await user.click(queue.getByRole("button", { name: "Print slips" }));
    await user.click(
      await queue.findByRole("button", { name: "Mark these slips printed" }),
    );

    await waitFor(() =>
      expect(api.lastCall(SLIPS_PRINTED, "POST")?.body).toEqual(
        api.lastCall(SLIPS_PDF, "POST")?.body,
      ),
    );
    expect(api.lastCall(SLIPS_PRINTED, "POST")?.body).toMatchObject({
      job_ids: [21],
    });
  });

  it("drops the mark without an error once its slips were marked elsewhere", async () => {
    const SLIPS_PRINTED = "/api/print/slips/printed";
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on(
      SLIPS_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    api.on(
      SLIPS_PRINTED,
      { status: 404, body: { detail: "No such print job" } },
      "POST",
    );
    downloads();
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();
    const user = userEvent.setup();

    await user.click(queue.getByRole("button", { name: "Print slips" }));
    await user.click(
      await queue.findByRole("button", { name: "Mark these slips printed" }),
    );

    await waitFor(() =>
      expect(
        queue.queryByRole("button", { name: "Mark these slips printed" }),
      ).toBeNull(),
    );
    expect(queue.queryByText("No such print job", { exact: false })).toBeNull();
    expect(
      queue.queryByText("Could not mark the slips printed", { exact: false }),
    ).toBeNull();
  });

  it("offers no slip printing when only labels wait", async () => {
    api.on(PRINT_JOBS, { body: [job({ role: PrintRole.spine_label })] }, "GET");
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    expect(queue.queryByRole("button", { name: "Print slips" })).toBeNull();
  });

  it("says why no slip could be drawn", async () => {
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on(
      SLIPS_PDF,
      { status: 409, body: { detail: "No slip in these jobs can be drawn." } },
      "POST",
    );
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Print slips" }));

    expect(await queue.findByRole("alert")).toHaveTextContent(
      "No slip in these jobs can be drawn.",
    );
  });

  it("sends the caption in German", async () => {
    api.on(PRINT_JOBS, { body: [job()] }, "GET");
    api.on(
      SLIPS_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    downloads();
    renderWithProviders(<PrintQueue />, { locale: Locale.de });
    const queue = within(
      await screen.findByRole("region", { name: "Druckwarteschlange" }),
    );

    await userEvent
      .setup()
      .click(queue.getByRole("button", { name: "Abholzettel drucken" }));

    await waitFor(() =>
      expect(api.lastCall(SLIPS_PDF, "POST")?.body).toMatchObject({
        until_caption: "Bereit bis",
      }),
    );
  });
});

/** An overdue notice job, its fields as `overrides` says. */
function notice(overrides: Partial<PrintJobOut> = {}): PrintJobOut {
  return job({
    id: 31,
    role: PrintRole.overdue_notice,
    items: 2,
    ...overrides,
  });
}

/** The row at `index`, failing the test where there is none. */
function rowAt(rows: HTMLElement[], index: number): HTMLElement {
  const row = rows[index];
  if (row === undefined) throw new Error(`no row at ${index}`);
  return row;
}

describe("printing the overdue notices", () => {
  const NOTICES_PDF = "/api/print/notices/pdf";

  it("prints the letters of that notice job alone", async () => {
    api.on(PRINT_JOBS, { body: [job(), notice(), notice({ id: 32 })] }, "GET");
    api.on(
      NOTICES_PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    downloads();
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();
    const first = rowAt(queue.getAllByRole("listitem"), 1);

    expect(first).toHaveTextContent("Overdue notices · 2 items");
    await userEvent
      .setup()
      .click(within(first).getByRole("button", { name: "Print letters" }));

    await waitFor(() =>
      expect(api.lastCall(NOTICES_PDF, "POST")?.body).toEqual({
        job_ids: [31],
      }),
    );
  });

  it("offers no letters on a job of another role", async () => {
    api.on(PRINT_JOBS, { body: [job({ role: PrintRole.spine_label })] }, "GET");
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();

    expect(queue.queryByRole("button", { name: "Print letters" })).toBeNull();
  });

  it("says on its own row why no letter could be drawn", async () => {
    api.on(PRINT_JOBS, { body: [notice(), notice({ id: 32 })] }, "GET");
    api.on(
      NOTICES_PDF,
      { status: 409, body: { detail: "Nothing in them is overdue now" } },
      "POST",
    );
    renderWithProviders(<PrintQueue />);
    const queue = await printQueue();
    const rows = queue.getAllByRole("listitem");
    const [first, second] = [rowAt(rows, 0), rowAt(rows, 1)];

    await userEvent
      .setup()
      .click(within(second).getByRole("button", { name: "Print letters" }));

    expect(await within(second).findByRole("alert")).toHaveTextContent(
      "Nothing in them is overdue now",
    );
    expect(within(first).queryByRole("alert")).toBeNull();
  });

  it("names the role and the button in German", async () => {
    api.on(PRINT_JOBS, { body: [notice()] }, "GET");
    renderWithProviders(<PrintQueue />, { locale: Locale.de });
    const queue = within(
      await screen.findByRole("region", { name: "Druckwarteschlange" }),
    );

    expect(queue.getByRole("listitem")).toHaveTextContent("Mahnschreiben");
    expect(
      queue.getByRole("button", { name: "Briefe drucken" }),
    ).toBeInTheDocument();
  });
});
