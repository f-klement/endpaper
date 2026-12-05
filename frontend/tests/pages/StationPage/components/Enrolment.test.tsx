/** Tests for src/pages/StationPage/components/Enrolment.tsx. */

import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { UserOut } from "../../../../src/api/generated/model";
import Enrolment from "../../../../src/pages/StationPage/components/Enrolment";
import { makeUser } from "../../../factories";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../utils";

let api: MockApi;
const REAL_HASH = window.location.hash;

beforeEach(() => {
  api = mockApi();
  vi.spyOn(window.history, "replaceState").mockImplementation(() => {});
});

afterEach(() => {
  window.location.hash = REAL_HASH;
});

function enrolWith(hash: string) {
  window.location.hash = hash;
  return renderWithProviders(
    <Enrolment onSignIn={vi.fn<(user: UserOut, token: string) => void>()} />,
    {
      route: "/enrol",
    },
  );
}

function refuseWith(status: number, detail: unknown) {
  api.on("/api/stations/redeem", { status, body: { detail } }, "POST");
}

describe("Enrolment", () => {
  it("says the address carries no code when it carries none", () => {
    enrolWith("");
    expect(screen.getByText(/carries no code/)).toBeInTheDocument();
    expect(api.calls).toEqual([]);
  });

  it("shows that it is joining while the code is being spent", () => {
    api.on("/api/stations/redeem", heldOpen().respond, "POST");
    enrolWith("#s3cret");
    expect(
      screen.getByLabelText("Joining this device as a scanning station"),
    ).toBeInTheDocument();
  });

  it("says a refused code does not join a station", async () => {
    refuseWith(403, "no");
    enrolWith("#s3cret");
    expect(
      await screen.findByText(/This code does not join a station/),
    ).toBeInTheDocument();
  });

  it("blames plain HTTP for a 409 that names no other reason", async () => {
    refuseWith(409, "https");
    enrolWith("#s3cret");
    expect(await screen.findByText(/over HTTPS/)).toBeInTheDocument();
  });

  it("blames proxy sign in, not HTTPS, when the server says so", async () => {
    refuseWith(409, { message: "proxy", code: "station_under_proxy" });
    enrolWith("#s3cret");
    expect(
      await screen.findByText(/proxy signs people in/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/over HTTPS/)).toBeNull();
  });

  it("leaves the enrolment address once joined", async () => {
    api.on(
      "/api/stations/redeem",
      {
        body: {
          access_token: "t",
          token_type: "bearer",
          user: makeUser(),
          label: "Shelf",
        },
      },
      "POST",
    );
    const { path } = enrolWith("#s3cret");
    await waitFor(() => expect(path()).toBe("/"));
  });
});
