/** Tests for src/pages/PatronOpenAthensPage/hooks.ts: a signed in patron is sent on to OpenAthens once, and a refusal is worded. */

import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useOpenAthensHandoff } from "../../../src/pages/PatronOpenAthensPage/hooks";
import { mockApi, renderHookWithProviders, type MockApi } from "../../utils";

const SESSION = "/api/patron/openathens/session";
const INITIATOR = "https://login.openathens.net/saml/2/sso/initiate?t=abc";

let api: MockApi;

beforeEach(() => {
  api = mockApi().on(
    SESSION,
    { body: { session_initiator_url: INITIATOR } },
    "POST",
  );
});

function sessionPosts() {
  return api.calls.filter(
    (call) => call.url.includes(SESSION) && call.method === "POST",
  );
}

/** The hook under props the test changes between renders. */
function handoff(initial: { returnData: string | null; signedIn: boolean }) {
  const props = { ...initial };
  const go = vi.fn<(address: string) => void>();
  const rendered = renderHookWithProviders(() =>
    useOpenAthensHandoff(props.returnData, props.signedIn, go),
  );
  return {
    ...rendered,
    go,
    set(next: Partial<typeof props>) {
      Object.assign(props, next);
      rendered.rerender();
    },
  };
}

describe("useOpenAthensHandoff", () => {
  it("posts OpenAthens' returnData unaltered and goes where the server answers", async () => {
    const { go } = handoff({ returnData: "opaque+packet/=", signedIn: true });

    await waitFor(() => expect(go).toHaveBeenCalledWith(INITIATOR));
    expect(sessionPosts().map((call) => call.body)).toEqual([
      { return_data: "opaque+packet/=" },
    ]);
  });

  it("asks nothing while the patron is signed out", () => {
    const { set, go } = handoff({ returnData: "packet", signedIn: false });
    set({ returnData: "packet" });

    expect(sessionPosts()).toEqual([]);
    expect(go).not.toHaveBeenCalled();
  });

  it("asks nothing without a returnData", () => {
    handoff({ returnData: null, signedIn: true });

    expect(sessionPosts()).toEqual([]);
  });

  it("asks once however often the page draws again", async () => {
    const { set, go } = handoff({ returnData: "packet", signedIn: true });
    await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
    set({ signedIn: true });
    set({ signedIn: true });

    expect(sessionPosts()).toHaveLength(1);
  });

  it("asks again after the patron signs out and in again", async () => {
    api.on(SESSION, { status: 502, body: { detail: "Not sent." } }, "POST");
    const { set, result } = handoff({ returnData: "packet", signedIn: true });
    await waitFor(() => expect(result.current.refusal).toBe("notSent"));

    set({ signedIn: false });
    set({ signedIn: true });

    await waitFor(() => expect(sessionPosts()).toHaveLength(2));
  });

  it.each([
    [403, "expired", "Your library card has expired."],
    [404, "notOffered", "Not found."],
    [502, "notSent", "OpenAthens did not answer."],
    [500, "notSent", "Internal error."],
  ])("reads a %i as %s", async (status, refusal, detail) => {
    api.on(SESSION, { status, body: { detail } }, "POST");
    const { result, go } = handoff({ returnData: "packet", signedIn: true });

    await waitFor(() => expect(result.current.refusal).toBe(refusal));
    expect(result.current.isSending).toBe(false);
    expect(go).not.toHaveBeenCalled();
  });

  it("says it is sending from the ask until the browser has gone", async () => {
    const { result, go } = handoff({ returnData: "packet", signedIn: true });

    await waitFor(() => expect(go).toHaveBeenCalled());
    expect(result.current).toEqual({ isSending: true, refusal: null });
  });
});
