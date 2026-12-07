/**
 * Tests for src/pages/VisitPage/hooks.ts: spending a Lectern code, once, and
 * what each refusal reads as, and that a join leaves nothing of whoever was
 * signed in before; and what a refused typed card request reads as.
 */

import { QueryClient } from "@tanstack/react-query";
import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  getToken,
  hasLecternToken,
  setSession,
} from "../../../src/api/mutator";
import { stationPreference } from "../../../src/lib/station";
import { lecternPreference } from "../../../src/lib/visit";
import {
  typedCardFailure,
  useJoinLectern,
} from "../../../src/pages/VisitPage/hooks";
import { makeUser } from "../../factories";
import { mockApi, renderHookWithProviders, type MockApi } from "../../utils";

const REDEEM = "/api/visitor-devices/redeem";

let api: MockApi;
const REAL_HASH = window.location.hash;

beforeEach(() => {
  api = mockApi();
  vi.spyOn(window.history, "replaceState").mockImplementation(() => {});
  window.location.hash = "#s3cret";
});

afterEach(() => {
  window.location.hash = REAL_HASH;
});

function refuseWith(status: number, body: Record<string, unknown>) {
  api.on(REDEEM, { status, body }, "POST");
}

function redeemAs(label: string) {
  api.on(
    REDEEM,
    {
      body: {
        access_token: "t",
        token_type: "bearer",
        label,
        ends_at: "2027-02-01T00:00:00Z",
      },
    },
    "POST",
  );
}

describe("joining a Lectern", () => {
  it("spends the code once and keeps the token and the name", async () => {
    redeemAs("Hall");

    const { result } = renderHookWithProviders(() => useJoinLectern());

    await waitFor(() => expect(result.current.state).toBe("joined"));
    expect(hasLecternToken()).toBe(true);
    expect(lecternPreference.read()).toBe("Hall");
    const redeems = api.calls.filter((call) => call.url.includes(REDEEM));
    expect(redeems.map((call) => call.body)).toEqual([{ secret: "s3cret" }]);
  });

  it("leaves nothing of an admin who was signed in on this browser", async () => {
    redeemAs("Hall");
    setSession("admin", makeUser({ username: "root", is_admin: true }));
    stationPreference.write("Shelf phone");
    // A gcTime that keeps the entry, as the app's does: a test client's 0
    // would drop it unasked and pass without the clear.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    queryClient.setQueryData(["/auth/me"], { username: "root" });

    const { result } = renderHookWithProviders(() => useJoinLectern(), {
      queryClient,
    });

    await waitFor(() => expect(result.current.state).toBe("joined"));
    expect(getToken()).toBeNull();
    expect(localStorage.getItem("user")).toBeNull();
    expect(stationPreference.read()).toBeNull();
    expect(queryClient.getQueryCache().findAll()).toEqual([]);
  });

  it("drops the secret from the address before asking", async () => {
    refuseWith(403, { detail: "no" });

    renderHookWithProviders(() => useJoinLectern());

    await waitFor(() => expect(window.history.replaceState).toHaveBeenCalled());
    const address = vi.mocked(window.history.replaceState).mock.calls[0]?.[2];
    expect(String(address)).not.toContain("s3cret");
  });

  it("reads a refused code as refused, and keeps neither token nor marker", async () => {
    refuseWith(403, { detail: "no" });

    const { result } = renderHookWithProviders(() => useJoinLectern());

    await waitFor(() => expect(result.current.state).toBe("refused"));
    expect(hasLecternToken()).toBe(false);
    expect(lecternPreference.read()).toBeNull();
  });

  it("reads a 409 as the library not being served over HTTPS", async () => {
    refuseWith(409, { detail: "https" });

    const { result } = renderHookWithProviders(() => useJoinLectern());

    await waitFor(() => expect(result.current.state).toBe("notHttps"));
  });

  it("reads a 409 under proxy auth as Lecterns being unavailable there", async () => {
    refuseWith(409, {
      detail: { message: "proxy", code: "station_under_proxy" },
    });

    const { result } = renderHookWithProviders(() => useJoinLectern());

    await waitFor(() => expect(result.current.state).toBe("underProxy"));
  });

  it("asks nothing when the address carries no code", () => {
    window.location.hash = "";

    const { result } = renderHookWithProviders(() => useJoinLectern());

    expect(result.current.state).toBe("noCode");
    expect(api.calls).toEqual([]);
  });
});

describe("typedCardFailure", () => {
  it.each([
    [429, "tooMany"],
    [422, "mistyped"],
    [500, "failed"],
  ] as const)("reads a %i as %s", (status, read) => {
    expect(typedCardFailure(new ApiError("refused", status))).toBe(read);
  });

  it("reads a failure that is no answer as failed", () => {
    expect(typedCardFailure(new TypeError("offline"))).toBe("failed");
  });
});
