/** Tests for src/pages/CollectionsPage. */

import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CollectionsPage from "../../../src/pages/CollectionsPage";
import { makeCollection, resetIds } from "../../factories";
import {
  expectRequest,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";
import { answersOf } from "../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../property";
import { forget, overSchema } from "../../schemaPage";

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
});

describe("CollectionsPage", () => {
  it("lists the collections with what the reader can see", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ name: "Ebooks", book_count: 12 })],
    });
    renderWithProviders(<CollectionsPage isAdmin={false} />);

    expect(await screen.findByText("Ebooks")).toBeInTheDocument();
    expect(screen.getByText("12 books")).toBeInTheDocument();
  });

  it("says when there are none", async () => {
    api.on("/api/collections", { body: [] });
    renderWithProviders(<CollectionsPage isAdmin={false} />);

    expect(await screen.findByText("No collections yet")).toBeInTheDocument();
  });

  it("creates one from the name typed in", async () => {
    api.on("/api/collections", { body: [] });
    api.on("/api/collections", { body: makeCollection() }, "POST");
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("No collections yet");

    await userEvent.type(screen.getByLabelText("Name"), "Sold");
    await userEvent.click(
      screen.getByRole("button", { name: "Add collection" }),
    );

    expect(expectRequest(api, "/api/collections", "POST").body).toEqual({
      name: "Sold",
    });
  });

  it("holds the add button and says so while the new collection is sent", async () => {
    let release: (() => void) | undefined;
    api.on("/api/collections", { body: [] });
    api.on(
      "/api/collections",
      () =>
        new Promise<{ body: unknown }>((resolve) => {
          release = () => resolve({ body: makeCollection() });
        }),
      "POST",
    );
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("No collections yet");

    await userEvent.type(screen.getByLabelText("Name"), "Sold");
    await userEvent.click(
      screen.getByRole("button", { name: "Add collection" }),
    );

    const adding = await screen.findByRole("button", { name: "Adding..." });
    expect(adding).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "Lent");
    expect(adding).toBeDisabled();

    release?.();
    expect(
      await screen.findByRole("button", { name: "Add collection" }),
    ).toBeInTheDocument();
  });

  it("refuses to send a name of only spaces", async () => {
    api.on("/api/collections", { body: [] });
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("No collections yet");

    await userEvent.type(screen.getByLabelText("Name"), "   ");

    expect(
      screen.getByRole("button", { name: "Add collection" }),
    ).toBeDisabled();
  });

  it("sends nothing for a name of only spaces submitted without the button", async () => {
    // The button refuses it above; the form refuses it as well, for a submit
    // that does not go through the button.
    api.on("/api/collections", { body: [] });
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("No collections yet");
    const box = screen.getByLabelText("Name");
    fireEvent.change(box, { target: { value: "   " } });

    // A fake clock advanced past the would be write, rather than a real turn
    // waited out: it opens with that turn and then runs any timer the submit
    // schedules, such as the query cache's notify batch.
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      await act(async () => {
        fireEvent.submit(box.closest("form")!);
        await vi.advanceTimersByTimeAsync(50);
      });
    } finally {
      vi.useRealTimers();
    }

    expect(api.lastCall("/api/collections", "POST")).toBeUndefined();
  });

  it("surfaces a name that is already taken", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ name: "Ebooks" })],
    });
    api.on(
      "/api/collections",
      {
        status: 409,
        body: { detail: "A collection with that name already exists." },
      },
      "POST",
    );
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Ebooks");

    await userEvent.type(screen.getByLabelText("Name"), "ebooks");
    await userEvent.click(
      screen.getByRole("button", { name: "Add collection" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A collection with that name already exists.",
    );
  });

  it("renames one", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Ebooks" })],
    });
    api.on(/\/api\/collections\/7$/, { body: makeCollection() }, "PATCH");
    vi.spyOn(window, "prompt").mockReturnValue("Digital");
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Ebooks");

    await userEvent.click(screen.getByRole("button", { name: "Rename" }));

    expect(expectRequest(api, "/api/collections/7", "PATCH").body).toEqual({
      name: "Digital",
    });
  });

  it("lets a member set one's call number prefix", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Reference" })],
    });
    api.on(
      /\/api\/collections\/7\/prefix$/,
      { body: makeCollection({ id: 7, call_number_prefix: "REF" }) },
      "PUT",
    );
    vi.spyOn(window, "prompt").mockReturnValue("REF");
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Reference");

    await userEvent.click(
      screen.getByRole("button", { name: "Call number prefix" }),
    );

    const sent = expectRequest(api, "/api/collections/7/prefix", "PUT");
    expect(sent.body).toEqual({ call_number_prefix: "REF" });
  });

  it("lets an admin mark one not for loan", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Reference" })],
    });
    api.on(
      /\/api\/collections\/7\/access$/,
      { body: makeCollection({ id: 7, access: "reserved" }) },
      "PUT",
    );
    renderWithProviders(<CollectionsPage isAdmin={true} />);
    await screen.findByText("Reference");

    await userEvent.click(
      screen.getByRole("button", { name: "Mark not for loan" }),
    );

    const sent = expectRequest(api, "/api/collections/7/access", "PUT");
    expect(sent.body).toEqual({ access: "reserved" });
  });

  it("offers a member no mark to set", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Reference" })],
    });
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Reference");

    expect(
      screen.queryByRole("button", { name: "Mark not for loan" }),
    ).not.toBeInTheDocument();
  });

  it("deletes one only after the confirmation names the count", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Ebooks", book_count: 214 })],
    });
    api.on(/\/api\/collections\/7$/, { status: 204 }, "DELETE");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Ebooks");

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(confirm.mock.calls[0]?.[0]).toContain("214");
    expect(api.lastCall("/api/collections/7", "DELETE")).toBeDefined();
  });

  it("holds every card's actions while a delete is in flight", async () => {
    let release: (() => void) | undefined;
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Ebooks" })],
    });
    api.on(
      /\/api\/collections\/7$/,
      () =>
        new Promise<{ status: number }>((resolve) => {
          release = () => resolve({ status: 204 });
        }),
      "DELETE",
    );
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Ebooks");

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    await vi.waitFor(() =>
      expect(screen.getByRole("button", { name: "Rename" })).toBeDisabled(),
    );
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();

    release?.();
  });

  it("says when a member is not allowed to delete one", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "Ebooks" })],
    });
    api.on(
      /\/api\/collections\/7$/,
      { status: 403, body: { detail: "Admin only" } },
      "DELETE",
    );
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<CollectionsPage isAdmin={false} />);
    await screen.findByText("Ebooks");

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Admin only");
  });

  // The server's sentence is English; the page words each move refusal from
  // the catalogue by its code, so a German reader reads German. The server's
  // words here differ from the catalogue's so the two cannot be mistaken.
  it("words the refusal to mark a shelf that moves its copies on admins only from the catalogue", async () => {
    api.on("/api/collections", {
      body: [makeCollection({ id: 7, name: "New" })],
    });
    api.on(
      /\/api\/collections\/7\/access$/,
      {
        status: 409,
        body: { detail: { message: "Server words.", code: "moves_on" } },
      },
      "PUT",
    );
    renderWithProviders(<CollectionsPage isAdmin={true} />);
    await screen.findByText("New");

    await userEvent.click(
      screen.getByRole("button", { name: "Mark admins only" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This collection's copies move on by themselves. Stop that move first.",
    );
  });

  it("words the refusal of a rule out of an admins only shelf from the catalogue", async () => {
    api.on("/api/collections", {
      body: [
        makeCollection({ id: 7, name: "Archive" }),
        makeCollection({ id: 8, name: "Fiction" }),
      ],
    });
    api.on(
      /\/api\/collections\/7\/moves$/,
      {
        status: 409,
        body: {
          detail: { message: "Server words.", code: "moves_from_restricted" },
        },
      },
      "PUT",
    );
    renderWithProviders(<CollectionsPage isAdmin={true} />);
    await screen.findByText("Archive");

    await userEvent.click(
      screen.getAllByRole("button", {
        name: "Move copies on by themselves",
      })[0]!,
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Copies cannot move by themselves out of a collection only admins see.",
    );
  });

  it("surfaces a failure to load", async () => {
    api.on("/api/collections", { status: 500, body: { detail: "Nope" } });
    renderWithProviders(<CollectionsPage isAdmin={false} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Nope");
  });
});

/** How many entries a list body holds, or -1 for one that is not a list. */
const entries = (body: unknown) => (Array.isArray(body) ? body.length : -1);

describe("CollectionsPage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do.
  it("is drawn every shape of answer its main request declares", async () => {
    await witness(answersOf("list_collections"), {
      "is an empty list": (answer) => entries(answer.body) === 0,
      "is a list with an entry": (answer) => entries(answer.body) > 0,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.gen(),
        async (answers) => {
          try {
            const rendered = await overSchema(
              <CollectionsPage isAdmin={true} />,
              answers,
            );
            expect(rendered.problems).toEqual([]);
            return rendered;
          } finally {
            forget();
          }
        },
        {
          "showed a value an answer carried": (_, rendered) =>
            rendered.echoed > 0,
        },
      ),
    ).toBe(PROFILE.runs);
  });
});
