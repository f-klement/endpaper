/**
 * Tests for src/lib/fileableCollections: which collections a picker offers
 * for filing a copy (owner, Q266 of ticket 824).
 */

import { describe, expect, it } from "vitest";

import { fileableCollections } from "../../src/lib/fileableCollections";
import { makeCollection } from "../factories";

const OPEN = makeCollection({ id: 1 });
const RESERVED = makeCollection({ id: 2, access: "reserved" });
const APPROVAL = makeCollection({ id: 3, access: "approval" });
const READING_ROOM = makeCollection({ id: 4, access: "reading_room" });
const RESTRICTED = makeCollection({ id: 5, access: "restricted" });
const ALL = [OPEN, RESERVED, APPROVAL, READING_ROOM, RESTRICTED];

const ids = (shelves: { id: number }[]) => shelves.map((shelf) => shelf.id);

describe("fileableCollections", () => {
  it("offers an admin every collection", () => {
    expect(fileableCollections(ALL, true)).toEqual(ALL);
  });

  it("offers a member the open collections alone", () => {
    expect(ids(fileableCollections(ALL, false))).toEqual([OPEN.id]);
  });

  it("still offers a member the marked collection the copy stands in", () => {
    expect(ids(fileableCollections(ALL, false, RESERVED.id))).toEqual([
      OPEN.id,
      RESERVED.id,
    ]);
  });
});
