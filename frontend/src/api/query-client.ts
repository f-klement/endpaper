import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "./mutator";

/** Statuses where retrying cannot help: the request itself is the problem. */
const NON_RETRYABLE = new Set([400, 401, 403, 404, 409, 413, 422]);

const MAX_RETRIES = 2;

/**
 * Whether a failed query is asked again: the default every query gets.
 *
 * **A 429 is retried.** The rations in `ratelimit.py` are rolling windows
 * that do not count a refused attempt, and `Retry-After` can be a second or
 * two, so a retry can land; the public catalogue and the heading suggestions
 * recover from a burst that way. Exported for a query that wants a 429 shown
 * at once instead, which composes it rather than restating the rest.
 */
export function retryQuery(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && NON_RETRYABLE.has(error.status)) {
    // Retrying a 404 just makes the user wait longer to be told the
    // same thing, and retrying a 401 fights the redirect to login.
    return false;
  }
  return failureCount < MAX_RETRIES;
}

/**
 * The shared cache and its defaults.
 *
 * Built by a factory rather than exported as a singleton so each test gets a
 * clean cache. A module-level client would carry one test's data into the
 * next and make failures depend on ordering.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // A bookshelf changes slowly. Half a minute of staleness saves
        // a refetch every time someone navigates back to the grid.
        staleTime: 30_000,
        retry: retryQuery,
        refetchOnWindowFocus: false,
      },
      mutations: {
        // Never retry a mutation: a request that may already have created a
        // book should not be sent again on its own.
        retry: false,
      },
    },
  });
}
