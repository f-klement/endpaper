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
 *
 * Each walk runs once, in a `beforeAll`, and the arms read its result: a walk
 * parses every module it reaches, so a walk inside an arm ties that arm's
 * budget to the node's speed, which is no defect this file is there to catch.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { lazyImportsOf, staticallyReached, WARMING } from "./lazyImports";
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

/** A static walk's page modules that a first load may not carry. */
function pagesCarried(reached: Map<string, string[]>): string[] {
  return [...reached.keys()]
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

/** A static walk's modules that import the decoder. */
function decoderImporters(reached: Map<string, string[]>): string[] {
  return [...reached]
    .filter(([, packages]) => packages.some(namesDecoder))
    .map(([module]) => module);
}

/** Every walk the arms read, each taken once. */
const walks = {
  fromMain: new Map<string, string[]>(),
  lazilyFromMain: [] as string[],
  fromScanner: new Map<string, string[]>(),
  fromDeskPage: new Map<string, string[]>(),
  laterPages: [] as string[],
};

// The hook's budget is `WARMING`: the walks assert nothing, and a slow parse
// is no defect here, for the reason given there.
beforeAll(() => {
  walks.fromMain = staticallyReached("main.tsx");
  walks.lazilyFromMain = lazyImportsOf("main.tsx");
  walks.fromScanner = staticallyReached("pages/components/BarcodeScanner.tsx");
  walks.fromDeskPage = staticallyReached("pages/DeskPage/index.ts");
  walks.laterPages = laterPages();
}, WARMING);

describe("the first load", () => {
  it("reaches no module that imports the barcode decoder", () => {
    expect(decoderImporters(walks.fromMain)).toEqual([]);
  });

  it("reaches the scanner's shell, which opens the decoder lazily", () => {
    // So the arm above walked through the barrel every page imports, rather
    // than passing on a walk that stopped at the root.
    expect(walks.fromMain.has("pages/components/ScannerShell.tsx")).toBe(true);
    expect(walks.lazilyFromMain).toContain(
      "pages/components/BarcodeScanner.tsx",
    );
  });

  it("records packages for a module below the root", () => {
    expect(walks.fromMain.get("pages/components/ScannerShell.tsx")).toContain(
      "react",
    );
  });

  it("names a module that imports the decoder, read the same way", () => {
    expect(decoderImporters(walks.fromScanner)).toEqual([
      "pages/components/BarcodeScanner.tsx",
    ]);
  });
});

describe("the first load's pages", () => {
  it("are only the ones drawn on landing or without a session", () => {
    expect(pagesCarried(walks.fromMain)).toEqual([]);
  });

  it("leave every other page to an import()", () => {
    // So the arm above passed because the pages moved, not because the walk
    // lost them: each one is still reached, lazily.
    expect(
      walks.laterPages.filter(
        (folder) => !walks.lazilyFromMain.includes(`pages/${folder}/index.ts`),
      ),
    ).toEqual([]);
    expect(walks.laterPages).toContain("StationPage");
  });

  it("names a page module reached statically, read the same way", () => {
    expect(pagesCarried(walks.fromDeskPage)).toContain(
      "pages/DeskPage/DeskPage.tsx",
    );
  });
});
