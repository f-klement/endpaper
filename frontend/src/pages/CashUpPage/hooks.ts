import { keepPreviousData } from "@tanstack/react-query";

import { useReadCashUp } from "../../api/generated/endpoints/statistics/statistics";
import type { StatisticsCashUpOut } from "../../api/generated/model";

export interface UseCashUpResult {
  cashUp: StatisticsCashUpOut | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
}

/**
 * One day's cash up, or today's in the library's zone while no day is chosen:
 * the server knows the zone, so it picks today. The last day stays up while
 * the next loads.
 */
export function useCashUp(day: string): UseCashUpResult {
  const query = useReadCashUp(day ? { day } : undefined, {
    query: { placeholderData: keepPreviousData },
  });
  return {
    cashUp: query.data,
    isLoading: query.isPending,
    error: query.error,
    refetch: () => void query.refetch(),
  };
}
