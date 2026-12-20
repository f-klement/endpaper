/**
 * @vitest-environment node
 *
 * A JSON file and a table, so this needs no DOM.
 */
/**
 * Tests for src/pages/SettingsPage/RecordSetsSettingsPage/types.ts.
 *
 * The caps are recomputed from `openapi.json` rather than restated, for
 * `bookBounds`'s reason: a copied width goes stale without failing anything,
 * and a field that stops short of the server's width cuts a name or a note.
 */

import { describe, expect, it } from "vitest";

import { RECORD_SET_CAPS } from "../../../../src/pages/SettingsPage/RecordSetsSettingsPage/types";
import { boundOf, propertiesOf } from "../../../committedSchema";

describe("RECORD_SET_CAPS", () => {
  it.each(["RecordSetCreate", "RecordSetUpdate"])(
    "is every width %s states",
    (schema) => {
      const stated = Object.fromEntries(
        Object.entries(propertiesOf(schema)).flatMap(([name, field]) => {
          const width = boundOf(field, "maxLength", `${schema}/${name}`);
          return width === undefined ? [] : [[name, width]];
        }),
      );

      expect(stated).toEqual(RECORD_SET_CAPS);
    },
  );
});
