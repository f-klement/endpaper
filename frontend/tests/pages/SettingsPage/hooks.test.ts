/** Tests for src/pages/SettingsPage/hooks.ts: the admin settings record. */

import { act, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { getPlanCardsQueryKey } from "../../../src/api/generated/endpoints/patrons/patrons";
import { useSettings } from "../../../src/pages/SettingsPage/hooks";
import { mockApi, renderHookWithProviders } from "../../utils";

/**
 * The valid until switch is on this record, and turning it on can make a card
 * that fitted too wide, so a plan cached before the save would place it.
 */
describe("saving the settings", () => {
  it("drops the cached card plans", async () => {
    mockApi()
      .on("/api/settings", { body: {} }, "GET")
      .on("/api/settings", { body: { card_shows_valid_until: true } }, "PUT")
      .on("/api/settings/features", { body: {} }, "GET");
    const { result, queryClient } = renderHookWithProviders(() =>
      useSettings(),
    );
    const planKey = getPlanCardsQueryKey({
      patron_ids: [7],
      stock: "ID-1, A4",
    });
    // Kept past the test client's zero gcTime, as a dialog's observer keeps it.
    queryClient.setQueryDefaults(planKey, { gcTime: Infinity });
    queryClient.setQueryData(planKey, { pages: 1 });

    act(() => result.current.save({ card_shows_valid_until: true }));

    await waitFor(() => expect(result.current.hasSaved).toBe(true));
    expect(queryClient.getQueryState(planKey)?.isInvalidated).toBe(true);
  });
});
