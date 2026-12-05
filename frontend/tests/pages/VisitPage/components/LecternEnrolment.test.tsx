/**
 * Tests for src/pages/VisitPage/components/LecternEnrolment.tsx: what a
 * computer shows while a Lectern code is spent, and where each answer leads.
 */

import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { VISIT_ENROL_PATH, VISIT_PATH } from "../../../../src/lib/visit";
import LecternEnrolment from "../../../../src/pages/VisitPage/components/LecternEnrolment";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const REDEEM = "/api/visitor-devices/redeem";
const REAL_HASH = window.location.hash;

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  vi.spyOn(window.history, "replaceState").mockImplementation(() => {});
  window.location.hash = "#s3cret";
});

afterEach(() => {
  window.location.hash = REAL_HASH;
});

function enrol() {
  return renderWithProviders(<LecternEnrolment />, { route: VISIT_ENROL_PATH });
}

describe("the Lectern enrolment screen", () => {
  it("says it is joining while the code is being spent", () => {
    api.on(REDEEM, { body: {} }, "POST");

    enrol();

    expect(
      screen.getByRole("status", {
        name: "Joining this computer as a Lectern",
      }),
    ).toBeInTheDocument();
  });

  it("leaves for the Lectern's screen once the code is accepted", async () => {
    api.on(
      REDEEM,
      {
        body: {
          access_token: "t",
          token_type: "bearer",
          label: "Hall",
          ends_at: "2027-02-01T00:00:00Z",
        },
      },
      "POST",
    );

    const { path } = enrol();

    await vi.waitFor(() => expect(path()).toBe(VISIT_PATH));
  });

  it("says so when the address carries no code", () => {
    window.location.hash = "";

    enrol();

    expect(
      screen.getByText(
        "This address carries no code. Open the address an admin shows you.",
      ),
    ).toBeInTheDocument();
    expect(api.calls).toEqual([]);
  });

  it("says the library needs HTTPS when the server refuses for that", async () => {
    api.on(REDEEM, { status: 409, body: { detail: "https" } }, "POST");

    enrol();

    expect(
      await screen.findByText(
        "A Lectern needs this library to be served over HTTPS.",
      ),
    ).toBeInTheDocument();
  });

  it("says Lecterns are unavailable when a proxy signs people in", async () => {
    api.on(
      REDEEM,
      {
        status: 409,
        body: { detail: { message: "proxy", code: "station_under_proxy" } },
      },
      "POST",
    );

    enrol();

    expect(
      await screen.findByText(
        "Lecterns are not available while a proxy signs people in to this library.",
      ),
    ).toBeInTheDocument();
  });

  it("says the code does not join a Lectern when it is refused", async () => {
    api.on(REDEEM, { status: 403, body: { detail: "no" } }, "POST");

    enrol();

    expect(
      await screen.findByText(
        "This code does not join a Lectern. Ask an admin to show a new one.",
      ),
    ).toBeInTheDocument();
  });
});
