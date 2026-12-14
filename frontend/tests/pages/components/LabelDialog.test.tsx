/**
 * Tests for src/pages/components/LabelDialog.tsx: the print dialog, through
 * its hooks in pages/hooks.ts, against a stubbed network.
 *
 * Timers are faked, setTimeout and clearTimeout only, because the plan waits
 * for the inputs to settle; faking every timer would also stop the promise
 * turns the query client runs on. Inputs are driven with fireEvent, which
 * user-event deadlocks against.
 */

import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  FilingRuleName,
  LabelRefusal,
  Locale,
  type ClassificationSchemeOut,
  type LabelPlanOut,
  type PlannedLabel,
  type LabelStockOut,
} from "../../../src/api/generated/model";
import { createQueryClient } from "../../../src/api/query-client";
import LabelDialog from "../../../src/pages/components/LabelDialog";
import { LABEL_PLAN_DEBOUNCE_MS } from "../../../src/pages/hooks";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";

const PLAN = "/api/labels/plan";
const PDF = "/api/labels/pdf";
const PRINTED = "/api/labels/printed";

const STOCKS: LabelStockOut[] = [
  {
    name: "L7651",
    per_sheet: 65,
    label_width_mm: 38.1,
    label_height_mm: 21.2,
    built_in: true,
    columns: 5,
    rows: 13,
    page_width_mm: 210,
    page_height_mm: 297,
    left_mm: 4.7,
    top_mm: 10.9,
    pitch_across_mm: 40.6,
    pitch_down_mm: 21.2,
    corner_radius_mm: 1.5,
    symbology: "code128",
  },
];

const SCHEMES: ClassificationSchemeOut[] = [
  {
    scheme: "ddc",
    name: "Dewey",
    built_in: true,
    filing: FilingRuleName.dewey,
  },
];

/** What the reader is told for each reason, written out, not looked up. */
const REASONS: Record<LabelRefusal, string> = {
  not_owned: "Not owned",
  withdrawn: "Withdrawn",
  lost: "Lost",
  no_call_number: "No number in this classification",
  no_accession: "No accession number yet",
  does_not_fit: "Too long for this label",
  cannot_draw: "Holds characters the label font cannot print",
};

/** One refused copy per reason, book ids 1 to 6. */
const EVERY_REFUSAL = Object.values(LabelRefusal).map((reason, index) => ({
  book_id: index + 1,
  title: `Book ${index + 1}`,
  reason,
}));

/** The one copy refused for having no accession number. */
const UNNUMBERED = EVERY_REFUSAL.find(
  (row) => row.reason === LabelRefusal.no_accession,
)!;

function planOf(refused: LabelPlanOut["refused"]): LabelPlanOut {
  return { labels: [], pages: 1, printable: 2, skipped: 0, refused };
}

const BOOK_IDS = [1, 2, 3, 4, 5, 6, 7, 8];

let api: MockApi;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  api = mockApi()
    .on("/api/labels/stocks", { body: STOCKS })
    .on("/api/settings/classification-schemes", { body: SCHEMES })
    .on(PLAN, { body: planOf(EVERY_REFUSAL) }, "POST");
});

afterEach(() => {
  vi.useRealTimers();
});

function planRequests(): number {
  return api.calls.filter((call) => call.url.endsWith(PLAN)).length;
}

/** Let the timers run `ms` and every reply they release land. */
async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function startAt(value: string) {
  fireEvent.change(screen.getByLabelText("Start at label"), {
    target: { value },
  });
}

function choosePrinter(value: string) {
  fireEvent.change(screen.getByLabelText("Printer"), { target: { value } });
}

/** Let a changed choice settle into its plan, then download the PDF. */
async function downloadOnceSettled() {
  await pass(LABEL_PLAN_DEBOUNCE_MS);
  await pass(0);
  fireEvent.click(screen.getByRole("button", { name: "Download the PDF" }));
  await pass(0);
}

async function openDialog(locale?: Locale) {
  const onClose = vi.fn<() => void>();
  const view = renderWithProviders(
    <LabelDialog bookIds={BOOK_IDS} onClose={onClose} />,
    { locale },
  );
  // The sheets answer first, then the inputs stand still, then the plan
  // answers: one pass for each.
  await pass(0);
  await pass(LABEL_PLAN_DEBOUNCE_MS);
  await pass(0);
  return view;
}

describe("LabelDialog", () => {
  it("lists each refused copy with its reason", async () => {
    await openDialog();
    for (const row of EVERY_REFUSAL) {
      const item = screen.getByRole("link", { name: row.title }).closest("li");
      expect(item).toHaveTextContent(REASONS[row.reason]);
    }
  });

  it("links each refused copy to its book", async () => {
    await openDialog();
    const link = screen.getByRole("link", { name: UNNUMBERED.title });
    expect(link).toHaveAttribute("href", `/book/${UNNUMBERED.book_id}`);
  });

  it("asks one plan for the settled choices on opening", async () => {
    await openDialog();
    expect(planRequests()).toBe(1);
    expect(api.lastCall(PLAN, "POST")?.body).toMatchObject({
      book_ids: BOOK_IDS,
      kind: "spine",
      stock: "L7651",
      scheme: "ddc",
      start_at: 0,
    });
  });

  it("asks one plan for two digits typed in a row", async () => {
    await openDialog();
    // "2" first: "1" is where the dialog starts, so it would be no change.
    startAt("2");
    await pass(LABEL_PLAN_DEBOUNCE_MS / 2);
    startAt("23");
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    expect(planRequests()).toBe(2);
    expect(api.lastCall(PLAN, "POST")?.body).toMatchObject({ start_at: 22 });
  });

  it("asks nothing for a start position past the sheet", async () => {
    await openDialog();
    startAt("66");
    await pass(LABEL_PLAN_DEBOUNCE_MS * 2);
    expect(planRequests()).toBe(1);
    expect(
      screen.getByText("This sheet holds labels 1 to 65."),
    ).toBeInTheDocument();
    // No plan is coming, so nothing may say one is.
    expect(
      screen.queryByText("Laying out the sheet..."),
    ).not.toBeInTheDocument();
  });

  it("offers no PDF of the previous job while a change settles", async () => {
    await openDialog();
    startAt("66");
    expect(
      screen.getByRole("button", { name: "Download the PDF" }),
    ).toBeDisabled();
  });

  it("says the sheets failed rather than waiting for them", async () => {
    api.on("/api/labels/stocks", {
      status: 500,
      body: { detail: "Sheets are down" },
    });
    await openDialog();
    expect(screen.getByRole("alert")).toHaveTextContent("Sheets are down");
    expect(
      screen.queryByText("Laying out the sheet..."),
    ).not.toBeInTheDocument();
  });

  it("downloads the PDF of the plan shown", async () => {
    api.on(
      PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:labels");
    const revoke = vi
      .spyOn(URL, "revokeObjectURL")
      .mockImplementation(() => {});
    const saved: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this);
    });
    await openDialog();
    startAt("3");
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(0);
    fireEvent.click(screen.getByRole("button", { name: "Download the PDF" }));
    await pass(0);
    expect(api.lastCall(PDF, "POST")?.body).toEqual(
      api.lastCall(PLAN, "POST")?.body,
    );
    expect(saved.map((anchor) => anchor.download)).toEqual([
      "endpaper-spine-labels.pdf",
    ]);
    expect(revoke).toHaveBeenCalledWith("blob:labels");
  });

  it("prints the job, plan and PDF both, on the printer chosen and on none once cleared", async () => {
    api
      .on("/api/labels/profiles", {
        body: [{ name: "Hall printer", right_mm: 1, down_mm: 0 }],
      })
      .on(
        PDF,
        { body: "%PDF", headers: { "content-type": "application/pdf" } },
        "POST",
      );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:labels");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await openDialog();

    choosePrinter("Hall printer");
    await downloadOnceSettled();
    const chosen = [
      api.lastCall(PLAN, "POST")?.body,
      api.lastCall(PDF, "POST")?.body,
    ];
    choosePrinter("");
    await downloadOnceSettled();
    const cleared = [
      api.lastCall(PLAN, "POST")?.body,
      api.lastCall(PDF, "POST")?.body,
    ];

    expect(chosen).toEqual([
      expect.objectContaining({ profile: "Hall printer" }),
      expect.objectContaining({ profile: "Hall printer" }),
    ]);
    expect(cleared).toEqual([
      expect.objectContaining({ profile: null }),
      expect.objectContaining({ profile: null }),
    ]);
  });

  it("numbers the unnumbered copies and asks the plan again", async () => {
    api.on("/api/books/bulk", { body: { updated: 1 } }, "POST");
    await openDialog();
    fireEvent.click(
      screen.getByRole("button", { name: "Give accession numbers" }),
    );
    await pass(0);
    expect(api.lastCall("/api/books/bulk", "POST")?.body).toEqual({
      book_ids: [UNNUMBERED.book_id],
      action: "assign_accession",
    });
    expect(planRequests()).toBe(2);
  });

  it("offers no numbering where every copy has a number", async () => {
    api.on(
      PLAN,
      { body: planOf(EVERY_REFUSAL.filter((row) => row !== UNNUMBERED)) },
      "POST",
    );
    await openDialog();
    expect(
      screen.queryByRole("button", { name: "Give accession numbers" }),
    ).not.toBeInTheDocument();
  });

  it("shows the wait a refused plan names, and asks no more", async () => {
    // The app's own client, not the test one with retries off: the point is
    // that its retry policy does not resend a rationed request.
    api.on(
      PLAN,
      {
        status: 429,
        body: { detail: "slow" },
        headers: { "retry-after": "42" },
      },
      "POST",
    );
    const queryClient = createQueryClient();
    const onClose = vi.fn<() => void>();
    renderWithProviders(<LabelDialog bookIds={[1]} onClose={onClose} />, {
      queryClient,
    });
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(10_000);
    expect(
      screen.getByText("Too many requests. Try again in 42 seconds."),
    ).toBeInTheDocument();
    expect(planRequests()).toBe(1);
  });

  it("renders in German", async () => {
    await openDialog(Locale.de);
    expect(
      screen.getByText("Zu druckende Etiketten: 2. Bögen: 1."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: UNNUMBERED.title }).closest("li"),
    ).toHaveTextContent("Noch keine Zugangsnummer");
    expect(
      screen.getByRole("button", { name: "Zugangsnummern vergeben" }),
    ).toBeInTheDocument();
  });
});

/** Two labels the plan placed, on the first sheet. */
const PLACED: PlannedLabel[] = [
  { book_id: 7, title: "Dune", page: 0, slot: 2 },
  { book_id: 8, title: "Emma", page: 0, slot: 3 },
];

/** A PDF door that answers, and a browser that saves without navigating. */
function stubDownload() {
  api
    .on(PLAN, { body: { ...planOf([]), labels: PLACED } }, "POST")
    .on(
      PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    )
    .on(PRINTED, { body: { stamped: 2, skipped: 0 } }, "POST");
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:labels");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
}

async function download() {
  fireEvent.click(screen.getByRole("button", { name: "Download the PDF" }));
  await pass(0);
}

describe("LabelDialog confirming the labels printed", () => {
  it("asks nothing before a PDF is saved", async () => {
    stubDownload();
    await openDialog();
    expect(
      screen.queryByRole("button", { name: /as printed/ }),
    ).not.toBeInTheDocument();
  });

  it("lists every downloaded label ticked, by title, sheet and slot", async () => {
    stubDownload();
    await openDialog();
    await download();
    expect(
      screen.getByRole("checkbox", { name: "Dune, sheet 1, label 3" }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Emma, sheet 1, label 4" }),
    ).toBeChecked();
  });

  it("stamps nothing on the download alone", async () => {
    stubDownload();
    await openDialog();
    await download();
    expect(api.lastCall(PRINTED, "POST")).toBeUndefined();
  });

  it("marks only the ticked copies, of the kind downloaded", async () => {
    stubDownload();
    await openDialog();
    await download();
    fireEvent.click(
      screen.getByRole("checkbox", { name: "Emma, sheet 1, label 4" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Mark 1 as printed" }));
    await pass(0);
    expect(api.lastCall(PRINTED, "POST")?.body).toEqual({
      book_ids: [7],
      kind: "spine",
    });
  });

  it("says how many were marked and asks the catalogue again", async () => {
    stubDownload();
    await openDialog();
    await download();
    const before = planRequests();
    fireEvent.click(screen.getByRole("button", { name: "Mark 2 as printed" }));
    await pass(0);
    expect(screen.getByText("Marked as printed: 2.")).toBeInTheDocument();
    // The plan is part of the catalogue: asked again, it shows the drop.
    expect(planRequests()).toBe(before + 1);
  });

  it("offers no mark with every label unticked", async () => {
    stubDownload();
    await openDialog();
    await download();
    for (const name of ["Dune, sheet 1, label 3", "Emma, sheet 1, label 4"])
      fireEvent.click(screen.getByRole("checkbox", { name }));
    expect(
      screen.getByRole("button", { name: "Mark 0 as printed" }),
    ).toBeDisabled();
  });

  it("says how many it could not mark", async () => {
    stubDownload();
    api.on(PRINTED, { body: { stamped: 1, skipped: 1 } }, "POST");
    await openDialog();
    await download();
    fireEvent.click(screen.getByRole("button", { name: "Mark 2 as printed" }));
    await pass(0);
    expect(screen.getByText("Not marked: 1.")).toBeInTheDocument();
  });

  it("marks the kind downloaded after another kind is chosen", async () => {
    stubDownload();
    await openDialog();
    await download();
    fireEvent.change(screen.getByLabelText("Label"), {
      target: { value: "item" },
    });
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(0);
    expect(api.lastCall(PLAN, "POST")?.body).toMatchObject({ kind: "item" });
    fireEvent.click(screen.getByRole("button", { name: "Mark 2 as printed" }));
    await pass(0);
    expect(api.lastCall(PRINTED, "POST")?.body).toMatchObject({
      kind: "spine",
    });
  });

  it("lists the labels of the sheet asked for, not of a plan asked again meanwhile", async () => {
    stubDownload();
    const pdf = heldOpen();
    api.on(PDF, pdf.respond, "POST");
    const view = await openDialog();
    await download();
    api.on(
      PLAN,
      {
        body: {
          ...planOf([]),
          labels: [{ book_id: 9, title: "Ulysses", page: 0, slot: 4 }],
        },
      },
      "POST",
    );
    const before = planRequests();
    act(() => {
      void view.queryClient.invalidateQueries();
    });
    await pass(0);
    expect(planRequests()).toBe(before + 1);
    pdf.release({
      body: "%PDF",
      headers: { "content-type": "application/pdf" },
    });
    await pass(0);
    expect(
      screen.getByRole("checkbox", { name: "Dune, sheet 1, label 3" }),
    ).toBeChecked();
    expect(
      screen.queryByRole("checkbox", { name: /Ulysses/ }),
    ).not.toBeInTheDocument();
  });

  it("offers no list for a PDF that failed", async () => {
    stubDownload();
    api.on(PDF, { status: 409, body: { detail: "The plan moved" } }, "POST");
    await openDialog();
    await download();
    expect(screen.getByRole("alert")).toHaveTextContent("The plan moved");
    expect(
      screen.queryByRole("checkbox", { name: /Dune/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /as printed/ }),
    ).not.toBeInTheDocument();
  });

  it("says the mark failed", async () => {
    stubDownload();
    api.on(
      PRINTED,
      { status: 500, body: { detail: "Stamps are down" } },
      "POST",
    );
    await openDialog();
    await download();
    fireEvent.click(screen.getByRole("button", { name: "Mark 2 as printed" }));
    await pass(0);
    expect(screen.getByRole("alert")).toHaveTextContent("Stamps are down");
  });

  it("asks in German", async () => {
    stubDownload();
    await openDialog(Locale.de);
    fireEvent.click(screen.getByRole("button", { name: "PDF herunterladen" }));
    await pass(0);
    expect(
      screen.getByRole("checkbox", { name: "Dune, Bogen 1, Etikett 3" }),
    ).toBeChecked();
    expect(
      screen.getByRole("button", { name: "2 als gedruckt markieren" }),
    ).toBeInTheDocument();
  });
});

const JOBS = "/api/print/jobs";

/** A plan that places two copies, and a queue that takes the job. */
function stubQueue() {
  api.on(PLAN, { body: { ...planOf([]), labels: PLACED } }, "POST");
  api.on(
    JOBS,
    {
      status: 201,
      body: {
        id: 4,
        items: 2,
        queued_at: "2026-12-11T09:00:00Z",
        role: "spine_label",
        state: "due",
      },
    },
    "POST",
  );
}

async function send(name = "Send to the label printer") {
  fireEvent.click(screen.getByRole("button", { name }));
  await pass(0);
}

describe("LabelDialog sending to the label printer", () => {
  it("queues the placed copies as one job of the spine role", async () => {
    stubQueue();
    await openDialog();
    await send();
    expect(api.lastCall(JOBS, "POST")?.body).toEqual({
      role: "spine_label",
      book_ids: [7, 8],
    });
  });

  it("queues the item role for item labels", async () => {
    stubQueue();
    await openDialog();
    fireEvent.change(screen.getByLabelText("Label"), {
      target: { value: "item" },
    });
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(0);
    await send();
    expect(api.lastCall(JOBS, "POST")?.body).toMatchObject({
      role: "item_label",
    });
  });

  it("says how many were queued", async () => {
    stubQueue();
    await openDialog();
    await send();
    expect(screen.getByText("Queued for the printer: 2.")).toBeInTheDocument();
  });

  it("forgets how many were queued once the kind of label changes", async () => {
    stubQueue();
    await openDialog();
    await send();
    fireEvent.change(screen.getByLabelText("Label"), {
      target: { value: "item" },
    });
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(0);
    expect(
      screen.queryByText("Queued for the printer: 2."),
    ).not.toBeInTheDocument();
  });

  it("offers no send while the plan places nothing", async () => {
    await openDialog();
    expect(
      screen.getByRole("button", { name: "Send to the label printer" }),
    ).toBeDisabled();
  });

  it("offers no send of the previous plan while a change settles", async () => {
    stubQueue();
    await openDialog();
    startAt("3");
    expect(
      screen.getByRole("button", { name: "Send to the label printer" }),
    ).toBeDisabled();
  });

  it("says the send failed", async () => {
    stubQueue();
    api.on(JOBS, { status: 404, body: { detail: "Nothing to print" } }, "POST");
    await openDialog();
    await send();
    expect(screen.getByRole("alert")).toHaveTextContent("Nothing to print");
  });

  it("sends in German", async () => {
    stubQueue();
    await openDialog(Locale.de);
    await send("An den Etikettendrucker senden");
    expect(
      screen.getByText("Für den Drucker eingereiht: 2."),
    ).toBeInTheDocument();
  });
});
