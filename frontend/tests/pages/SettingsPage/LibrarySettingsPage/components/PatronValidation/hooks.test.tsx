/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/components/PatronValidation/hooks.ts:
 * what the switch writes and where a new caller's secret is kept.
 */

import { act, waitFor } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { usePatronValidation } from "../../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/PatronValidation/hooks";
import {
  mockApi,
  renderHookWithProviders,
  type MockApi,
} from "../../../../../utils";

const DOOR = /\/api\/patron-validation$/;
const CALLERS = "/api/patron-validation/callers";
const SECRET = "s3cr3t-0f-the-pr0xy";
const ADDED = {
  id: 5,
  name: "Branch proxy",
  created_at: "2026-12-01T09:00:00Z",
  last_asked_at: null,
  secret: SECRET,
};

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  api.on(
    DOOR,
    { body: { enabled: false, sip2_enabled: true, callers: [] } },
    "GET",
  );
});

async function loaded() {
  const rendered = renderHookWithProviders(() => usePatronValidation());
  await waitFor(() => expect(rendered.result.current.validation).toBeDefined());
  return rendered;
}

/** How many times the switch and the list were read. */
function reads(): number {
  return api.calls.filter(
    (call) => DOOR.test(call.url) && call.method === "GET",
  ).length;
}

it("sends the door's switch alone, leaving SIP2's as the server holds it", async () => {
  api.on(
    DOOR,
    { body: { enabled: true, sip2_enabled: true, callers: [] } },
    "PUT",
  );
  const { result } = await loaded();

  act(() => result.current.setEnabled(true));

  await waitFor(() =>
    expect(api.lastCall(DOOR, "PUT")?.body).toEqual({ enabled: true }),
  );
});

it("never puts a new caller's secret in the query cache", async () => {
  api.on(CALLERS, { status: 201, body: ADDED }, "POST");
  const { result, queryClient } = await loaded();
  // Every value any entry held, the list's included: the reread that follows
  // an add would overwrite a written secret before a look at the end saw it.
  const held: string[] = [];
  const stop = queryClient
    .getQueryCache()
    .subscribe((event) =>
      held.push(JSON.stringify(event.query.state.data ?? null)),
    );

  act(() => result.current.addCaller("Branch proxy", () => undefined));

  await waitFor(() => expect(result.current.added?.secret).toBe(SECRET));
  stop();
  expect(held.filter((data) => data.includes(SECRET))).toEqual([]);
});

it("reads the list again once a caller is added", async () => {
  api.on(CALLERS, { status: 201, body: ADDED }, "POST");
  const { result } = await loaded();
  const before = reads();

  act(() => result.current.addCaller("Branch proxy", () => undefined));

  await waitFor(() => expect(reads()).toBe(before + 1));
});

it("forgets the add's answer once the section is gone", async () => {
  api.on(CALLERS, { status: 201, body: ADDED }, "POST");
  const { result, queryClient, unmount } = await loaded();
  act(() => result.current.addCaller("Branch proxy", () => undefined));
  await waitFor(() => expect(result.current.added).toBeDefined());

  unmount();

  await waitFor(() =>
    expect(queryClient.getMutationCache().getAll()).toEqual([]),
  );
});

it("puts the secret away when its caller is withdrawn", async () => {
  api.on(CALLERS, { status: 201, body: ADDED }, "POST");
  api.on(`${CALLERS}/5`, { status: 204, body: null }, "DELETE");
  const { result } = await loaded();
  act(() => result.current.addCaller("Branch proxy", () => undefined));
  await waitFor(() => expect(result.current.added).toBeDefined());

  act(() => result.current.removeCaller(5));

  await waitFor(() => expect(result.current.added).toBeUndefined());
});

it("takes the secret out of the mutation cache once it is done with", async () => {
  api.on(CALLERS, { status: 201, body: ADDED }, "POST");
  const { result, queryClient } = await loaded();
  act(() => result.current.addCaller("Branch proxy", () => undefined));
  await waitFor(() => expect(result.current.added).toBeDefined());

  act(() => result.current.dismiss());

  await waitFor(() =>
    expect(
      JSON.stringify(
        queryClient
          .getMutationCache()
          .getAll()
          .map((mutation) => mutation.state.data ?? null),
      ),
    ).not.toContain(SECRET),
  );
});
