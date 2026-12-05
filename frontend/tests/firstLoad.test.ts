/**
 * What a first load carries, read off the module graph from `src/main.tsx`.
 *
 * The barcode decoder, `@zxing/library`, ships every reader and encoder it has
 * and declares no `sideEffects`, so one static edge to it puts all of it in
 * the entry of every page. It is reached through `import()` alone, when a
 * camera opens: `src/pages/components/ScannerShell.tsx`.
 *
 * Pages are the same: a page imported statically anywhere on the way is in
 * every first load. `app/routes.tsx` and `app/App.tsx` open them lazily.
 */
import { describe, expect, it } from "vitest";

import { lazyImportsOf, staticallyReached } from "./lazyImports";
import { modulesUnder } from "./sourceModules";

const DECODER = "@zxing/library";

/**
 * The page folders a first load may carry whole: Home, where a signed in load
 * lands, the pages drawn without a session, and the shared folders.
 */
const FIRST_LOAD_FOLDERS = new Set([
  "Home",
  "LoginPage",
  "PatronJoinPage",
  "PublicCataloguePage",
  "components",
  "errors",
]);

/**
 * The station's two screens drawn before a session is known, what they
 * import from their own folder, and the first run's question. Neither the
 * station nor the first run itself is among them.
 */
const SHELL_FIRST_LOAD = new Set([
  "pages/StationPage/components/Enrolment.tsx",
  "pages/StationPage/components/StationEnded.tsx",
  "pages/StationPage/components/StationMessage.tsx",
  "pages/StationPage/hooks.ts",
  // The shell asks whether the first run is due on every signed in load, so
  // the question's module is in it; the page that answers it is not.
  "pages/FirstRunPage/hooks.ts",
]);

/** A page folder's name, or null for a module that is in none. */
function folderOf(module: string): string | null {
  const parts = module.split("/");
  return parts[0] === "pages" && parts.length > 2 ? parts[1]! : null;
}

/** The page modules `root` reaches statically that a first load may not carry. */
function pagesCarried(root: string): string[] {
  return [...staticallyReached(root).keys()]
    .filter((module) => {
      const folder = folderOf(module);
      return (
        folder !== null &&
        !FIRST_LOAD_FOLDERS.has(folder) &&
        !SHELL_FIRST_LOAD.has(module)
      );
    })
    .toSorted();
}

/** Every page folder outside the first load, read off the tree. */
function laterPages(): string[] {
  const folders = modulesUnder("pages").map(([module]) => folderOf(module));
  return [...new Set(folders)]
    .filter((folder) => folder !== null)
    .filter((folder) => !FIRST_LOAD_FOLDERS.has(folder))
    .toSorted();
}

/** A subpath of the library is the library: it puts the decoder in the same chunk. */
const namesDecoder = (specifier: string) =>
  specifier === DECODER || specifier.startsWith(`${DECODER}/`);

/** The modules `root` reaches statically that import the decoder. */
function decoderImporters(root: string): string[] {
  return [...staticallyReached(root)]
    .filter(([, packages]) => packages.some(namesDecoder))
    .map(([module]) => module);
}

describe("the first load", () => {
  it("reaches no module that imports the barcode decoder", () => {
    expect(decoderImporters("main.tsx")).toEqual([]);
  });

  it("reaches the scanner's shell, which opens the decoder lazily", () => {
    // So the arm above walked through the barrel every page imports, rather
    // than passing on a walk that stopped at the root.
    expect(
      staticallyReached("main.tsx").has("pages/components/ScannerShell.tsx"),
    ).toBe(true);
    expect(lazyImportsOf("main.tsx")).toContain(
      "pages/components/BarcodeScanner.tsx",
    );
  });

  it("records packages for a module below the root", () => {
    expect(
      staticallyReached("main.tsx").get("pages/components/ScannerShell.tsx"),
    ).toContain("react");
  });

  it("names a module that imports the decoder, read the same way", () => {
    expect(decoderImporters("pages/components/BarcodeScanner.tsx")).toEqual([
      "pages/components/BarcodeScanner.tsx",
    ]);
  });
});

describe("the first load's pages", () => {
  it("are only the ones drawn on landing or without a session", () => {
    expect(pagesCarried("main.tsx")).toEqual([]);
  });

  it("leave every other page to an import()", () => {
    // So the arm above passed because the pages moved, not because the walk
    // lost them: each one is still reached, lazily.
    const lazily = lazyImportsOf("main.tsx");
    expect(
      laterPages().filter(
        (folder) => !lazily.includes(`pages/${folder}/index.ts`),
      ),
    ).toEqual([]);
    expect(laterPages()).toContain("StationPage");
  });

  it("names a page module reached statically, read the same way", () => {
    expect(pagesCarried("pages/DeskPage/index.ts")).toContain(
      "pages/DeskPage/DeskPage.tsx",
    );
  });
});
