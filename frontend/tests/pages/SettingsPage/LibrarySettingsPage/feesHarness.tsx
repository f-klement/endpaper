/**
 * The fees card over the mock server, for the fees section and grid tests:
 * the real `useFees`, enabled, so every write crosses the generated client.
 */

import type {
  FeeRuleOut,
  FeeSettingsOut,
  PatronCategoryOut,
} from "../../../../src/api/generated/model";
import { FeePer } from "../../../../src/api/generated/model";
import FeesSection from "../../../../src/pages/SettingsPage/LibrarySettingsPage/components/FeesSection";
import { useFees } from "../../../../src/pages/SettingsPage/LibrarySettingsPage/hooks";
import { makeCollection } from "../../../factories";
import type { MockApi } from "../../../utils";

export function Fees() {
  return <FeesSection fees={useFees(true)} />;
}

export const EUR_SETTINGS: FeeSettingsOut = {
  enabled: true,
  in_force: true,
  currency: "EUR",
  currency_exponent: 2,
  block_at_minor: null,
  lost_replacement_minor: null,
  lost_processing_minor: null,
  lost_after_days: null,
};

export function category(
  id: number,
  name: string,
  patronCount = 0,
): PatronCategoryOut {
  return {
    id,
    name,
    patron_count: patronCount,
    created_at: "2026-11-01T00:00:00Z",
    retired_at: null,
  };
}

export function feeRule(
  categoryId: number | null,
  collectionId: number | null,
  amountMinor: number | null = 10,
): FeeRuleOut {
  return {
    id: 100 + (categoryId ?? 0) * 10 + (collectionId ?? 0),
    category_id: categoryId,
    collection_id: collectionId,
    amount_minor: amountMinor,
    per: amountMinor === null ? null : FeePer.day,
    grace_days: amountMinor === null ? null : 0,
    cap_minor: null,
    skip_closed_days: amountMinor === null ? null : false,
    created_at: "2026-11-01T00:00:00Z",
    superseded_at: null,
  };
}

/** The four reads the card makes, answered with what a test names. */
export function stubFees(
  api: MockApi,
  {
    settings = EUR_SETTINGS,
    categories = [] as PatronCategoryOut[],
    rules = [] as FeeRuleOut[],
    collections = [makeCollection({ id: 2, name: "Reference" })],
  } = {},
): void {
  api.on("/api/fees/settings", { body: settings }, "GET");
  api.on("/api/fees/categories", { body: categories }, "GET");
  api.on("/api/fees/rules", { body: rules }, "GET");
  api.on("/api/collections", { body: collections }, "GET");
}
