/**
 * @vitest-environment node
 *
 * The TypeScript side of the shared visibility conformance suite, which runs
 * no case.
 *
 * The browser holds no visibility rule: a private book is never sent, so there
 * is nothing for a client to hide, and `conformance/visibility.md` says which
 * implementation the cases wait for. `backend/tests/conformance/test_visibility.py`
 * runs every case against the server's two.
 *
 * What this file holds is the half of the loader only this language has:
 * Ajv's strict mode, which throws at compile on a typoed schema keyword that
 * Python's validator accepts as legal JSON Schema (`subject.test.ts` has the
 * measurement). So a schema that stopped enforcing a field fails here even
 * though no case runs on this side.
 *
 * Node environment rather than jsdom: this reads two files and nothing else.
 * The pragma is in this docblock for the reason `subject.test.ts` gives.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import Ajv2020 from "ajv/dist/2020";
import { describe, expect, it } from "vitest";

const CASES_PATH = fileURLToPath(
  new URL("../../../conformance/cases/visibility.json", import.meta.url),
);
const SCHEMA_PATH = fileURLToPath(
  new URL(
    "../../../conformance/schema/visibility.schema.json",
    import.meta.url,
  ),
);

type Case = { id: string };

function read(path: string): unknown {
  return JSON.parse(readFileSync(path, "utf8")) as unknown;
}

describe("the visibility case file", () => {
  it("matches its schema under strict mode", () => {
    const ajv = new Ajv2020({ allErrors: true, allowUnionTypes: true });
    const validate = ajv.compile(read(SCHEMA_PATH) as object);
    const document = read(CASES_PATH);
    expect(validate(document) ? [] : validate.errors).toEqual([]);
  });

  it("carries no duplicate case id", () => {
    const { cases } = read(CASES_PATH) as { cases: Case[] };
    const identifiers = cases.map((one) => one.id);
    expect(identifiers.length).toBeGreaterThan(0);
    expect(new Set(identifiers).size).toBe(identifiers.length);
  });
});
