/**
 * Tests for src/pages/SettingsPage/MailTextsSettingsPage/MailTextsSettingsPage.tsx.
 *
 * The server owns the rule a text meets, so what the page must get right is
 * where each answer lands: a refusal on its own field and only while it still
 * judges what is typed, a write sent with the texts the admin meant, and a
 * preview drawn as the characters the server wrote.
 */

import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Locale } from "../../../../src/api/generated/model";
import MailTextsSettingsPage from "../../../../src/pages/SettingsPage/MailTextsSettingsPage";
import { PREVIEW_DEBOUNCE_MS } from "../../../../src/pages/SettingsPage/MailTextsSettingsPage/hooks";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

const shipped = (text: string) => ({
  en: { shipped: text },
  de: { shipped: text },
});

const LISTING = {
  locale: "en",
  orphans: [],
  shared: [],
  messages: [
    {
      name: "patronOverdue",
      channels: ["mail"],
      security: false,
      shared: [],
      keys: [
        {
          key: "patronOverdue.subject",
          placeholders: [],
          required: [],
          texts: {
            en: {
              shipped: "Overdue books",
              override: "Late books",
              shipped_then: "Overdue",
              changed: true,
              in_use: true,
            },
            de: { shipped: "Überfällige Bücher" },
          },
        },
        {
          key: "patronOverdue.intro",
          placeholders: ["name"],
          required: [],
          texts: shipped("Hello there"),
        },
      ],
    },
    {
      name: "verify",
      channels: ["mail"],
      security: true,
      shared: [],
      keys: [
        {
          key: "verify.subject",
          placeholders: [],
          required: [],
          texts: shipped("Confirm your address"),
        },
      ],
    },
  ],
};

const SAVE = "/api/mail-texts/en/patronOverdue";
const OVERDUE = { name: "Edit Overdue books" };
const RESET = { name: "Use the shipped text for the whole message" };

function features(libraryMode: boolean) {
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: libraryMode,
    },
  });
}

beforeEach(() => {
  api = mockApi();
  features(true);
  api.on("/api/mail-texts", { body: LISTING }, "GET");
  api.on("/api/mail-texts/preview", {
    body: { subject: "Late books", body: "Hello there" },
  });
  api.on(SAVE, { body: LISTING }, "PUT");
  api.on(SAVE, { body: LISTING }, "DELETE");
});

afterEach(() => {
  vi.useRealTimers();
});

async function openOverdue() {
  renderWithProviders(<MailTextsSettingsPage />);
  fireEvent.click(await screen.findByRole("button", OVERDUE));
}

/** The same, under a faked `setTimeout`, where `findBy` would never see it. */
async function openOverdueOnAFakeClock() {
  const rendered = renderWithProviders(<MailTextsSettingsPage />);
  await vi.waitFor(() =>
    expect(screen.getByRole("button", OVERDUE)).toBeInTheDocument(),
  );
  fireEvent.click(screen.getByRole("button", OVERDUE));
  return rendered;
}

const writes = (method: string) =>
  api.calls.filter((call) => call.url.includes(SAVE) && call.method === method);

const previews = () =>
  api.calls.filter((call) => call.url.includes("/api/mail-texts/preview"));

const subject = () => screen.getByLabelText("Subject");

/** A keystroke in the subject, then a quarter of the preview's rest. */
async function typeBriefly(value: string) {
  fireEvent.change(subject(), { target: { value } });
  await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS / 4));
}

async function aRefusedSave() {
  api.on(
    SAVE,
    {
      status: 400,
      body: {
        detail: {
          message: "Some texts cannot be sent as written.",
          refusals: { "patronOverdue.subject": "empty" },
        },
      },
    },
    "PUT",
  );
  await openOverdue();
  fireEvent.change(subject(), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("It is empty.");
}

describe("MailTextsSettingsPage", () => {
  it("marks a card whose shipped text changed under the library's own", async () => {
    renderWithProviders(<MailTextsSettingsPage />);

    expect(await screen.findByText("Shipped text changed")).toBeInTheDocument();
  });

  it("saves the library's own text again on Keep mine", async () => {
    await openOverdue();
    fireEvent.click(screen.getByRole("button", { name: "Keep mine" }));

    await vi.waitFor(() => expect(writes("PUT")).toHaveLength(1));
    expect(writes("PUT")[0]?.body).toEqual({
      texts: { "patronOverdue.subject": "Late books" },
    });
  });

  it("puts a refused save's reason on the refused field alone", async () => {
    await aRefusedSave();

    expect(subject()).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Introduction")).toHaveAttribute(
      "aria-invalid",
      "false",
    );
  });

  it("takes a save's refusal off its field once the text is edited", async () => {
    await aRefusedSave();

    fireEvent.change(subject(), { target: { value: "Late" } });

    expect(screen.queryByText("It is empty.")).not.toBeInTheDocument();
    expect(subject()).toHaveAttribute("aria-invalid", "false");
  });

  it("shows an English save's refusal on no field of another language", async () => {
    await aRefusedSave();

    fireEvent.click(screen.getByRole("tab", { name: "German" }));

    expect(subject()).toHaveValue("Überfällige Bücher");
    expect(screen.queryByText("It is empty.")).not.toBeInTheDocument();
  });

  it("asks before a reset, naming the message, then deletes its texts", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    await openOverdue();
    fireEvent.click(screen.getByRole("button", RESET));

    expect(confirm).toHaveBeenCalledWith(
      expect.stringContaining("Overdue books"),
    );
    await vi.waitFor(() => expect(writes("DELETE")).toHaveLength(1));
  });

  it("deletes nothing when the reset is not confirmed", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    await openOverdue();
    fireEvent.click(screen.getByRole("button", RESET));
    // A write sent after the refused reset, so a DELETE that reset sent would
    // already be on record: asserted at once, this passed with no confirm.
    fireEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    await vi.waitFor(() => expect(writes("PUT")).toHaveLength(1));

    expect(writes("DELETE")).toEqual([]);
  });

  it("draws a saved text the release refuses with its refusal until it is edited", async () => {
    const [overdue, verify] = LISTING.messages;
    const [subjectKey, ...rest] = overdue?.keys ?? [];
    const refused = {
      shipped: "Overdue books",
      override: "",
      in_use: false,
      refusal: "empty",
    };
    const keys = [{ ...subjectKey, texts: { en: refused } }, ...rest];
    api.on(
      "/api/mail-texts",
      { body: { ...LISTING, messages: [{ ...overdue, keys }, verify] } },
      "GET",
    );
    await openOverdue();

    expect(screen.getByText("It is empty.")).toBeInTheDocument();
    fireEvent.change(subject(), { target: { value: "Late" } });
    expect(screen.queryByText("It is empty.")).not.toBeInTheDocument();
  });

  it("labels a plural pair by its form, a month by its number, and an unknown role by its key", async () => {
    api.on(
      "/api/mail-texts",
      {
        body: {
          ...LISTING,
          shared: ["month.3", "days.one", "days.other", "odd.thing"].map(
            (key) => ({
              key,
              placeholders: [],
              required: [],
              texts: shipped(key),
            }),
          ),
        },
      },
      "GET",
    );
    renderWithProviders(<MailTextsSettingsPage />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Edit Shared words" }),
    );

    expect(screen.getByLabelText("Month 3")).toHaveValue("month.3");
    expect(screen.getByLabelText("Days overdue, for one")).toHaveValue(
      "days.one",
    );
    expect(screen.getByLabelText("Days overdue, for several")).toHaveValue(
      "days.other",
    );
    expect(screen.getByLabelText("odd.thing")).toHaveValue("odd.thing");
  });

  it("inserts a placeholder chip at the cursor", async () => {
    await openOverdue();
    const field = screen.getByLabelText<HTMLTextAreaElement>("Introduction");
    field.setSelectionRange(5, 5);
    fireEvent.click(screen.getByRole("button", { name: "Insert name" }));

    expect(field).toHaveValue("Hello{name} there");
  });

  it("asks the preview once the drafts have rested, not per keystroke", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    await openOverdueOnAFakeClock();
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));
    await vi.waitFor(() => expect(previews()).toHaveLength(1));

    await typeBriefly("L");
    await typeBriefly("La");
    await typeBriefly("Lat");
    expect(previews()).toHaveLength(1);

    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));
    await vi.waitFor(() => expect(previews()).toHaveLength(2));
    expect(previews()[1]?.body).toEqual({
      locale: "en",
      message: "patronOverdue",
      drafts: { "patronOverdue.subject": "Lat" },
    });
  });

  it("draws a preview holding markup as its characters", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    api.on("/api/mail-texts/preview", {
      body: { subject: "Late", body: "<b>x</b>" },
    });
    const { container } = await openOverdueOnAFakeClock();
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));

    const pane = screen.getByRole("region", { name: "Preview" });
    await vi.waitFor(() =>
      expect(within(pane).getByText(/<b>x<\/b>/)).toBeInTheDocument(),
    );
    expect(container.querySelector("pre b")).toBeNull();
  });

  it("speaks German to an admin reading in German", async () => {
    renderWithProviders(<MailTextsSettingsPage />, { locale: Locale.de });

    expect(
      await screen.findByText("Mitgelieferter Text geändert"),
    ).toBeInTheDocument();
  });

  it("draws the notice of a payment by another person under Patrons, each sentence labelled by its role", async () => {
    api.on(
      "/api/mail-texts",
      {
        body: {
          ...LISTING,
          messages: [
            {
              name: "paidForYou",
              channels: ["mail"],
              security: false,
              shared: [],
              keys: ["body", "bodyNamed", "record"].map((role) => ({
                key: `paidForYou.${role}`,
                placeholders: [],
                required: [],
                texts: shipped(role),
              })),
            },
          ],
        },
      },
      "GET",
    );
    renderWithProviders(<MailTextsSettingsPage />);
    const patrons = (
      await screen.findByRole("heading", { name: "Patrons" })
    ).closest("section") as HTMLElement;
    fireEvent.click(
      within(patrons).getByRole("button", {
        name: "Edit Paid by another person",
      }),
    );

    expect(screen.getByLabelText("Body")).toHaveValue("body");
    expect(screen.getByLabelText("Body naming the payer")).toHaveValue(
      "bodyNamed",
    );
    expect(screen.getByLabelText("Where it is recorded")).toHaveValue("record");
  });

  it("leaves the patron messages off outside library mode and keeps the address check", async () => {
    features(false);
    renderWithProviders(<MailTextsSettingsPage />);

    expect(await screen.findByText("Address check")).toBeInTheDocument();
    expect(screen.queryByText("Overdue books")).not.toBeInTheDocument();
  });

  it("tells a member the page is an admin's and draws no editor", async () => {
    api.on(
      "/api/mail-texts",
      { status: 403, body: { detail: "Admin only" } },
      "GET",
    );
    renderWithProviders(<MailTextsSettingsPage />);

    expect(
      await screen.findByText("Only an admin can change these."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Edit / }),
    ).not.toBeInTheDocument();
  });
});
