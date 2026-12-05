import type { LibraryKind, LibraryOptions } from "../../lib/libraryKinds";

/**
 * Where the screen stands: nothing chosen yet, or a library with the kind
 * picked (if any) and the switches it will write. Household has no state of
 * its own, because choosing it is the write.
 */
export type FirstRunChoice =
  | { step: "unchosen" }
  | { step: "library"; kind: LibraryKind | null; options: LibraryOptions };

/** The confirmation open over the screen, or null. */
export type FirstRunConfirming = "publish" | "household" | null;
