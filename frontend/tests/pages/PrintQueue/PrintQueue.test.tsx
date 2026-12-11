/**
 * Tests for src/pages/PrintQueue: the print queue a member prints by hand,
 * its jobs with their claim, Mark as printed, and a mark that lost its race.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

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
    ...overrides,
  };
}

/** The print queue's own section, by its heading. */
async function printQueue() {
  return within(await screen.findByRole("region", { name: "Print queue" }));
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
