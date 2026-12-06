/** Tests for src/pages/LibraryStatisticsPage/components/DoorCounter.tsx: the door counter's token. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";

import {
  Locale,
  type StatisticsCounterIssuedOut,
  type StatisticsCounterOut,
} from "../../../../src/api/generated/model";
import DoorCounter from "../../../../src/pages/LibraryStatisticsPage/components/DoorCounter";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const COUNTER = "/api/statistics/visits/counter";
const TOKEN = "counter-token-seen-once";

const NONE: StatisticsCounterOut = { issued: false };
const IN_FORCE: StatisticsCounterOut = {
  issued: true,
  issued_at: "2026-11-02T09:00:00Z",
  ends_at: "2027-11-02T09:00:00Z",
};
const ISSUED: StatisticsCounterIssuedOut = { token: TOKEN, counter: IN_FORCE };

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  api.on(COUNTER, { body: NONE }, "GET");
  api.on(COUNTER, { body: ISSUED }, "POST");
  api.on(COUNTER, { body: NONE }, "DELETE");
});

async function open(locale: Locale = Locale.en) {
  const user = userEvent.setup();
  const rendered = renderWithProviders(<DoorCounter />, { locale });
  const label =
    locale === Locale.de ? "Türzähler einrichten" : "Set up a door counter";
  await user.click(screen.getByRole("button", { name: label }));
  return { user, queryClient: rendered.queryClient };
}

/** All the page could keep once a panel closed, as one string to search. */
function whatIsKept(queryClient: QueryClient): string {
  const queries = queryClient
    .getQueryCache()
    .getAll()
    .map((query) => query.state.data);
  const mutations = queryClient
    .getMutationCache()
    .getAll()
    .map((mutation) => mutation.state.data);
  const stored = [localStorage, sessionStorage].flatMap((storage) =>
    Object.keys(storage).map((key) => storage.getItem(key)),
  );
  return JSON.stringify([queries, mutations, stored]);
}

describe("DoorCounter", () => {
  it("asks for nothing until the panel is opened", async () => {
    renderWithProviders(<DoorCounter />);
    await screen.findByRole("button", { name: "Set up a door counter" });
    expect(api.lastCall(COUNTER)).toBeUndefined();
  });

  it("says no token is in force where none was issued", async () => {
    await open();
    expect(await screen.findByRole("status")).toHaveTextContent(
      "No token for a door counter is in force.",
    );
  });

  it("offers to reissue and end a token in force, and never shows it", async () => {
    api.on(COUNTER, { body: IN_FORCE }, "GET");
    await open();
    expect(
      await screen.findByRole("button", { name: "Issue a new token" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "End the token" })).toBeVisible();
    expect(screen.queryByText("Token")).toBeNull();
  });

  it("shows a token just issued once, with the address the counter posts to", async () => {
    const { user } = await open();
    await user.click(
      await screen.findByRole("button", { name: "Issue a token" }),
    );
    expect(await screen.findByText(TOKEN)).toBeInTheDocument();
    const address = `${window.location.origin}/api/statistics/visits/import`;
    expect(screen.getByText(address)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "it is shown only this once",
    );
  });

  it("forgets a token issued once the panel closes, keeping it in no cache and no storage", async () => {
    const { user, queryClient } = await open();
    await user.click(
      await screen.findByRole("button", { name: "Issue a token" }),
    );
    await screen.findByText(TOKEN);
    await user.click(screen.getByRole("button", { name: "Close" }));
    await user.click(
      screen.getByRole("button", { name: "Set up a door counter" }),
    );
    await screen.findByRole("status");
    expect(screen.queryByText(TOKEN)).toBeNull();
    expect(whatIsKept(queryClient)).not.toContain(TOKEN);
  });

  it("ends the token and takes it off the screen", async () => {
    const { user } = await open();
    await user.click(
      await screen.findByRole("button", { name: "Issue a token" }),
    );
    await screen.findByText(TOKEN);
    await user.click(screen.getByRole("button", { name: "End the token" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "No token for a door counter is in force.",
    );
    expect(screen.queryByText(TOKEN)).toBeNull();
    expect(api.lastCall(COUNTER, "DELETE")).toBeDefined();
  });

  it("names the refusal of a token under a proxy", async () => {
    api.on(
      COUNTER,
      {
        status: 409,
        body: {
          detail: {
            message:
              "A door counter cannot post where a proxy signs people in.",
            code: "counter_under_proxy",
          },
        },
      },
      "POST",
    );
    const { user } = await open(Locale.de);
    await user.click(
      await screen.findByRole("button", { name: "Token ausgeben" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Ein Türzähler kann nicht senden, wo ein Proxy die Anmeldung übernimmt.",
    );
  });

  it("says in German that no token is in force", async () => {
    await open(Locale.de);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Kein Token für einen Türzähler ist gültig.",
    );
  });
});
