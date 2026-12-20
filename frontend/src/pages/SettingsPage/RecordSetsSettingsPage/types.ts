/** Where a load's file comes from: an upload, or a file in the record set folder. */
export type LoadSource = { file: File } | { folderFile: string };

/** How far a stepped load has come: records applied, of the file's total once counted. */
export interface LoadProgress {
  done: number;
  total: number | null;
}

/**
 * How wide the server holds a set's text, so a field stops where a save would
 * be refused. `types.test.ts` recomputes each from `openapi.json`.
 */
export const RECORD_SET_CAPS = {
  name: 80,
  vendor: 120,
  public_note: 1000,
} as const;
