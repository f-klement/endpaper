/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues/AddCatalogueForm.tsx.
 *
 * The form sends an SRU catalogue's fields, offers no Z39.50 while the server
 * refuses every typed one (Q217), words every refusal code in the reader's language, and clears only once the server
 * took the catalogue.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { Locale } from "../../../../../../src/api/generated/model";
import { de } from "../../../../../../src/i18n";
import type { MessageKey } from "../../../../../../src/i18n/en";
import AddCatalogueForm from "../../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues/AddCatalogueForm";
import { propertiesOf } from "../../../../../committedSchema";
import {
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../../../utils";

const LIST = "/api/settings/added-catalogues";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

/** Fill the name, the address and, where it is drawn, the ISBN index. */
async function typeRequired(): Promise<void> {
  await userEvent.type(screen.getByLabelText("Name"), "Regional catalogue");
  await userEvent.type(
    screen.getByLabelText("Address"),
    "https://catalogue.example.org/sru",
  );
  const index = screen.queryByLabelText("ISBN index");
  if (index !== null) await userEvent.type(index, "bath.isbn");
}

/** Fill what is required and send. */
async function typeAndSend(): Promise<void> {
  await typeRequired();
  await userEvent.click(screen.getByRole("button", { name: "Add catalogue" }));
}

function input(label: string): HTMLInputElement {
  return screen.getByLabelText(label) as HTMLInputElement;
}

function refused(code: string, message = "The server's sentence.") {
  return { status: 400, body: { detail: { message, code } } };
}

it("sends an SRU catalogue with its SRU fields and no character set", async () => {
  api.on(LIST, { status: 201, body: {} }, "POST");
  renderWithProviders(<AddCatalogueForm />);

  await typeAndSend();

  await waitFor(() => expect(api.lastCall(LIST, "POST")).toBeDefined());
  expect(api.lastCall(LIST, "POST")?.body).toEqual({
    label: "Regional catalogue",
    base_url: "https://catalogue.example.org/sru",
    transport: "sru",
    reader: "marc_plain",
    isbn_index: "bath.isbn",
    timeout_seconds: 5,
    lookup_records: 1,
    retries_as_isbn10: false,
    sru_version: "1.1",
    query_language: "cql",
    record_schema: "marcxml",
  });
});

it("offers no Z39.50 while the server refuses every typed one", () => {
  renderWithProviders(<AddCatalogueForm />);

  const protocols = Array.from(
    (screen.getByLabelText("Protocol") as HTMLSelectElement).options,
    (option) => option.value,
  );
  expect(protocols).toEqual(["sru"]);
});

describe("the blank form", () => {
  it("cannot send a CQL catalogue until its ISBN index is typed", async () => {
    renderWithProviders(<AddCatalogueForm />);
    const add = screen.getByRole("button", { name: "Add catalogue" });

    await userEvent.type(screen.getByLabelText("Name"), "Regional catalogue");
    await userEvent.type(
      screen.getByLabelText("Address"),
      "https://catalogue.example.org/sru",
    );
    expect(add).toBeDisabled();

    await userEvent.type(screen.getByLabelText("ISBN index"), "bath.isbn");
    expect(add).toBeEnabled();
  });

  it("draws no ISBN index under PQF, which sends a use attribute", async () => {
    api.on(LIST, { status: 201, body: {} }, "POST");
    renderWithProviders(<AddCatalogueForm />);

    await userEvent.selectOptions(
      screen.getByLabelText("Query language"),
      "pqf",
    );
    expect(screen.queryByLabelText("ISBN index")).toBeNull();
    await typeAndSend();

    await waitFor(() => expect(api.lastCall(LIST, "POST")).toBeDefined());
    const body = api.lastCall(LIST, "POST")?.body as Record<string, unknown>;
    expect(body.isbn_index).toBe("");
  });

  it.each([
    // A cleared number reads as 0, so its minimum is what refuses it.
    ["a cleared timeout", "Timeout in seconds", ""],
    ["a cleared record count", "Records read from one answer", ""],
    ["a record schema the server's pattern refuses", "Record schema", "mar c"],
  ])("cannot send %s", async (_, label, typed) => {
    renderWithProviders(<AddCatalogueForm />);
    await typeRequired();
    const add = screen.getByRole("button", { name: "Add catalogue" });
    expect(add).toBeEnabled();

    await userEvent.clear(screen.getByLabelText(label));
    if (typed) await userEvent.type(screen.getByLabelText(label), typed);

    expect(add).toBeDisabled();
  });

  it("holds each field to the bound the committed schema states", async () => {
    renderWithProviders(<AddCatalogueForm />);
    const fields = propertiesOf("AddedCatalogueIn");
    const stated = (name: string, keyword: string) =>
      String(fields[name]?.[keyword]);

    expect(String(input("Name").maxLength)).toBe(stated("label", "maxLength"));
    expect(String(input("Address").maxLength)).toBe(
      stated("base_url", "maxLength"),
    );
    expect(String(input("ISBN index").maxLength)).toBe(
      stated("isbn_index", "maxLength"),
    );
    expect(String(input("SRU version").maxLength)).toBe(
      stated("sru_version", "maxLength"),
    );
    expect(String(input("Record schema").maxLength)).toBe(
      stated("record_schema", "maxLength"),
    );
    expect(`^${input("Record schema").pattern}$`.replace("\\-", "-")).toBe(
      stated("record_schema", "pattern"),
    );
    for (const [label, name] of [
      ["Timeout in seconds", "timeout_seconds"],
      ["Records read from one answer", "lookup_records"],
    ] as const) {
      expect(Number(input(label).min)).toBe(Number(stated(name, "minimum")));
      expect(Number(input(label).max)).toBe(Number(stated(name, "maximum")));
    }
  });
});

describe("a refusal", () => {
  const WORDED: [string, MessageKey][] = [
    ["unparseable", "catalogues.added.refused.unparseable"],
    ["scheme", "catalogues.added.refused.scheme"],
    ["credentials", "catalogues.added.refused.credentials"],
    ["query", "catalogues.added.refused.query"],
    ["port", "catalogues.added.refused.port"],
    ["z3950_unmeasured", "catalogues.added.refused.z3950_unmeasured"],
    ["not_public", "catalogues.added.refused.not_public"],
    ["unresolvable", "catalogues.added.refused.unresolvable"],
    ["row", "catalogues.added.refused.row"],
  ];

  it.each(WORDED)(
    "coded %s is worded in the reader's language",
    async (code, key) => {
      api.on(LIST, refused(code), "POST");
      renderWithProviders(<AddCatalogueForm />, { locale: Locale.de });

      await userEvent.type(screen.getByLabelText("Name"), "Regional");
      await userEvent.type(
        screen.getByLabelText("Adresse"),
        "https://catalogue.example.org/sru",
      );
      await userEvent.type(screen.getByLabelText("ISBN-Index"), "bath.isbn");
      await userEvent.click(
        screen.getByRole("button", { name: "Katalog hinzufügen" }),
      );

      expect(await screen.findByText(de[key])).toBeInTheDocument();
    },
  );

  const ROW = refused("row", "added_3f2a9c1b: not an index name: ''");
  const UNCODED = { status: 400, body: { detail: "Plain refusal." } };
  const BOUND = {
    status: 422,
    body: {
      detail: [
        {
          loc: ["body", "timeout_seconds"],
          msg: "Input should be greater than or equal to 0.1",
          type: "greater_than_equal",
        },
      ],
    },
  };

  it.each([
    [
      "of the fields, naming an internal key,",
      ROW,
      "catalogues.added.refused.row",
    ],
    ["without a code", UNCODED, "catalogues.added.refused.other"],
    ["of a field's bound", BOUND, "catalogues.added.refused.other"],
  ] as const)("%s is worded in German alone", async (_, answer, key) => {
    api.on(LIST, answer, "POST");
    renderWithProviders(<AddCatalogueForm />, { locale: Locale.de });

    await userEvent.type(screen.getByLabelText("Name"), "Regional");
    await userEvent.type(
      screen.getByLabelText("Adresse"),
      "https://catalogue.example.org/sru",
    );
    await userEvent.type(screen.getByLabelText("ISBN-Index"), "bath.isbn");
    await userEvent.click(
      screen.getByRole("button", { name: "Katalog hinzufügen" }),
    );

    const shown = await screen.findByRole("alert");
    expect(shown).toHaveTextContent(de[key]);
    expect(shown).not.toHaveTextContent(/added_|Plain|Input should/);
  });

  it("keeps what was typed", async () => {
    api.on(LIST, refused("port"), "POST");
    renderWithProviders(<AddCatalogueForm />);

    await typeAndSend();

    await screen.findByText(/That port is not one/);
    expect(screen.getByLabelText("Name")).toHaveValue("Regional catalogue");
  });
});

it("clears once the server took the catalogue", async () => {
  api.on(LIST, { status: 201, body: {} }, "POST");
  renderWithProviders(<AddCatalogueForm />);

  await typeAndSend();

  await waitFor(() => expect(screen.getByLabelText("Name")).toHaveValue(""));
});
