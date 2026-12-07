/**
 * Tests for src/pages/VisitPage/components/AskByCard.tsx: a title asked for at
 * a Lectern by a typed card number (Q131), one thanks for every number sent,
 * and a mistyped issued card refused before the server (Q290).
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import AskByCard from "../../../../src/pages/VisitPage/components/AskByCard";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const REQUESTS = "/api/visit/requests";
/** An issued card, and the same with its check digit one off. */
const CARD = "41234567895";
const MISTYPED = "41234567896";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  api.on(REQUESTS, { status: 202 }, "POST");
});

async function typeAndSend(card: string) {
  const user = userEvent.setup();
  renderWithProviders(<AskByCard bookId={9} />);
  await user.click(screen.getByRole("button", { name: "Ask for this title" }));
  await user.type(screen.getByLabelText("Library card number"), card);
  await user.click(screen.getByRole("button", { name: "Send" }));
}

describe("AskByCard", () => {
  it("is one button until a visitor asks", () => {
    renderWithProviders(<AskByCard bookId={9} />);

    expect(screen.queryByLabelText("Library card number")).toBeNull();
  });

  it("sends the title and the number typed, thanks the visitor and clears the number", async () => {
    await typeAndSend(CARD);

    expect(
      await screen.findByText(
        "Thank you. The card's holder hears by mail what became of the request.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(REQUESTS, "POST")?.body).toEqual({
      book_id: 9,
      card_number: CARD,
    });
    expect(screen.getByLabelText("Library card number")).toHaveValue("");
  });

  it("refuses a mistyped issued card without sending it and keeps it to correct", async () => {
    await typeAndSend(MISTYPED);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That is not a library card number. Please check it.",
    );
    expect(api.lastCall(REQUESTS, "POST")).toBeUndefined();
    expect(screen.getByLabelText("Library card number")).toHaveValue(MISTYPED);
  });

  it("sends a legacy number as typed", async () => {
    await typeAndSend("C1");

    expect(api.lastCall(REQUESTS, "POST")?.body).toEqual({
      book_id: 9,
      card_number: "C1",
    });
  });

  it("sends nothing for an empty number", async () => {
    await typeAndSend(" ");

    expect(api.lastCall(REQUESTS, "POST")).toBeUndefined();
  });

  it("sends the visitor to the desk past a count", async () => {
    api.on(REQUESTS, { status: 429, body: { detail: "Too many" } }, "POST");

    await typeAndSend(CARD);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This Lectern takes no more requests just now. Please ask at the desk.",
    );
  });
});
