/**
 * Tests for src/pages/PatronsPage/components/CardDialog.tsx: the library card
 * print dialog, through its hooks in pages/hooks.ts, against a stubbed
 * network.
 *
 * Timers are faked, setTimeout and clearTimeout only, because the plan waits
 * for the inputs to settle, as `LabelDialog.test.tsx` says.
 */

import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  LabelRefusal,
  Locale,
  type CardPlanOut,
  type LabelStockOut,
} from "../../../../src/api/generated/model";
import { createQueryClient } from "../../../../src/api/query-client";
import CardDialog from "../../../../src/pages/PatronsPage/components/CardDialog";
import { LABEL_PLAN_DEBOUNCE_MS } from "../../../../src/pages/hooks";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const PLAN = "/api/patrons/cards/plan";
const PDF = "/api/patrons/cards/pdf";

const STOCKS: LabelStockOut[] = [
  {
    name: "Cards to cut, A4",
    per_sheet: 10,
    label_width_mm: 85.6,
    label_height_mm: 53.98,
    built_in: true,
    columns: 2,
    rows: 5,
    page_width_mm: 210,
    page_height_mm: 297,
    left_mm: 19.4,
    top_mm: 13.55,
    pitch_across_mm: 85.6,
    pitch_down_mm: 53.98,
    corner_radius_mm: 3.18,
    symbology: "code128",
  },
];

/** The spine sheet, first on offer as the server lists its stocks, and too small for any card. */
const SPINE_STOCK: LabelStockOut = {
  ...STOCKS[0]!,
  name: "Avery L7651",
  per_sheet: 65,
  label_width_mm: 38.1,
  label_height_mm: 21.2,
  columns: 5,
  rows: 13,
  pitch_across_mm: 40.6,
  pitch_down_mm: 21.2,
};

const PATRON_IDS = [3, 5, 8];

/** Two patrons refused, one for each reason a card can be refused. */
const PLAN_OUT: CardPlanOut = {
  cards: [{ patron_id: 3, page: 0, slot: 0, barcode: "20000034" }],
  pages: 1,
  printable: 1,
  skipped: 0,
  refused: [
    {
      patron_id: 5,
      name: "Maximiliane Wolkenstein-Trostburg",
      reason: LabelRefusal.does_not_fit,
    },
    { patron_id: 8, name: "李小龍", reason: LabelRefusal.cannot_draw },
  ],
};

let api: MockApi;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  api = mockApi()
    .on("/api/labels/stocks", { body: STOCKS })
    .on("/api/labels/profiles", { body: [] })
    .on(PLAN, { body: PLAN_OUT }, "POST");
});

afterEach(() => {
  vi.useRealTimers();
});

/** Let the timers run `ms` and every reply they release land. */
async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function openDialog(locale?: Locale) {
  const view = renderWithProviders(
    <CardDialog patronIds={PATRON_IDS} onClose={() => {}} />,
    { locale },
  );
  // The sheets answer, the inputs stand still, then the plan answers.
  await pass(0);
  await pass(LABEL_PLAN_DEBOUNCE_MS);
  await pass(0);
  return view;
}

/** The list item naming `name`. */
function rowOf(name: string): HTMLElement {
  return screen.getByText(name).closest("li")!;
}

describe("CardDialog", () => {
  it("lists each patron refused a card by name, with the reason", async () => {
    await openDialog();
    expect(screen.getByText("No card for these (2)")).toBeInTheDocument();
    expect(rowOf("Maximiliane Wolkenstein-Trostburg")).toHaveTextContent(
      "Does not fit a card on this sheet",
    );
    expect(rowOf("李小龍")).toHaveTextContent(
      "Name holds characters the card font cannot print",
    );
  });

  it("says how many cards and sheets print", async () => {
    await openDialog();
    expect(
      screen.getByText("Cards to print: 1. Sheets: 1."),
    ).toBeInTheDocument();
  });

  it("asks one plan for the patrons on the card sheet, from its first slot", async () => {
    await openDialog();
    expect(api.calls.filter((call) => call.url.endsWith(PLAN))).toHaveLength(1);
    expect(api.lastCall(PLAN, "POST")?.body).toEqual({
      patron_ids: PATRON_IDS,
      stock: "Cards to cut, A4",
      profile: null,
      start_at: 0,
      valid_until_caption: "Valid until",
    });
  });

  it("opens on a sheet that holds a card, so an ordinary patron gets one", async () => {
    // As the server lists them: the spine sheet first, refusing every card.
    api.on("/api/labels/stocks", { body: [SPINE_STOCK, ...STOCKS] });
    api.on(
      PLAN,
      (_url, init) => {
        const asked = JSON.parse(String(init.body)) as { stock: string };
        return {
          body:
            asked.stock === SPINE_STOCK.name
              ? {
                  cards: [],
                  pages: 0,
                  printable: 0,
                  skipped: 0,
                  refused: [
                    {
                      patron_id: 3,
                      name: "Ada Lovelace",
                      reason: LabelRefusal.does_not_fit,
                    },
                  ],
                }
              : {
                  cards: [{ patron_id: 3, page: 0, slot: 0, barcode: "2" }],
                  pages: 1,
                  printable: 1,
                  skipped: 0,
                  refused: [],
                },
        };
      },
      "POST",
    );
    await openDialog();
    expect(
      screen.getByText("Cards to print: 1. Sheets: 1."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Download the PDF" }),
    ).toBeEnabled();
  });

  it("names the sheet and its slots as cards, not labels", async () => {
    await openDialog();
    expect(screen.getByLabelText("Card sheet")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Start at card"), {
      target: { value: "11" },
    });
    expect(
      screen.getByText("This sheet holds cards 1 to 10."),
    ).toBeInTheDocument();
  });

  it("starts from the slot typed, counted from one", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText("Start at card"), {
      target: { value: "4" },
    });
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    expect(api.lastCall(PLAN, "POST")?.body).toMatchObject({ start_at: 3 });
  });

  it("says no library name is set and links to where it is set", async () => {
    api.on(
      PLAN,
      {
        status: 409,
        body: {
          detail: {
            message: "A card needs the library's name. Give one first.",
            code: "library_name_missing",
          },
        },
      },
      "POST",
    );
    await openDialog();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "A card carries the library's name, and none is set.",
    );
    expect(
      screen.getByRole("link", { name: "Set the library name" }),
    ).toHaveAttribute("href", "/settings/library");
  });

  it("shows a ration's wait rather than retrying", async () => {
    // The app's own client, with its retries, as in `LabelDialog.test.tsx`.
    api.on(
      PLAN,
      {
        status: 429,
        body: { detail: "Too many" },
        headers: { "retry-after": "30" },
      },
      "POST",
    );
    renderWithProviders(
      <CardDialog patronIds={PATRON_IDS} onClose={() => {}} />,
      { queryClient: createQueryClient() },
    );
    await pass(LABEL_PLAN_DEBOUNCE_MS);
    await pass(10_000);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Too many requests. Try again in 30 seconds.",
    );
    expect(api.calls.filter((call) => call.url.endsWith(PLAN))).toHaveLength(1);
  });

  it("downloads the PDF of the plan shown", async () => {
    api.on(
      PDF,
      { body: "%PDF", headers: { "content-type": "application/pdf" } },
      "POST",
    );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:cards");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "Download the PDF" }));
    await pass(0);
    expect(api.lastCall(PDF, "POST")?.body).toEqual(
      api.lastCall(PLAN, "POST")?.body,
    );
  });

  it("speaks German, and sends the caption in German", async () => {
    await openDialog(Locale.de);
    expect(
      screen.getByRole("heading", { name: "Bibliotheksausweise drucken" }),
    ).toBeInTheDocument();
    expect(rowOf("李小龍")).toHaveTextContent(
      "Name enthält Zeichen, die die Schrift des Ausweises nicht drucken kann",
    );
    expect(api.lastCall(PLAN, "POST")?.body).toMatchObject({
      valid_until_caption: "Gültig bis",
    });
  });
});

const JOBS = "/api/print/jobs";

function stubQueue() {
  api.on(
    JOBS,
    {
      status: 201,
      body: {
        id: 4,
        items: 1,
        queued_at: "2026-12-11T09:00:00Z",
        role: "library_card",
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

describe("CardDialog sending to the label printer", () => {
  it("queues the patrons the plan places as one card job", async () => {
    stubQueue();
    await openDialog();
    await send();
    expect(api.lastCall(JOBS, "POST")?.body).toEqual({
      role: "library_card",
      patron_ids: [3],
    });
    expect(screen.getByText("Queued for the printer: 1.")).toBeInTheDocument();
  });

  it("offers no send while the plan places nobody", async () => {
    api.on(PLAN, { body: { ...PLAN_OUT, cards: [], printable: 0 } }, "POST");
    await openDialog();
    expect(
      screen.getByRole("button", { name: "Send to the label printer" }),
    ).toBeDisabled();
  });

  it("says the send failed", async () => {
    api.on(
      JOBS,
      { status: 403, body: { detail: "Only an admin prints cards" } },
      "POST",
    );
    await openDialog();
    await send();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Only an admin prints cards",
    );
  });

  it("sends in German", async () => {
    stubQueue();
    await openDialog(Locale.de);
    await send("An den Etikettendrucker senden");
    expect(
      screen.getByText("Für den Drucker eingereiht: 1."),
    ).toBeInTheDocument();
  });
});
