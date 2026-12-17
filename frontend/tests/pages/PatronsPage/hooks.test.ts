/** Tests for src/pages/PatronsPage/hooks.ts: the register writes. */

import { act, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  getListFillableQueryKey,
  getListQueueQueryKey,
} from "../../../src/api/generated/endpoints/holds/holds";
import {
  getGetPatronRecordQueryKey,
  getPlanCardsQueryKey,
} from "../../../src/api/generated/endpoints/patrons/patrons";
import { getCountPickupsQueryKey } from "../../../src/api/generated/endpoints/pickups/pickups";
import {
  useDueDateEdit,
  usePatronNotes,
  usePatronWrites,
  usePlaceHold,
} from "../../../src/pages/PatronsPage/hooks";
import { makePatron } from "../../factories";
import { mockApi, renderHookWithProviders } from "../../utils";

/**
 * A cached card plan placed a patron's name and number as they were, so a
 * write that changes either leaves it showing an old barcode until it ages out.
 */
describe("the writes that change what a card prints", () => {
  const patron = makePatron({ id: 7 });

  function withACachedPlan() {
    const rendered = renderHookWithProviders(() => usePatronWrites());
    const planKey = getPlanCardsQueryKey({
      patron_ids: [patron.id],
      stock: "ID-1, A4",
    });
    // Kept past the test client's zero gcTime, as a dialog's observer keeps it.
    rendered.queryClient.setQueryDefaults(planKey, { gcTime: Infinity });
    rendered.queryClient.setQueryData(planKey, { pages: 1 });
    return { ...rendered, planKey };
  }

  it("drops the cached card plans when a patron is edited", async () => {
    mockApi().on(`/api/patrons/${patron.id}`, { body: patron }, "PATCH");
    const { result, queryClient, planKey } = withACachedPlan();

    act(() =>
      result.current.update(
        patron,
        { card_number: patron.card_number, surname: "Roe", given_names: "Pat" },
        () => {},
      ),
    );

    await waitFor(() =>
      expect(queryClient.getQueryState(planKey)?.isInvalidated).toBe(true),
    );
  });

  it("drops the cached card plans when a card is replaced", async () => {
    const replaced = { ...patron, card_number: "000000018" };
    mockApi().on(`/api/patrons/${patron.id}/card`, { body: replaced }, "POST");
    const { result, queryClient, planKey } = withACachedPlan();
    let answered: unknown = null;

    act(() =>
      result.current.replaceCard(patron, (record) => {
        answered = record;
      }),
    );

    await waitFor(() => expect(answered).toEqual(replaced));
    expect(queryClient.getQueryState(planKey)?.isInvalidated).toBe(true);
  });
});

/**
 * The record is where notes are read, so a note written and not dropped from
 * it would leave the desk reading the record as it was before the note.
 */
describe("the staff notes' writes", () => {
  it("drops the patron's record once a note is added", async () => {
    mockApi().on(
      "/api/patron-records/7/notes",
      {
        body: {
          id: 1,
          body: "Moved.",
          written_by: "desk",
          written_at: "2026-11-20T10:00:00Z",
        },
      },
      "POST",
    );
    const { result, queryClient } = renderHookWithProviders(() =>
      usePatronNotes(7),
    );
    const recordKey = getGetPatronRecordQueryKey(7);
    queryClient.setQueryDefaults(recordKey, { gcTime: Infinity });
    queryClient.setQueryData(recordKey, { id: 7 });
    let done = false;

    act(() =>
      result.current.add("Moved.", () => {
        done = true;
      }),
    );

    await waitFor(() => expect(done).toBe(true));
    expect(queryClient.getQueryState(recordKey)?.isInvalidated).toBe(true);
  });
});

/**
 * A place either joins a queue or puts a copy aside, and the record cannot
 * know which before the answer, so every read either moves is asked again.
 */
describe("a placed hold", () => {
  it("drops the title's queue, the To fill list and the Desk count", async () => {
    mockApi().on(
      "/api/holds",
      { status: 201, body: { outcome: "pickup", pickup_id: 4 } },
      "POST",
    );
    const { result, queryClient } = renderHookWithProviders(() =>
      usePlaceHold(7),
    );
    const keys = [
      getListQueueQueryKey({ book_id: 2 }),
      getListFillableQueryKey(),
      getCountPickupsQueryKey(),
    ];
    for (const key of keys) {
      queryClient.setQueryDefaults(key, { gcTime: Infinity });
      queryClient.setQueryData(key, []);
    }

    act(() => result.current.place(2));

    await waitFor(() =>
      expect(
        keys.map((key) => queryClient.getQueryState(key)?.isInvalidated),
      ).toEqual([true, true, true]),
    );
  });
});

/**
 * A due date edit names the loan in flight, so the record can disable that
 * loan's Save while it is sent, and sends nothing for a day that is no day.
 */
describe("a due date edit from the record", () => {
  it("names the loan whose edit is in flight until the answer comes", async () => {
    let answer: ((stub: { body: unknown }) => void) | undefined;
    const api = mockApi().on(
      "/api/loans/3/due",
      () => new Promise((resolve) => (answer = resolve)),
      "PUT",
    );
    const { result } = renderHookWithProviders(() => useDueDateEdit(7));
    expect(result.current.editingId).toBeNull();

    act(() => result.current.edit(3, "2026-12-10", () => {}));

    await waitFor(() => expect(result.current.editingId).toBe(3));
    await waitFor(() => expect(api.lastCall("/api/loans/3/due")).toBeDefined());
    act(() => answer?.({ body: { id: 3, book_id: 11 } }));
    await waitFor(() => expect(result.current.editingId).toBeNull());
  });

  it("sends nothing for a day that is no date", () => {
    const api = mockApi();
    const { result } = renderHookWithProviders(() => useDueDateEdit(7));

    act(() => result.current.edit(3, "", () => {}));

    expect(api.calls).toEqual([]);
    expect(result.current.editingId).toBeNull();
  });
});
