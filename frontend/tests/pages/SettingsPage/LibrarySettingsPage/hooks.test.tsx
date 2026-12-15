/**
 * Tests for the four import hooks in
 * src/pages/SettingsPage/LibrarySettingsPage/hooks.ts, and for the one thing
 * `useCustomFields` decides that no component test can see: which of its four
 * failures reaches the section level `error` and which does not.
 *
 * What is pinned throughout is the orchestration; the readers have their own
 * files. Two families, and they are stubbed differently because they import
 * differently.
 *
 * **`useCalibreImport` and `useStoreImport` read the file in the browser**, so
 * a nine hundred book import goes wrong in ways no unit answers: how many
 * requests are made and in what order, what happens to the eight hundredth when
 * the fourth is refused, and whether stopping stops. **The engine is loaded for
 * real**, so `fetch` is replaced here rather than through `mockApi`: the module
 * fetches its own `.wasm` asset and a stub with no `arrayBuffer` would report
 * every run as a browser that cannot compile WebAssembly. Replacing the global
 * is what `tests/setup.ts` already does before every test, so this is that stub
 * with two more URLs in it and not a module mock.
 *
 * **`useLibraryImport` and `useMarcImport` preview on the server**, so the
 * subject there is which paths were asked for and in what order, and those arms
 * take `mockApi` instead. They sit at the foot of the file, under their own
 * heading, and install their stub over this one per test.
 */

import {
  act,
  screen,
  waitFor,
  type RenderHookResult,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import {
  getListLabelStocksQueryKey,
  getListPrinterProfilesQueryKey,
  getPlanLabelsQueryKey,
} from "../../../../src/api/generated/endpoints/labels/labels";
import {
  getGetPatronQueryKey,
  getPlanCardsQueryKey,
  getSearchPatronsQueryKey,
} from "../../../../src/api/generated/endpoints/patrons/patrons";
import type {
  CustomFieldOut,
  CustomFieldValueOut,
  HarvestPreviewOut,
  HarvestResultOut,
  ImportPreviewOut,
  ImportResultOut,
  LabelStockOut,
  MarcPreviewOut,
  ResumableHarvestOut,
  VocabularyOut,
} from "../../../../src/api/generated/model";
import { ApiError } from "../../../../src/api/mutator";
import { ToastProvider } from "../../../../src/app/toast";
import {
  useBookCustomFields,
  useBookPendingHeadings,
} from "../../../../src/pages/BookDetail/hooks";
import { useSettings } from "../../../../src/pages/SettingsPage/hooks";
import {
  useCalibreImport,
  useCustomFields,
  useImportBatchUndo,
  useHarvestImport,
  BYTES_PER_REQUEST,
  HIGHLIGHTS_PER_REQUEST,
  requestChunks,
  useKoreaderHighlightImport,
  useLabelSetup,
  useLibraryImport,
  useLibraryProfile,
  useMarcImport,
  usePatronFieldDefinitions,
  useStoreImport,
  useVocabularies,
  type UseTwoStepImportResult,
} from "../../../../src/pages/SettingsPage/LibrarySettingsPage/hooks";
import { boundOf, propertiesOf } from "../../../committedSchema";
import { CALIBRE_SCHEMA, databaseOf } from "../../../lib/sqliteFixtures";
import {
  heldOpen,
  mockApi,
  renderHookWithProviders,
  renderWithProviders,
  type MockApi,
} from "../../../utils";
import { sourceText } from "../../../sourceModules";
import {
  lazyImportsOf,
  loadLazyImportsOf,
  unloadable,
} from "../../../lazyImports";
import { partialMd5 } from "../../../../src/lib/fileDigest";
import { MAX_SOURCE_LENGTH } from "../../../../src/lib/luaTable";

const require = createRequire(import.meta.url);

interface Posted {
  url: string;
  body: Record<string, unknown>;
}

const posted: Posted[] = [];
/** Statuses to answer with, one per request, `null` for the ordinary 201. */
let answers: (number | null)[] = [];
/** The Books the holder lookup names for every file it is asked about. */
let holdersAnswer: { book_id: number; format: string | null }[] = [];
/** The Books it names for one file, by its path; `holdersAnswer` by default. */
let holdersFor: (path: string) => typeof holdersAnswer = () => holdersAnswer;
/** The `code` a 409 carries, for the reference route's two refusals. */
let refusalCode: string | null = null;
/** The Book a 409 names, and that Book's copies, for the duplicate arm. */
let conflict: {
  holder: number;
  copies: { id: number; format: string | null }[];
} | null = null;

// The cold `import()` a pick reaches would otherwise be paid inside a
// `waitFor`: `tests/lazyImports.ts`.
beforeAll(() =>
  loadLazyImportsOf("pages/SettingsPage/LibrarySettingsPage/hooks.ts"),
);

describe("the modules the library settings load lazily", () => {
  it("each have a loader, so none is first loaded inside a test", () => {
    // Exact rather than a subset, so a walk that stopped short of what these
    // tests reach is red too, not only a module with no loader.
    expect({
      reached: lazyImportsOf("pages/SettingsPage/LibrarySettingsPage/hooks.ts"),
      unloadable: unloadable("pages/SettingsPage/LibrarySettingsPage/hooks.ts"),
    }).toEqual({
      reached: [
        "lib/adobeDigitalEditions.ts",
        "lib/appleBooks.ts",
        "lib/calibreFolder.ts",
        "lib/cbz.ts",
        "lib/epub.ts",
        "lib/fb2.ts",
        "lib/kindle.ts",
        "lib/kobo.ts",
        "lib/mobi.ts",
        "lib/moonReader.ts",
        "lib/pdf.ts",
        "lib/sqlite.ts",
        "lib/takeout.ts",
        "lib/zip.ts",
      ],
      unloadable: [],
    });
  });
});

beforeEach(() => {
  posted.length = 0;
  answers = [];
  holdersAnswer = [];
  holdersFor = () => holdersAnswer;
  conflict = null;
  refusalCode = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = String(input);
      if (url.endsWith(".wasm")) {
        const path = require.resolve("sql.js/dist/sql-wasm-browser.wasm");
        const bytes = readFileSync(path);
        return {
          ok: true,
          status: 200,
          arrayBuffer: async () =>
            bytes.buffer.slice(
              bytes.byteOffset,
              bytes.byteOffset + bytes.byteLength,
            ),
        } as unknown as Response;
      }
      const body =
        typeof init.body === "string"
          ? (JSON.parse(init.body) as Record<string, unknown>)
          : {};
      posted.push({ url, body });
      if (url.endsWith("/api/books/file-holders")) {
        const asked = (body as { files: { relative_path: string }[] }).files;
        return {
          ok: true,
          status: 200,
          headers: new Headers({ "content-type": "application/json" }),
          json: async () =>
            asked.map((file) => ({
              holders: holdersFor(file.relative_path).map((holder, index) => ({
                book_id: holder.book_id,
                format: holder.format,
                reference_id: index + 1,
                same_location: true,
                same_partial_md5: true,
              })),
            })),
        } as unknown as Response;
      }
      if (conflict !== null && url.endsWith(`/${conflict.holder}/copies`)) {
        const { copies } = conflict;
        return {
          ok: true,
          status: 200,
          headers: new Headers({ "content-type": "application/json" }),
          json: async () => copies,
        } as unknown as Response;
      }
      const status = answers.shift() ?? null;
      const detail =
        status === 409 && conflict !== null
          ? { message: "no", book_id: conflict.holder }
          : status === 409 && refusalCode !== null
            ? { message: "no", code: refusalCode }
            : "no";
      return {
        ok: status === null,
        status: status ?? 201,
        headers: new Headers({ "content-type": "application/json" }),
        json: async () =>
          status === null ? { id: posted.length } : { detail },
      } as unknown as Response;
    }),
  );
});

/** A library with `count` books, the odd ones carrying an ISBN and a series. */
async function libraryFile(
  count: number,
  formats: readonly string[] = ["EPUB"],
): Promise<File> {
  const rows: string[] = [];
  for (let id = 1; id <= count; id += 1) {
    rows.push(
      `INSERT INTO books (id, title, pubdate, series_index, path)
         VALUES (${id}, 'Book ${id}', '2001-01-01 00:00:00+00:00', ${id}.0,
                 'Author/Book ${id} (${id})')`,
      `INSERT INTO authors (id, name) VALUES (${id}, 'Author ${id}')`,
      `INSERT INTO books_authors_link (book, author) VALUES (${id}, ${id})`,
      ...formats.map(
        (format) =>
          `INSERT INTO data (book, format, name) VALUES (${id}, '${format}', 'Book ${id}')`,
      ),
    );
    if (id % 2 === 1) {
      rows.push(
        `INSERT INTO identifiers (book, type, val) VALUES (${id}, 'isbn', '9780441013593')`,
        `INSERT INTO series (id, name) VALUES (${id}, 'A Series')`,
        `INSERT INTO books_series_link (book, series) VALUES (${id}, ${id})`,
      );
    }
  }
  const bytes = await databaseOf(...CALIBRE_SCHEMA, ...rows);
  return new File([bytes], "metadata.db");
}

/** A `metadata.opf` as a directory picker would hand it over. */
function opfFile(directory: string, xml: string): File {
  const file = new File([xml], "metadata.opf");
  Object.defineProperty(file, "webkitRelativePath", {
    value: `Calibre/${directory}/metadata.opf`,
  });
  return file;
}

function importHook() {
  return renderHookWithProviders(() => useCalibreImport());
}

/**
 * The hook's own source, for the one property no assertion on it can see.
 *
 * **Named rather than taken as the first value of a one file glob and cast.**
 * That cast answered `undefined` on a rename, and every `not.toMatch` below
 * is satisfied by it.
 */
const HOOKS_SOURCE = sourceText(
  "pages/SettingsPage/LibrarySettingsPage/hooks.ts",
);

describe("what a session that never opens this card pays", () => {
  it("reaches the engine through await import and never at the top", () => {
    // A static import compiles, passes every other test in this file, and moves
    // a third of a megabyte of WebAssembly into the chunk the shell loads. The
    // type import is exempt because it is erased before a bundler sees it.
    // **The statement, not the line.** A line anchored, newline bounded pattern
    // is evaded by oxfmt: one more name in the braces and the import is
    // broken across lines, after which no single line both starts with `import`
    // and names the module. `[^;]` is what makes this a statement: every import
    // ends in a semicolon, so the match cannot run on into the next one.
    expect(HOOKS_SOURCE).not.toMatch(
      /^import(?!\s+type\b)[^;]*?from "[^"]*lib\/sqlite"/m,
    );
    // The call form, not `await import(...)` adjacent: oxfmt puts the two
    // dynamic imports inside a `Promise.all` and breaks the line between them,
    // so an assertion on the adjacency fails on formatting rather than on the
    // property. `import(` is a call and a static import is `from "..."`, so
    // the two cannot be confused.
    expect(HOOKS_SOURCE).toMatch(
      /[^.\w]import\("\.\.\/\.\.\/\.\.\/lib\/sqlite"\)/,
    );
  });
});

describe("reading a Calibre index", () => {
  it("reports what the library holds before anything is written", async () => {
    const { result } = importHook();
    const file = await libraryFile(4);

    await act(async () => result.current.choose(file));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    expect(result.current.preview).toMatchObject({
      total: 4,
      importable: 4,
      withIsbn: 2,
      withSeries: 2,
      withFile: 4,
      crossChecked: 0,
    });
    expect(posted).toHaveLength(0);
  });

  it("names the refusal for a file that is not a database", async () => {
    const { result } = importHook();

    await act(async () =>
      result.current.choose(new File(["not a database"], "metadata.db")),
    );
    await waitFor(() => expect(result.current.failure).not.toBeNull());

    expect(result.current.failure).toBe("not-a-database");
    expect(result.current.preview).toBeNull();
  });

  it("reports a file that cannot be read and stops reading", async () => {
    const { result } = importHook();
    const gone = new File(["x"], "metadata.db");
    const thrown = new Error("the file is gone");
    Object.defineProperty(gone, "arrayBuffer", {
      value: () => Promise.reject(thrown),
    });

    await act(async () => result.current.choose(gone));
    await waitFor(() => expect(result.current.isReading).toBe(false));

    expect(result.current.error).toBe(thrown);
    expect(result.current.preview).toBeNull();
  });
});

describe("checking against the files beside the books", () => {
  it("fills what the index left empty and counts it", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () =>
      result.current.crossCheck([
        opfFile(
          "Author/Book 1 (1)",
          `<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
             <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
               <dc:title>Book 1</dc:title>
               <dc:publisher>Chilton Books</dc:publisher>
             </metadata>
           </package>`,
        ),
      ]),
    );
    await waitFor(() => expect(result.current.preview?.crossChecked).toBe(1));

    expect(result.current.preview).toMatchObject({
      crossChecked: 1,
      filled: 1,
      disagreed: 0,
    });
  });

  it("loses one unreadable file and not the pass", async () => {
    // A file removed between the pick and the pass, or a share that went away.
    // Without a `try` around the one read, the throw reaches the caller's catch
    // and the whole cross check is lost on a screen that then says every book
    // was left with what the index held.
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(2)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    const gone = opfFile("Author/Book 1 (1)", "<package/>");
    Object.defineProperty(gone, "text", {
      value: () => Promise.reject(new Error("the file is gone")),
    });

    await act(async () =>
      result.current.crossCheck([
        gone,
        opfFile(
          "Author/Book 2 (2)",
          `<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
             <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
               <dc:title>Book 2</dc:title>
               <dc:publisher>Chilton Books</dc:publisher>
             </metadata>
           </package>`,
        ),
      ]),
    );
    await waitFor(() => expect(result.current.preview?.crossChecked).toBe(1));

    expect(result.current.error).toBeNull();
    expect(result.current.preview).toMatchObject({
      crossChecked: 1,
      filled: 1,
    });
  });

  it("drops its progress once the folder is read", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () =>
      result.current.crossCheck([opfFile("Author/Book 1 (1)", "<package/>")]),
    );
    await waitFor(() => expect(result.current.isReading).toBe(false));

    expect(result.current.progress).toBeNull();
  });

  it("leaves a book alone when no file sits beside it", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () =>
      result.current.crossCheck([opfFile("Somewhere/Else (9)", "<package/>")]),
    );
    await waitFor(() => expect(result.current.isReading).toBe(false));

    expect(result.current.preview?.crossChecked).toBe(0);
  });
});

describe("writing the library", () => {
  it("makes one request a book and reports what landed", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(3)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(posted).toHaveLength(3);
    expect(posted.every((one) => one.url.endsWith("/api/books/scan"))).toBe(
      true,
    );
    expect(result.current.result).toEqual({
      added: 3,
      failures: [],
      stopped: false,
      already: 0,
      otherFormat: 0,
      unreferenced: 0,
      atCeiling: 0,
      filesLeft: 0,
    });
  });

  it("carries the series and the ISBN onto the wire", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(posted[0]!.body).toMatchObject({
      title: "Book 1",
      author: "Author 1",
      isbn: "9780441013593",
      series_name: "A Series",
      series_index: 1,
      year: 2001,
      format: "ebook",
    });
  });

  it("keeps a refused book by name and still writes the rest", async () => {
    // "Sixty could not be added" after nine hundred is unrecoverable: nothing
    // says which sixty, and the list that knew has just been cleared.
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(3)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    answers = [null, 409, null];

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(posted).toHaveLength(3);
    // Its 409 names no Book, so it is listed as held unnamed, as a tie is.
    expect(result.current.result).toEqual({
      added: 2,
      failures: [{ title: "Book 2", status: 409, unnamed: true }],
      stopped: false,
      already: 0,
      otherFormat: 0,
      unreferenced: 0,
      atCeiling: 0,
      filesLeft: 0,
    });
  });

  it("lists a book refused as in the trash as that, not as a tie", async () => {
    // Its 409 names no Book, as a tie's does, so read as one this row would
    // claim a duplicate the server never said it had.
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(3)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    answers = [null, 409, null];
    refusalCode = "in_trash";

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(result.current.result?.failures).toEqual([
      { title: "Book 2", status: 409, inTrash: true },
    ]);
  });

  it("stops when it is told to, and says it was stopped", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(5)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => {
      result.current.confirm();
      result.current.stop();
    });
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(result.current.result?.stopped).toBe(true);
    expect(posted.length).toBeLessThan(5);
    // The preview survives a stop, which is what lets somebody press again
    // rather than picking the file a second time.
    expect(result.current.preview).not.toBeNull();
  });
});

/** A book file as a directory picker hands it over, under the library root. */
function bookFile(path: string): File {
  const file = new File(["PK the bytes of a book"], path.split("/").pop()!);
  Object.defineProperty(file, "webkitRelativePath", {
    value: `Calibre/${path}`,
  });
  return file;
}

describe("recording where the library's files are", () => {
  /** Read one book, pick the folder holding its files, and import it. */
  async function importWithItsFile(formats: readonly string[] = ["EPUB"]) {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1, formats)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    const files = formats.map((format) =>
      bookFile(`Author/Book 1 (1)/Book 1.${format.toLowerCase()}`),
    );
    const file = files[0]!;
    await act(async () => result.current.crossCheck(files));
    await waitFor(() => expect(result.current.preview?.located).toBe(1));
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());
    return { result, file };
  }

  it("says where each book's file is, with its fingerprint, once the book exists", async () => {
    const { result, file } = await importWithItsFile();

    const reported = posted.filter((one) =>
      one.url.endsWith("/digital-references"),
    );
    expect(reported).toHaveLength(1);
    expect(reported[0]!.body).toEqual({
      root_label: "Calibre",
      relative_path: "Author/Book 1 (1)/Book 1.epub",
      root_confirmed: true,
      size_bytes: file.size,
      file_modified_at: expect.any(String),
      partial_md5: await partialMd5(file),
    });
    expect(result.current.result).toMatchObject({ added: 1, unreferenced: 0 });
  });

  it("adds no second book for a library imported twice, and refreshes where each file is", async () => {
    holdersAnswer = [{ book_id: 7, format: "ebook" }];

    const { result } = await importWithItsFile(["EPUB", "PDF"]);

    expect(posted.some((one) => one.url.endsWith("/api/books/scan"))).toBe(
      false,
    );
    expect(
      posted
        .filter((one) => one.url.endsWith("/api/books/7/digital-references"))
        .map((one) => one.body["relative_path"]),
    ).toEqual([
      "Author/Book 1 (1)/Book 1.epub",
      "Author/Book 1 (1)/Book 1.pdf",
    ]);
    expect(result.current.result).toMatchObject({ added: 0, already: 1 });
  });

  it("refreshes a file another Book already holds on that Book, not on the one chosen", async () => {
    holdersFor = (path) => [
      { book_id: path.endsWith(".epub") ? 7 : 8, format: "ebook" },
    ];

    await importWithItsFile(["EPUB", "PDF"]);

    expect(
      posted
        .filter((one) => one.url.endsWith("/digital-references"))
        .map((one) => [one.url, one.body["relative_path"]]),
    ).toEqual([
      ["/api/books/7/digital-references", "Author/Book 1 (1)/Book 1.epub"],
      ["/api/books/8/digital-references", "Author/Book 1 (1)/Book 1.pdf"],
    ]);
  });

  it("says a book already in the library whose files met the ceiling is that, not already in the catalogue", async () => {
    holdersAnswer = [{ book_id: 7, format: "ebook" }];
    answers = [409];
    refusalCode = "reference_ceiling";

    const { result } = await importWithItsFile();

    expect(result.current.result).toMatchObject({
      already: 0,
      atCeiling: 1,
      filesLeft: 0,
      failures: [],
    });
  });

  it("counts a file another Book holds as already in the library, not as the ceiling", async () => {
    // The route's second 409. Read by its code: counted by its status, the
    // card said the book was full when its file was simply on another Book.
    holdersAnswer = [{ book_id: 7, format: "ebook" }];
    answers = [409];
    refusalCode = "file_held_elsewhere";

    const { result } = await importWithItsFile();

    expect(result.current.result).toMatchObject({
      already: 1,
      atCeiling: 0,
      filesLeft: 1,
      failures: [],
    });
  });

  it("counts a book added whose files could not be recorded", async () => {
    // The book is in, the reference refused: a member told nothing would
    // believe the library knows where the file is.
    answers = [null, 500];

    const { result } = await importWithItsFile();

    expect(result.current.result).toMatchObject({ added: 1, unreferenced: 1 });
  });

  it("puts the files of a duplicate ISBN on the copy of their own kind", async () => {
    answers = [409];
    conflict = {
      holder: 7,
      copies: [
        { id: 7, format: "hardcover" },
        { id: 9, format: "ebook" },
      ],
    };

    const { result } = await importWithItsFile();

    expect(
      posted
        .filter((one) => one.url.endsWith("/digital-references"))
        .map((one) => one.url),
    ).toEqual(["/api/books/9/digital-references"]);
    expect(result.current.result?.failures).toEqual([
      { title: "Book 1", status: 409 },
    ]);
  });

  it("says a duplicate ISBN held only by another kind of copy is that, not already in the catalogue", async () => {
    answers = [409];
    conflict = { holder: 7, copies: [{ id: 7, format: "hardcover" }] };

    const { result } = await importWithItsFile();

    expect(result.current.result).toMatchObject({
      added: 0,
      otherFormat: 1,
      failures: [],
    });
    expect(
      posted.filter((one) => one.url.endsWith("/digital-references")),
    ).toEqual([]);
  });

  it("puts no file on a book of another kind, and adds no book beside it", async () => {
    // The landing rule: the EPUB is not where the household's hardcover is.
    holdersAnswer = [{ book_id: 7, format: "hardcover" }];

    const { result } = await importWithItsFile();

    expect(
      posted.filter(
        (one) =>
          one.url.endsWith("/api/books/scan") ||
          one.url.endsWith("/digital-references"),
      ),
    ).toEqual([]);
    expect(result.current.result).toMatchObject({ added: 0, otherFormat: 1 });
  });
});

describe("cancelling the card", () => {
  it("forgets the library it read", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(2)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    act(() => result.current.reset());

    expect(result.current.preview).toBeNull();
  });

  it("leaves nothing for a later confirm to write", async () => {
    // The books are held apart from the preview, so clearing only the screen
    // would leave a confirm able to write a library nobody is looking at.
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(2)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    act(() => result.current.reset());

    await act(async () => result.current.confirm());

    expect(posted).toHaveLength(0);
  });

  it("clears the last import's outcome", async () => {
    const { result } = importHook();
    await act(async () => result.current.choose(await libraryFile(1)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    act(() => result.current.reset());

    expect(result.current.result).toBeNull();
  });

  it("clears the refusal of a file that was not a library", async () => {
    const { result } = importHook();
    await act(async () =>
      result.current.choose(new File(["not a database"], "metadata.db")),
    );
    await waitFor(() => expect(result.current.failure).not.toBeNull());

    act(() => result.current.reset());

    expect(result.current.failure).toBeNull();
  });
});

/**
 * A Kobo device holding `count` books, plus one row nobody owns.
 *
 * Built through the real engine and read back through the real reader, so what
 * is exercised is the seam this hook actually has rather than a stand in told
 * what to answer.
 */
async function deviceFile(count: number): Promise<File> {
  const rows: string[] = [
    `INSERT INTO content
       (ContentID, MimeType, BookID, Title, Accessibility, IsDownloaded)
       VALUES ('advert', 'application/epub+zip', NULL, 'Try this', 4, 'true')`,
  ];
  for (let id = 1; id <= count; id += 1) {
    rows.push(
      `INSERT INTO content
         (ContentID, MimeType, BookID, Title, Attribution, Accessibility,
          IsDownloaded)
         VALUES ('book-${id}', 'application/epub+zip', NULL, 'Book ${id}',
                 'Author ${id}', 1, 'true')`,
    );
  }
  const bytes = await databaseOf(
    `CREATE TABLE content (
       ContentID TEXT NOT NULL PRIMARY KEY,
       MimeType TEXT,
       BookID TEXT,
       Title TEXT,
       Attribution TEXT,
       Accessibility INTEGER,
       IsDownloaded BOOL
     )`,
    ...rows,
  );
  return new File([bytes], "KoboReader.sqlite");
}

function storeHook() {
  return renderHookWithProviders(() => useStoreImport());
}

describe("what a session that never opens the store card pays", () => {
  it("reaches every store reader through the registry's own thunks", () => {
    // The engine and both readers are behind `lib/stores.ts`, whose openers
    // import them. A static import of a reader here would compile, pass every
    // other test in this file, and put a third of a megabyte of WebAssembly in
    // the chunk the shell loads.
    expect(HOOKS_SOURCE).not.toMatch(
      /^import(?!\s+type\b)[^;]*?from "[^"]*lib\/(sqlite|kobo|takeout)"/m,
    );
  });
});

describe("picking one store", () => {
  it("reports what the device held before anything is written", async () => {
    const { result } = storeHook();

    await act(async () => result.current.choose("kobo", await deviceFile(4)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    expect(result.current.preview).toEqual({ total: 4, importable: 4 });
    // The advert row is on the source rather than in the total: which device a
    // number came from is what a member needs, and the card reads it there.
    expect(result.current.sources.kobo).toMatchObject({
      status: "read",
      library: { skipped: 1, refused: 0 },
    });
    expect(posted).toHaveLength(0);
  });

  it("writes one request a book, in order, and clears the pick", async () => {
    const { result } = storeHook();
    await act(async () => result.current.choose("kobo", await deviceFile(3)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(posted.map((one) => one.body["title"])).toEqual([
      "Book 1",
      "Book 2",
      "Book 3",
    ]);
    expect(result.current.result?.added).toBe(3);
    expect(result.current.sources).toEqual({});
  });

  it("keeps a refused book with its title rather than counting it", async () => {
    answers = [null, 409, null];
    const { result } = storeHook();
    await act(async () => result.current.choose("kobo", await deviceFile(3)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(result.current.result?.added).toBe(2);
    expect(result.current.result?.failures).toEqual([
      { title: "Book 2", status: 409 },
    ]);
  });

  it("stops when it is told to, and keeps the pick so it can be pressed again", async () => {
    const { result } = storeHook();
    await act(async () => result.current.choose("kobo", await deviceFile(5)));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => {
      result.current.confirm();
      result.current.stop();
    });
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(result.current.result?.stopped).toBe(true);
    expect(posted.length).toBeLessThan(5);
    expect(result.current.sources.kobo?.status).toBe("read");
  });
});

/**
 * A file whose bytes arrive when the test says so.
 *
 * **A `File` shaped argument, not a module double**, which is what the
 * registry's openers take, so nothing here is a `vi.mock` and nothing is
 * replaced. `zip.openZip` reads `size` and then awaits
 * `slice(...).arrayBuffer()`, and holding that one promise is what lets two
 * picks for one store settle in a chosen order. **Chosen rather than raced**: a
 * race decided by which file is larger is a flake, and the guard under test is
 * the one that only matters when the earlier read finishes last.
 *
 * The bytes it eventually gives are zeros, so the archive fails as
 * `not-an-archive`. What is being asserted is which answer is written, not
 * which answer it is.
 *
 * **Released, it crosses a timer before it answers**, as a browser's file read
 * crosses a task. Without that the continuation is microtasks only, `act`'s own
 * flush lands it, and `settle` below holds nothing: measured, every arm here
 * passed with `settle`'s loop removed.
 */
function heldFile(name: string) {
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  const bytes = new Uint8Array(64);
  const file = {
    name,
    size: bytes.byteLength,
    slice: () => ({
      arrayBuffer: async () => {
        await held;
        await new Promise((resolve) => setTimeout(resolve, 0));
        return bytes.buffer;
      },
    }),
  };
  return { file: file as unknown as File, release };
}

/**
 * Give a released read every chance to write before asserting it did not.
 *
 * **On a clock of its own, advanced rather than waited out.** A held read
 * lands only once the clock passes its timer (`heldFile`), and the advance
 * opens with a native turn and takes another after every timer it runs, forty
 * steps of five milliseconds in all. The window is generous rather than fitted.
 * The positive control below fails when the advance is removed.
 */
async function settle() {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    for (let turn = 0; turn < 40; turn += 1) {
      await vi.advanceTimersByTimeAsync(5);
    }
  } finally {
    vi.useRealTimers();
  }
}

describe("a read the member has moved on from", () => {
  it("writes a held read once it is released, which is what settle is for", async () => {
    // **The positive control for `settle`.** Every other arm asserts that a
    // released read did *not* write, and a window the read cannot resume
    // inside satisfies all of them while testing nothing. This one asserts the
    // write happens, through the same helper and the same held file, so a
    // settle that stops advancing the clock past the read's timer is a failure
    // here rather than silence everywhere.
    const { result } = storeHook();
    const held = heldFile("held.zip");

    await act(async () => result.current.choose("playBooks", held.file));
    expect(result.current.sources.playBooks?.status).toBe("reading");

    await act(async () => {
      held.release();
      await settle();
    });

    expect(result.current.sources.playBooks).toMatchObject({
      status: "failed",
      fileName: "held.zip",
    });
  });

  it("keeps the pick that replaced it, whichever read finishes last", async () => {
    // The scenario the guard is named for. Without it the first read writes
    // its answer whenever it finishes, so the file the member replaced comes
    // back on screen after the one they chose.
    const { result } = storeHook();
    const first = heldFile("first.zip");

    await act(async () => result.current.choose("playBooks", first.file));
    await act(async () =>
      result.current.choose("playBooks", new File(["nonsense"], "second.zip")),
    );
    await waitFor(() =>
      expect(result.current.sources.playBooks).toMatchObject({
        status: "failed",
        fileName: "second.zip",
      }),
    );

    await act(async () => {
      first.release();
      await settle();
    });

    expect(result.current.sources.playBooks).toMatchObject({
      fileName: "second.zip",
    });
  });

  it("never lands on a card an import has just cleared", async () => {
    // The other half of what the guard is for, and the half `reset` does not
    // reach: a source still reading when the write finishes would otherwise
    // put a preview and an Import button back under a result the member has
    // just been shown.
    const { result } = storeHook();
    const late = heldFile("late.zip");

    await act(async () => result.current.choose("playBooks", late.file));
    await act(async () => result.current.choose("kobo", await deviceFile(2)));
    await waitFor(() => expect(result.current.preview?.total).toBe(2));

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());
    expect(result.current.sources).toEqual({});

    await act(async () => {
      late.release();
      await settle();
    });

    expect(result.current.sources).toEqual({});
    expect(result.current.preview).toBeNull();
  });

  it("never lands on a card that has been cleared under it", async () => {
    // **The control and the case, same file and same settle.** Without the
    // guard the second read lands exactly as the first one does, and puts a
    // preview back on a card that had just been cleared. A held Takeout
    // released at once: its bytes are not a zip, so it fails without touching
    // the engine and what is asserted is the write, not a compile finishing in
    // time; and its read crosses the timer `settle` advances past.
    const { result } = storeHook();
    const takeout = heldFile("takeout.zip");
    takeout.release();
    const file = takeout.file;

    // **The control takes the same `settle()` as the case, and that is what
    // makes the window self checking.** Taken with a `waitFor` it would wait
    // only as long as it had to, so a settle that had become too short for the
    // read would leave the case passing quietly instead of the control failing
    // loudly, which is the failure `settle` itself is written about.
    await act(async () => {
      result.current.choose("playBooks", file);
      await settle();
    });
    expect(result.current.sources.playBooks?.status).toBe("failed");

    // **The pick and its settle share one `act`, as the control's do.** Split
    // across two, the read could reach its timer between them, on the real
    // clock that `settle` never advances, and land after the assertion: measured,
    // the case then passed with the guard removed. In one `act` the fake clock is
    // installed before the read's first continuation runs.
    await act(async () => {
      result.current.reset();
      result.current.choose("playBooks", file);
      result.current.reset();
      await settle();
    });

    expect(result.current.sources).toEqual({});
    expect(result.current.preview).toBeNull();
  });
});

describe("an unreadable store is one skipped source", () => {
  it("keeps the source that read and names the one that did not", async () => {
    // The rule, at the only place a member can watch it happen. The Play Books
    // pick is not an archive at all; the Kobo pick is a device.
    const { result } = storeHook();

    await act(async () => {
      result.current.choose("kobo", await deviceFile(2));
      result.current.choose("playBooks", new File(["nonsense"], "takeout.zip"));
    });
    await waitFor(() =>
      expect(result.current.sources.playBooks?.status).toBe("failed"),
    );
    await waitFor(() =>
      expect(result.current.sources.kobo?.status).toBe("read"),
    );

    expect(result.current.sources.playBooks).toEqual({
      status: "failed",
      fileName: "takeout.zip",
      failure: "not-an-archive",
    });
    expect(result.current.preview?.total).toBe(2);
  });

  it("writes the source that read and nothing from the one that did not", async () => {
    const { result } = storeHook();
    await act(async () => {
      result.current.choose("kobo", await deviceFile(2));
      result.current.choose("playBooks", new File(["nonsense"], "takeout.zip"));
    });
    await waitFor(() => expect(result.current.preview?.total).toBe(2));

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(posted.map((one) => one.body["title"])).toEqual([
      "Book 1",
      "Book 2",
    ]);
  });
});

// ── The two step imports the server runs ─────────────────────────────────────

/**
 * What each case below needs, over the two things that differ.
 *
 * The paths and the preview body are data; `render` is where each hook binds
 * the confirm options its own card offers, which is what lets every arm call
 * `confirm()` with no arguments and stay one test over two hooks.
 */
/**
 * The bytes each case's file carries, written out once.
 *
 * A literal rather than a read of the file, because the arm asserting what was
 * uploaded builds its file from this and compares against this: an expectation
 * taken back through the reader it is looking with is one value read twice.
 */
const CSV_BYTES = "Title,Author\nDune,Herbert\n";
const MARC_BYTES = "00123nam a2200073 4500";

interface TwoStepCase {
  what: string;
  previewPath: string;
  writePath: string;
  /** What its file holds, as the literal that file is built from. */
  bytes: string;
  /** What that hook's preview endpoint answers, in its own model. */
  preview: ImportPreviewOut | MarcPreviewOut;
  /** A fresh file each call: a `File` is read once and the arms pick twice. */
  file: () => File;
  render: () => RenderHookResult<TwoStepImport, unknown>;
}

/**
 * The contract, with `confirm`'s options already chosen.
 *
 * **Written as the exported interface less one member rather than as its own
 * shape**, so a member leaving `UseTwoStepImportResult` takes these arms with
 * it instead of leaving them asserting against a shape nothing returns.
 */
type TwoStepImport = Omit<UseTwoStepImportResult<unknown, never>, "confirm"> & {
  confirm: () => void;
};

const CSV_PREVIEW: ImportPreviewOut = {
  delimiter: ",",
  headers: ["Title", "Author"],
  mapping: { Title: "title", Author: "author" },
  skipped: 0,
  total_rows: 3,
};

const MARC_PREVIEW: MarcPreviewOut = {
  already_held: 1,
  readable: 3,
  skipped: 0,
  total_records: 4,
};

const WRITTEN: ImportResultOut = {
  created: 3,
  matched: 0,
  rows_read: 3,
  skipped: 0,
  statuses_updated: 0,
};

const FAMILY: TwoStepCase[] = [
  {
    what: "a CSV library export",
    previewPath: "/api/imports/preview",
    writePath: "/api/imports/csv",
    preview: CSV_PREVIEW,
    bytes: CSV_BYTES,
    file: () => new File([CSV_BYTES], "library.csv"),
    render: () =>
      renderHookWithProviders((): TwoStepImport => {
        const hook = useLibraryImport();
        return {
          ...hook,
          confirm: () => hook.confirm({ createMissing: true, applyTags: true }),
        };
      }),
  },
  {
    what: "a MARC catalogue",
    previewPath: "/api/imports/marc/preview",
    writePath: "/api/imports/marc",
    preview: MARC_PREVIEW,
    bytes: MARC_BYTES,
    file: () => new File([MARC_BYTES], "records.mrc"),
    render: () =>
      renderHookWithProviders((): TwoStepImport => {
        const hook = useMarcImport();
        return {
          ...hook,
          confirm: () => hook.confirm({ createMissing: true }),
        };
      }),
  },
];

/**
 * Both endpoints stubbed, the write registered first.
 *
 * **The order is load bearing.** Handlers are consulted newest first and a
 * matcher is a substring, so `/api/imports/marc` matches the MARC *preview*
 * URL as well. Registered the other way round, every MARC preview would be
 * answered with an import result and the arms below would assert against the
 * wrong reply while still going green on the request counts.
 */
function arrange(one: TwoStepCase): MockApi {
  const api = mockApi();
  api.on(one.writePath, { body: WRITTEN }, "POST");
  api.on(one.previewPath, { body: one.preview }, "POST");
  return api;
}

/** A request's path, with the query string cut off. */
function pathOf(call: { url: string }): string {
  return call.url.split("?")[0] ?? call.url;
}

/** Every request made, in order. The subject of the rule under test. */
function paths(api: MockApi): string[] {
  return api.calls.map(pathOf);
}

/** The last request to exactly that path, query string aside. */
function lastTo(api: MockApi, path: string) {
  return [...api.calls].reverse().find((call) => pathOf(call) === path);
}

/** The query string that request carried, as a record. */
function queryOf(api: MockApi, path: string): Record<string, string> {
  const url = lastTo(api, path)?.url ?? "";
  return Object.fromEntries(new URLSearchParams(url.split("?")[1] ?? ""));
}

/**
 * The rule three docstrings in that module state and nothing asserted: a file
 * is previewed, and written only when the member says so.
 *
 * **Both halves are requests here, and that is what separates this family from
 * the two above.** A Calibre or a store pick is read in the browser, so those
 * arms can say nothing was written by counting requests of any kind. These two
 * upload the file to preview it, so an arm has to say *which* requests were
 * made: the subject throughout is the path list, in order.
 *
 * **One table run twice, because the two hooks are one contract and two
 * bodies.** `UseTwoStepImportResult` makes them one type, and a type is not a
 * runtime: `useLibraryImport` and `useMarcImport` carry separate `choose` and
 * `confirm` implementations, so an arm written once against the shape says
 * nothing about the second hook unless it is run against it. What the wire then
 * carries differs per hook and is asserted per hook, at the foot of this file.
 *
 * Real `File`s and the real generated mutations: the openers here are
 * `FormData`, so nothing needs standing in for a file and no module is replaced.
 */
describe.each(FAMILY)("$what, previewed and then written", (one) => {
  it("reports what the file holds and writes nothing", async () => {
    const api = arrange(one);
    const { result } = one.render();

    await act(async () => result.current.choose(one.file()));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    expect(result.current.preview).toEqual(one.preview);
    expect(result.current.result).toBeNull();
    // The whole list rather than a count: a write reaching the server before
    // the member confirmed appends the write path and reddens this line by
    // name. A `toHaveLength` would report the same failure as a number.
    expect(paths(api)).toEqual([one.previewPath]);
  });

  it("writes the file it previewed once the member confirms", async () => {
    const api = arrange(one);
    const { result } = one.render();
    const picked = one.file();
    await act(async () => result.current.choose(picked));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(paths(api)).toEqual([one.previewPath, one.writePath]);
    expect(result.current.result).toEqual(WRITTEN);
    // **The name and the bytes, against a literal.** This is the half of the
    // rule saying the report the member was shown describes what is then
    // written, and it is the third spelling of it: each of the two simpler ones
    // was wrong, so neither is a simplification available here.
    //
    // A name matched against the fixture that produced it pins the filename,
    // and a confirm uploading a **wholly different file** under that name
    // passed. The picked object by **identity** refuses a faithful re-wrap
    // carrying a MIME type the server wants, which uploads the member's file
    // correctly, and anything re-wrapping the data between the pick and the
    // request breaks that claim while the rule holds. And the bytes compared
    // against `await picked.text()` read the expectation back through the
    // instrument doing the looking: with the reader stubbed to succeed at
    // returning nothing, the clean tree stayed green at 37 with the pair dead
    // and silent, **and so did a wholly different file**. Only a read that
    // succeeds at returning nothing hides that way; a rejecting or a hanging
    // reader fails, because the value is awaited here with no window.
    //
    // So the expectation is `one.bytes`, which the case's file is built from
    // and no reader ever produced. Measured: red on the different file with
    // the dead reader, naming both rows and showing the empty string it got;
    // green at 37 clean; green on the faithful re-wrap, so no false red is
    // reintroduced.
    //
    // **Two things carried rather than closed.** That stub is a reader
    // degraded for every file, so it bounds nothing about this environment: it
    // says the arm must not source its own expectation. And two picks with
    // identical bytes are one file here, so the family still has no arm saying
    // which of two picks was written; the arm about a second pick asserts no
    // upload, so nothing regresses on it. A lossy transform, a re-encode
    // rather than a re-wrap, reddens this correctly.
    const sent = lastTo(api, one.writePath)?.body;
    const uploaded = (sent as FormData).get("file") as File;
    expect(uploaded.name).toBe(picked.name);
    // The fixture rather than the code: at an empty literal the comparison
    // below is true of an upload carrying nothing, so a hook sending an empty
    // file would go green on one edit with nothing here reporting it.
    expect(one.bytes).not.toBe("");
    expect(await uploaded.text()).toBe(one.bytes);
    // Cleared: the card shows the result now, and a preview left beside it
    // offers to import the same file again.
    expect(result.current.preview).toBeNull();
  });

  it("writes nothing when confirm comes before any file is picked", async () => {
    const api = arrange(one);
    const { result } = one.render();

    await act(async () => result.current.confirm());

    expect(paths(api)).toEqual([]);
    expect(result.current.result).toBeNull();
  });

  it("forgets the file, so a confirm after reset writes nothing", async () => {
    const api = arrange(one);
    const { result } = one.render();
    await act(async () => result.current.choose(one.file()));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    await act(async () => result.current.reset());
    expect(result.current.preview).toBeNull();
    await act(async () => result.current.confirm());

    // Still the one preview. `reset` clears the held file as well as the
    // screen, so the button that is left cannot write what was dropped.
    expect(paths(api)).toEqual([one.previewPath]);
  });

  it("reports a refused preview and writes nothing", async () => {
    const api = arrange(one);
    api.on(one.previewPath, { status: 422, body: { detail: "no" } }, "POST");
    const { result } = one.render();

    await act(async () => result.current.choose(one.file()));
    await waitFor(() => expect(result.current.error).not.toBeNull());

    expect(result.current.preview).toBeNull();
    expect(paths(api)).toEqual([one.previewPath]);
  });

  it("reports the preview's failure while both steps have failed", async () => {
    // `error` is one member over two mutations, and which one it answers with
    // is a decision rather than an accident: a refused preview leaves the file
    // held, so the member can still press Import and fail a second way. The
    // write is held open so that both failures are certainly settled when the
    // coalesce is read, rather than asserting on a window.
    const api = arrange(one);
    let release!: () => void;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    api.on(
      one.writePath,
      async () => {
        await held;
        return { status: 500, body: { detail: "no" } };
      },
      "POST",
    );
    api.on(one.previewPath, { status: 422, body: { detail: "no" } }, "POST");
    const { result } = one.render();

    await act(async () => result.current.choose(one.file()));
    await waitFor(() => expect(result.current.error).not.toBeNull());

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.isImporting).toBe(true));
    await act(async () => {
      release();
      await Promise.resolve();
    });
    await waitFor(() => expect(result.current.isImporting).toBe(false));

    expect(paths(api)).toEqual([one.previewPath, one.writePath]);
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect((result.current.error as ApiError).status).toBe(422);
  });

  it("clears the last import's result when another file is picked", async () => {
    const api = arrange(one);
    const { result } = one.render();
    await act(async () => result.current.choose(one.file()));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    await act(async () => result.current.choose(one.file()));

    // On the pick rather than on the second preview landing: a result still on
    // screen under a new file reads as that file having been imported.
    expect(result.current.result).toBeNull();
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    expect(paths(api)).toEqual([
      one.previewPath,
      one.writePath,
      one.previewPath,
    ]);
  });
});

/**
 * What each card's own flags put on the wire.
 *
 * **The one thing the table above cannot carry**, and the reason it binds
 * `confirm`'s options per case instead of asserting them: the two hooks take
 * different options because they write different things. A CSV import writes
 * the member's reading record, so the tag flag exists; a MARC import writes
 * none, so there is no tag flag to send and its absence is the assertion.
 */
describe("the flags a confirm carries", () => {
  it("sends both of the CSV card's flags, as chosen", async () => {
    const api = mockApi();
    api.on("/api/imports/csv", { body: WRITTEN }, "POST");
    api.on("/api/imports/preview", { body: CSV_PREVIEW }, "POST");
    const { result } = renderHookWithProviders(() => useLibraryImport());

    await act(async () =>
      result.current.choose(new File(["Title\nDune\n"], "library.csv")),
    );
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () =>
      result.current.confirm({ createMissing: true, applyTags: false }),
    );
    await waitFor(() => expect(result.current.result).not.toBeNull());

    // Both spelled out, `false` included: a flag dropped rather than sent off
    // is the server's default, which for `apply_tags` is the same answer and
    // for `create_missing` is not.
    expect(queryOf(api, "/api/imports/csv")).toEqual({
      create_missing: "true",
      apply_tags: "false",
    });
  });

  it("sends the MARC card's one flag and no tag flag at all", async () => {
    const api = mockApi();
    api.on("/api/imports/marc", { body: WRITTEN }, "POST");
    api.on("/api/imports/marc/preview", { body: MARC_PREVIEW }, "POST");
    const { result } = renderHookWithProviders(() => useMarcImport());

    await act(async () =>
      result.current.choose(new File(["00123nam"], "records.mrc")),
    );
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm({ createMissing: false }));
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(queryOf(api, "/api/imports/marc")).toEqual({
      create_missing: "false",
    });
  });
});

/**
 * Where a refused write is reported from.
 *
 * `useCustomFields` folds three of its four failures into one `error` and
 * leaves the rename out, because a rename is refused for one row out of up to
 * twenty five and its sentence is rendered beside that row. Folding it in as
 * well prints the server's words twice, once of them at the top of a section
 * listing every other field, and nothing about the section copy says which
 * name was refused.
 */
describe("which custom field failure the section is told about", () => {
  // **Annotated, and that annotation is the point.** A mock body typed loosely
  // is a stub that cannot be wrong: `renamable` is required in the model, so
  // without this the compiler cannot see a payload missing it.
  const FIELDS: CustomFieldOut[] = [
    { id: 1, name: "Calibre-web", kind: "url", renamable: true },
  ];

  /** One book's value in the field above, as the server would serve it. */
  const ON_THE_BOOK: CustomFieldValueOut[] = [
    { field_id: 1, name: "Calibre-web", kind: "url", value: "x", href: null },
  ];

  it("still drops the cached list when a rename succeeds", async () => {
    // **The load bearing half of the per call callbacks.** They are passed
    // beside the hook level `onSuccess` rather than instead of it, so the
    // invalidation survives; that is read off the library rather than from
    // anything in this tree, and dropping the hook level handler from the
    // rename alone left every other arm green.
    //
    // **Asserted as the name the hook serves, never as a count of requests.**
    // The property is that the stale name is gone, and a direct cache write
    // achieves that with no second read, so a request count would refuse a
    // correct alternative and pin the mechanism this hook happens to use.
    // The stub's body is therefore a variable the write moves, which is also
    // why the obvious version fails: a constant body serves the old name back
    // on the refetch and the arm reds on a clean tree.
    const api = mockApi();
    let listed: CustomFieldOut[] = FIELDS;
    api.on("/api/books/custom-fields", () => ({ body: listed }));
    api.on(
      "/api/books/custom-fields/1",
      () => {
        listed = [{ ...FIELDS[0]!, name: "Ebook" }];
        return { body: listed[0] };
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(() => useCustomFields());
    await waitFor(() => expect(result.current.fields).toHaveLength(1));

    await act(async () =>
      result.current.rename(1, "Ebook", {
        onSuccess: vi.fn<() => void>(),
        onError: vi.fn<(error: unknown) => void>(),
      }),
    );

    await waitFor(() =>
      expect(result.current.fields.map((row) => row.name)).toEqual(["Ebook"]),
    );
  });

  it("still drops a book's values when a rename succeeds", async () => {
    // **The other half of the same invalidation, and nothing held it.** The
    // hook drops every book's values as well as the list, because the label a
    // book draws comes from the definition; removing that predicate entirely
    // left the whole directory green.
    //
    // It reaches into `useBookCustomFields` as an observer rather than as a
    // subject: the behaviour under test is this hook's invalidation, and that
    // is the only query in the app that would show the stale label.
    const api = mockApi();
    let onTheBook = ON_THE_BOOK;
    api.on("/api/books/custom-fields", { body: FIELDS });
    api.on("/api/books/1/custom-fields", () => ({ body: onTheBook }));
    api.on(
      "/api/books/custom-fields/1",
      () => {
        onTheBook = [{ ...ON_THE_BOOK[0]!, name: "Ebook" }];
        return { body: { ...FIELDS[0]!, name: "Ebook" } };
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(() => ({
      library: useCustomFields(),
      book: useBookCustomFields(1),
    }));
    await waitFor(() => expect(result.current.book.values).toHaveLength(1));

    await act(async () =>
      result.current.library.rename(1, "Ebook", {
        onSuccess: vi.fn<() => void>(),
        onError: vi.fn<(error: unknown) => void>(),
      }),
    );

    await waitFor(() =>
      expect(result.current.book.values.map((row) => row.name)).toEqual([
        "Ebook",
      ]),
    );
  });

  it("hands a refused rename to the caller and not to the section", async () => {
    const api = mockApi();
    api.on("/api/books/custom-fields", { body: FIELDS });
    api.on(
      "/api/books/custom-fields/1",
      {
        status: 403,
        body: {
          detail: "Only the member who defined this field can rename it.",
        },
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(() => useCustomFields());
    await waitFor(() => expect(result.current.fields).toHaveLength(1));

    const told: unknown[] = [];
    await act(async () =>
      result.current.rename(1, "Ebook", {
        onSuccess: () => told.push("ok"),
        onError: (error) => told.push(error),
      }),
    );
    await waitFor(() => expect(told).toHaveLength(1));

    expect(told[0]).toBeInstanceOf(ApiError);
    expect(result.current.error).toBeFalsy();
  });

  it("still tells the section about a refused define", async () => {
    // The counterpart, so the arm above reads as a choice about the rename
    // rather than as this hook reporting nothing.
    const api = mockApi();
    api.on("/api/books/custom-fields", { body: FIELDS });
    api.on(
      "/api/books/custom-fields",
      {
        status: 409,
        body: { detail: "This library has run out of field slots." },
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useCustomFields());
    await waitFor(() => expect(result.current.fields).toHaveLength(1));

    await act(async () => result.current.define("Bought from", "text"));
    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect((result.current.error as ApiError).message).toBe(
      "This library has run out of field slots.",
    );
  });

  it("still tells the section about a list that would not load", async () => {
    // The third of the four, and the one with no caller to hand an error to:
    // there is no row to put it beside, because there are no rows.
    const api = mockApi();
    api.on("/api/books/custom-fields", {
      status: 500,
      body: { detail: "The library could not be read." },
    });
    const { result } = renderHookWithProviders(() => useCustomFields());

    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect((result.current.error as ApiError).message).toBe(
      "The library could not be read.",
    );
    expect(result.current.fields).toEqual([]);
  });

  it("still tells the section about a refused delete", async () => {
    // The fourth. A delete is confirmed in a dialog rather than typed into a
    // row, so there is no draft to keep and nothing to put the sentence beside.
    const api = mockApi();
    api.on("/api/books/custom-fields", { body: FIELDS });
    api.on(
      "/api/books/custom-fields/1",
      { status: 403, body: { detail: "Only an admin can delete a field." } },
      "DELETE",
    );
    const { result } = renderHookWithProviders(() => useCustomFields());
    await waitFor(() => expect(result.current.fields).toHaveLength(1));

    await act(async () => result.current.remove(1));
    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect((result.current.error as ApiError).message).toBe(
      "Only an admin can delete a field.",
    );
  });
});

const SIDECAR_DIGEST = "0123456789abcdef0123456789abcdef";

function sidecar(name = "metadata.epub.lua"): File {
  return new File(
    [
      `return {
  ["partial_md5_checksum"] = "${SIDECAR_DIGEST}",
  ["doc_props"] = { ["title"] = "Dune" },
  ["annotations"] = {
    [1] = {
      ["drawer"] = "lighten",
      ["pos0"] = "/body/p[1]/text().0",
      ["pos1"] = "/body/p[1]/text().9",
      ["text"] = "Fear is the mind-killer.",
      ["datetime"] = "2026-03-01 22:15:09",
    },
  },
}`,
    ],
    name,
  );
}

function holders(bookIds: number[]) {
  return [
    {
      holders: bookIds.map((bookId) => ({
        book_id: bookId,
        reference_id: bookId,
        format: null,
        same_location: false,
        same_partial_md5: true,
      })),
    },
  ];
}

async function pick(files: File[]) {
  const { result } = renderHookWithProviders(() =>
    useKoreaderHighlightImport(),
  );
  act(() => result.current.choose(files));
  await waitFor(() => expect(result.current.rows).not.toBeNull());
  return result;
}

/** One keyable mark at a position, highlighted at `time`. */
function mark(time: string, at: string) {
  return {
    pos0: `/p[${at}]`,
    pos1: `/p[${at}]/text().9`,
    text: "a line",
    note: null,
    chapter: null,
    page: null,
    highlightedAt: time,
  };
}

describe("importing KOReader highlights", () => {
  it("sends the marks to the one book holding the file", async () => {
    const api = mockApi();
    api.on("/api/books/file-holders", { body: holders([7]) }, "POST");
    api.on(
      "/api/books/7/highlights/koreader",
      { body: { created: 1, updated: 0, unchanged: 0, left_deleted: 1 } },
      "POST",
    );

    const result = await pick([sidecar()]);

    expect(
      api.lastCall("/api/books/7/highlights/koreader", "POST")?.body,
    ).toEqual({
      partial_md5: SIDECAR_DIGEST,
      highlights: [
        {
          pos0: "/body/p[1]/text().0",
          pos1: "/body/p[1]/text().9",
          text: "Fear is the mind-killer.",
          note: null,
          chapter: null,
          page: null,
          highlighted_at: "2026-03-01 22:15:09",
        },
      ],
    });
    expect(result.current.rows?.[0]?.outcome).toEqual({
      kind: "imported",
      created: 1,
      updated: 0,
      unchanged: 0,
      left_deleted: 1,
      oversized: 0,
    });
  });

  it("reports a file no visible book holds and sends nothing", async () => {
    const api = mockApi();
    api.on("/api/books/file-holders", { body: holders([]) }, "POST");

    const result = await pick([sidecar()]);

    expect(result.current.rows?.[0]?.outcome).toEqual({ kind: "unmatched" });
    expect(
      api.calls.filter((call) => call.url.includes("/highlights/")),
    ).toEqual([]);
  });

  it("splits a heavily marked book under the request's byte bound", () => {
    const long = {
      pos0: "/p[1]",
      pos1: "/p[2]",
      text: "\u00e9".repeat(10_000),
      note: "\u00e9".repeat(10_000),
      chapter: null,
      page: null,
      highlightedAt: null,
    };
    const chunks = requestChunks(Array.from({ length: 200 }, () => long));

    expect(chunks.length).toBeGreaterThan(1);
    expect(chunks.flat()).toHaveLength(200);
    for (const chunk of chunks)
      expect(
        new TextEncoder().encode(JSON.stringify(chunk)).length,
      ).toBeLessThanOrEqual(BYTES_PER_REQUEST);
  });

  it("keeps the marks per request at the schema's bound", () => {
    const highlights = propertiesOf("KoreaderImportIn")["highlights"]!;

    expect(HIGHLIGHTS_PER_REQUEST).toBe(boundOf(highlights, "maxItems"));
  });

  it("keeps two marks of one second in one request across the count bound", () => {
    const marks = [
      ...Array.from({ length: 4999 }, (_, index) =>
        mark(`unique ${index}`, String(index)),
      ),
      mark("2026-03-01 22:15:09", "a"),
      mark("2026-03-01 22:15:09", "b"),
    ];

    const chunks = requestChunks(marks);

    const holding = chunks.filter((chunk) =>
      chunk.some((wire) => wire.highlighted_at === "2026-03-01 22:15:09"),
    );
    expect(holding).toHaveLength(1);
    expect(chunks.flat()).toHaveLength(5001);
  });

  it("refuses a sidecar past the parser's bound without reading it", async () => {
    mockApi();
    const file = sidecar();
    Object.defineProperty(file, "size", { value: MAX_SOURCE_LENGTH + 1 });
    // Every way a `File` hands over its bytes, so a refactor reading by
    // another one before the size check reds here as a `text()` read does.
    const reads = ["text", "arrayBuffer", "bytes", "stream", "slice"].map(
      (way) => {
        const spy = vi.fn<() => unknown>();
        Object.defineProperty(file, way, { value: spy });
        return [way, spy] as const;
      },
    );

    const result = await pick([file]);

    expect(result.current.rows?.[0]?.outcome).toEqual({ kind: "too-large" });
    expect(
      reads.filter(([, spy]) => spy.mock.calls.length > 0).map(([way]) => way),
    ).toEqual([]);
  });

  it("does not guess between two books holding the file", async () => {
    const api = mockApi();
    api.on("/api/books/file-holders", { body: holders([7, 8]) }, "POST");

    const result = await pick([sidecar()]);

    expect(result.current.rows?.[0]?.outcome).toEqual({ kind: "ambiguous" });
    expect(
      api.calls.filter((call) => call.url.includes("/highlights/")),
    ).toEqual([]);
  });
});

/**
 * Let a state that must not change have its chance to, after a positive wait
 * says the answer it would change on has landed. TanStack tells its observers
 * on a zero delay timer rather than at once, so reading straight after the
 * event would pass whatever the hook does next; a zero delay turn queued
 * behind that timer runs after it, and waits on no wall clock.
 */
function letObserversHear(): Promise<void> {
  return act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
}

/** How many times the vocabularies list was asked for. */
function listCalls(api: MockApi): number {
  return api.calls.filter(
    (call) =>
      call.method === "GET" && call.url.endsWith("/api/settings/vocabularies"),
  ).length;
}

describe("useVocabularies", () => {
  const IDLE: VocabularyOut = {
    scheme: "gnd",
    name: "GND subjects",
    licence: "CC0-1.0",
    copyable: true,
    entries: 5,
    fetched_at: "2026-11-20T10:00:00",
    released: "2026-11-01T00:00:00",
    progress: null,
  };
  const LOADING: VocabularyOut = {
    ...IDLE,
    progress: { phase: "loading", done: 1, total: 4, error: null },
  };

  afterEach(() => vi.useRealTimers());

  it("asks for the list again while a load runs, and stops once it ends", async () => {
    // Only the interval the poll runs on; `vi.waitFor` keeps real timers.
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const api = mockApi();
    const lists = [LOADING, IDLE];
    api.on(
      "/api/settings/vocabularies",
      () => ({ body: [lists.shift() ?? IDLE] }),
      "GET",
    );
    const { result } = renderHookWithProviders(() => useVocabularies(true));
    await vi.waitFor(() =>
      expect(result.current.vocabularies[0]?.progress?.phase).toBe("loading"),
    );

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    await vi.waitFor(() =>
      expect(result.current.vocabularies[0]?.progress).toBeNull(),
    );
    act(() => {
      vi.advanceTimersByTime(10000);
    });

    expect(listCalls(api)).toBe(2);
  });

  it("starts a download and reads the list again to show it queued", async () => {
    const api = mockApi();
    let started = false;
    api.on(
      "/api/settings/vocabularies",
      () => ({
        body: [
          started
            ? {
                ...IDLE,
                progress: {
                  phase: "queued",
                  done: 0,
                  total: null,
                  error: null,
                },
              }
            : IDLE,
        ],
      }),
      "GET",
    );
    api.on(
      "/api/settings/vocabularies/gnd/download",
      () => {
        started = true;
        return { status: 202, body: IDLE };
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useVocabularies(true));
    await waitFor(() => expect(result.current.vocabularies).toHaveLength(1));

    act(() => result.current.download("gnd"));

    await waitFor(() =>
      expect(result.current.vocabularies[0]?.progress?.phase).toBe("queued"),
    );
  });

  it("stays starting until the list answers with the load queued", async () => {
    const api = mockApi();
    const queued: VocabularyOut = {
      ...IDLE,
      progress: { phase: "queued", done: 0, total: null, error: null },
    };
    const held = heldOpen();
    api.on(
      "/api/settings/vocabularies",
      () => (listCalls(api) === 1 ? { body: [IDLE] } : held.respond()),
      "GET",
    );
    api.on(
      "/api/settings/vocabularies/gnd/download",
      { status: 202, body: queued },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useVocabularies(true));
    await waitFor(() => expect(result.current.vocabularies).toHaveLength(1));

    act(() => result.current.download("gnd"));
    await waitFor(() => expect(listCalls(api)).toBe(2));
    await letObserversHear();
    expect(result.current.isStarting).toBe(true);

    held.release({ body: [queued] });
    await waitFor(() => expect(result.current.isStarting).toBe(false));
    expect(result.current.vocabularies[0]?.progress?.phase).toBe("queued");
  });

  it("drops a refused start once the list shows that vocabulary loading", async () => {
    const api = mockApi();
    const lists = [IDLE, LOADING];
    api.on(
      "/api/settings/vocabularies",
      () => ({ body: [lists.shift() ?? LOADING] }),
      "GET",
    );
    api.on(
      "/api/settings/vocabularies/gnd/download",
      {
        status: 409,
        body: { detail: "gnd: a download is already under way" },
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useVocabularies(true));
    await waitFor(() => expect(result.current.vocabularies).toHaveLength(1));

    act(() => result.current.download("gnd"));
    await waitFor(() =>
      expect(result.current.vocabularies[0]?.progress?.phase).toBe("loading"),
    );
    await letObserversHear();

    expect(result.current.error).toBeNull();
  });

  it("asks nothing of a member, for whom both routes are refused", () => {
    const api = mockApi();
    renderHookWithProviders(() => useVocabularies(false));
    expect(listCalls(api)).toBe(0);
  });
});

/**
 * `useHarvestImport`'s one rule a card test cannot see: the apply harvests the
 * set the preview read, and a blank set is no set at all.
 */
describe("which set a harvest asks the repository for", () => {
  const HARVEST_PREVIEW: HarvestPreviewOut = {
    already_held: 0,
    deleted: 0,
    metadata_format: "marcxml",
    metadata_prefix: "marc21",
    pages_read: 1,
    readable: 2,
    records_seen: 2,
    repository_name: null,
    skipped: 0,
    total_records: 2,
    truncated: false,
  };
  const HARVESTED: HarvestResultOut = {
    created: 2,
    deleted: 0,
    harvest_id: 1,
    headings_pending: 0,
    matched: 0,
    metadata_format: "marcxml",
    metadata_prefix: "marc21",
    pages_read: 1,
    records_seen: 2,
    rows_read: 2,
    skipped: 0,
    statuses_updated: 0,
    truncated: false,
  };

  const REPOSITORY = "https://repository.example/oai";

  const CUT_SHORT: ResumableHarvestOut = {
    harvest_id: 4,
    started_at: "2026-11-20T10:00:00",
    set_spec: "theses",
    metadata_format: "marcxml",
    records_seen: 10000,
  };

  /** A repository whose last run was `resumable`: none by default. */
  function stubHarvest(resumable: ResumableHarvestOut | null = null): MockApi {
    const api = mockApi();
    api.on("/api/imports/harvest", { body: HARVESTED }, "POST");
    api.on("/api/imports/harvest/preview", { body: HARVEST_PREVIEW }, "POST");
    api.on("/api/imports/harvest/resumable", { body: resumable }, "GET");
    return api;
  }

  it("carries on from the run cut short in the preview, naming no set", async () => {
    // The run's own set is read again server side; one sent beside it is refused.
    const api = stubHarvest(CUT_SHORT);
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );
    await waitFor(() => expect(result.current.resumable).not.toBeNull());

    await act(async () => result.current.carryOn());
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    expect(queryOf(api, "/api/imports/harvest/preview")).toEqual({
      continues: "4",
    });
  });

  it("carries on from the run cut short in the apply as well, naming no set", async () => {
    const api = stubHarvest(CUT_SHORT);
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );
    await waitFor(() => expect(result.current.resumable).not.toBeNull());

    await act(async () => result.current.carryOn());
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(queryOf(api, "/api/imports/harvest")).toEqual({
      repository: REPOSITORY,
      continues: "4",
    });
  });

  it("asks for the typed set, trimmed, in the preview and the apply", async () => {
    const api = stubHarvest();
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );

    await act(async () => result.current.read("  theses "));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(queryOf(api, "/api/imports/harvest/preview")).toEqual({
      set_spec: "theses",
    });
    expect(queryOf(api, "/api/imports/harvest")).toEqual({
      repository: REPOSITORY,
      set_spec: "theses",
    });
  });

  it("reads every book's suggested headings again once the harvest lands", async () => {
    // A harvest raises suggestions on books it does not name to this tab, and
    // no catalogue write moves them, so a book page an admin saw within the
    // cache's half minute would otherwise still say it had none.
    const api = stubHarvest();
    api.on("/api/books/7/pending-headings", { body: [] }, "GET");
    const pendingReads = () =>
      api.calls.filter((call) => call.url.endsWith("/pending-headings")).length;
    const { result } = renderHookWithProviders(() => ({
      harvest: useHarvestImport(REPOSITORY),
      book: useBookPendingHeadings(7, true),
    }));
    await waitFor(() => expect(pendingReads()).toBe(1));

    await act(async () => result.current.harvest.read(""));
    await waitFor(() => expect(result.current.harvest.preview).not.toBeNull());
    await act(async () => result.current.harvest.confirm());
    await waitFor(() => expect(result.current.harvest.result).not.toBeNull());

    await waitFor(() => expect(pendingReads()).toBe(2));
  });

  it("sends no set at all when the field is blank", async () => {
    const api = stubHarvest();
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );

    await act(async () => result.current.read("   "));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    expect(queryOf(api, "/api/imports/harvest/preview")).toEqual({});
  });

  it("harvests nothing before a preview", async () => {
    const api = stubHarvest();
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );

    await act(async () => result.current.confirm());

    expect(lastTo(api, "/api/imports/harvest")).toBeUndefined();
  });

  it("discards a preview when the stored address changes, and harvests nothing", async () => {
    const api = stubHarvest();
    let repository: string | null = REPOSITORY;
    const { result, rerender } = renderHookWithProviders(() =>
      useHarvestImport(repository),
    );
    await act(async () => result.current.read(""));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    repository = "https://another.example/oai";
    rerender();
    await act(async () => result.current.confirm());

    expect(result.current.preview).toBeNull();
    expect(lastTo(api, "/api/imports/harvest")).toBeUndefined();
  });

  it("names the address the preview was read under in the apply", async () => {
    const api = stubHarvest();
    const { result } = renderHookWithProviders(() =>
      useHarvestImport(REPOSITORY),
    );

    await act(async () => result.current.read(""));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.result).not.toBeNull());

    expect(queryOf(api, "/api/imports/harvest")).toEqual({
      repository: REPOSITORY,
    });
  });

  it("drops the preview and asks the settings again when another repository is stored", async () => {
    const api = stubHarvest();
    api.on("/api/settings", { body: {} }, "GET");
    api.on(
      /\/api\/imports\/harvest(\?|$)/,
      {
        status: 409,
        body: { detail: { message: "changed", code: "repository_changed" } },
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => {
      useSettings();
      return useHarvestImport(REPOSITORY);
    });
    const settingsReads = () =>
      api.calls.filter(
        (call) => call.method === "GET" && call.url.endsWith("/api/settings"),
      ).length;
    await act(async () => result.current.read(""));
    await waitFor(() => expect(result.current.preview).not.toBeNull());
    const before = settingsReads();

    await act(async () => result.current.confirm());
    await waitFor(() => expect(result.current.harvestError).not.toBeNull());

    expect(result.current.preview).toBeNull();
    await waitFor(() => expect(settingsReads()).toBeGreaterThan(before));
  });

  it("discards a preview when the switch is turned off and on again", async () => {
    stubHarvest();
    let repository: string | null = REPOSITORY;
    const { result, rerender } = renderHookWithProviders(() =>
      useHarvestImport(repository),
    );
    await act(async () => result.current.read(""));
    await waitFor(() => expect(result.current.preview).not.toBeNull());

    repository = null;
    rerender();
    repository = REPOSITORY;
    rerender();

    expect(result.current.preview).toBeNull();
  });
});

/**
 * `useLabelSetup`'s saves feed the print dialog, which reads the same list
 * keys: without the answer written there, the dialog offers a deleted sheet
 * until a reload, and a plan cached for a changed sheet shows it as it was.
 */
describe("saving the label sheets and printers", () => {
  const OWN: LabelStockOut = {
    name: "Our spine sheet",
    page_width_mm: 210,
    page_height_mm: 297,
    columns: 5,
    rows: 13,
    label_width_mm: 38.1,
    label_height_mm: 21.2,
    left_mm: 4.7,
    top_mm: 10.9,
    pitch_across_mm: 40.6,
    pitch_down_mm: 21.2,
    corner_radius_mm: 1.5,
    symbology: "code128",
    per_sheet: 65,
    built_in: false,
  };
  const HALL = { name: "Hall printer", right_mm: 1, down_mm: 0 };

  it("leaves each answer where the dialog reads it and drops the cached plans", async () => {
    mockApi()
      .on("/api/labels/stocks", { body: [OWN] }, "PUT")
      .on("/api/labels/profiles", { body: [HALL] }, "PUT");
    const { result, queryClient } = renderHookWithProviders(() =>
      useLabelSetup(false),
    );
    const planKey = getPlanLabelsQueryKey({
      book_ids: [1],
      kind: "spine",
      stock: OWN.name,
      scheme: "ddc",
    });
    // Kept past the test client's zero gcTime, as a dialog's observer keeps it.
    queryClient.setQueryDefaults(planKey, { gcTime: Infinity });
    queryClient.setQueryData(planKey, { pages: 1 });
    // A card job names a sheet as a label job does.
    const cardPlanKey = getPlanCardsQueryKey({
      patron_ids: [7],
      stock: OWN.name,
    });
    queryClient.setQueryDefaults(cardPlanKey, { gcTime: Infinity });
    queryClient.setQueryData(cardPlanKey, { pages: 1 });

    act(() => result.current.saveStocks([OWN]));
    await waitFor(() =>
      expect(queryClient.getQueryData(getListLabelStocksQueryKey())).toEqual([
        OWN,
      ]),
    );
    act(() => result.current.saveProfiles([HALL]));
    await waitFor(() =>
      expect(
        queryClient.getQueryData(getListPrinterProfilesQueryKey()),
      ).toEqual([HALL]),
    );

    expect(queryClient.getQueryState(planKey)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(cardPlanKey)?.isInvalidated).toBe(true);
  });
});

/**
 * A card plan cached under the old name, or under none (a 409 the dialog
 * shows), would outlive the save that fixed it.
 */
describe("saving the library profile", () => {
  it("drops the cached card plans", async () => {
    const profile = {
      name: "Graz Town Library",
      opening_hours: null,
      time_zone: "Europe/Vienna",
    };
    mockApi().on("/api/library/profile", { body: profile }, "PUT");
    const { result, queryClient } = renderHookWithProviders(() =>
      useLibraryProfile(false),
    );
    const planKey = getPlanCardsQueryKey({
      patron_ids: [7],
      stock: "ID-1, A4",
    });
    queryClient.setQueryDefaults(planKey, { gcTime: Infinity });
    queryClient.setQueryData(planKey, { pages: 1 });
    let saved = false;

    act(() =>
      result.current.save(profile, () => {
        saved = true;
      }),
    );

    await waitFor(() => expect(saved).toBe(true));
    expect(queryClient.getQueryState(planKey)?.isInvalidated).toBe(true);
  });
});

describe("the patron field definitions", () => {
  it("drops every cached patron record and search when a field is renamed", async () => {
    // A record and a search row draw each value under its field's name, so a
    // rename left cached shows a label that no longer exists.
    mockApi()
      .on("/api/patrons/fields", { body: [{ id: 3, name: "School class" }] })
      .on("/api/patrons/fields/3", { body: { id: 3, name: "Class" } }, "PATCH");
    const { result, queryClient } = renderHookWithProviders(() =>
      usePatronFieldDefinitions(true),
    );
    const recordKey = getGetPatronQueryKey(7);
    const searchKey = getSearchPatronsQueryKey({ q: "love" });
    for (const key of [recordKey, searchKey]) {
      // Kept past the test client's zero gcTime, as a page's observer keeps it.
      queryClient.setQueryDefaults(key, { gcTime: Infinity });
      queryClient.setQueryData(key, {});
    }
    await waitFor(() => expect(result.current.fields).toHaveLength(1));

    const renamed = vi.fn<() => void>();
    act(() =>
      result.current.rename(3, "Class", {
        onSuccess: renamed,
        onError: vi.fn<(error: unknown) => void>(),
      }),
    );
    await waitFor(() => expect(renamed).toHaveBeenCalled());

    expect(queryClient.getQueryState(recordKey)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(searchKey)?.isInvalidated).toBe(true);
  });
});

// The hook raises the toast, so it renders under a ToastProvider, which the
// hook render helper does not carry.
function UndoesBatchSeven() {
  const undo = useImportBatchUndo(true);
  return <button onClick={() => undo.trash(7)}>undo</button>;
}

async function undoBatchSeven(answer: object) {
  const api = mockApi();
  api.on("/api/imports/batches", { body: [] });
  api.on("/api/books/import-batches/7", { body: answer }, "DELETE");
  renderWithProviders(
    <ToastProvider>
      <UndoesBatchSeven />
    </ToastProvider>,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "undo" }));
}

/** The toast after an import is undone (`useImportBatchUndo`). */
describe("undoing an import", () => {
  it("names the copies it left because they are out on loan", async () => {
    await undoBatchSeven({ updated: 2, unchanged: 1, skipped: 0 });

    expect(
      await screen.findByText(
        "2 books moved to the trash, 1 left because out on loan.",
      ),
    ).toBeInTheDocument();
  });

  it("says only what moved when nothing was out", async () => {
    await undoBatchSeven({ updated: 2, unchanged: 0, skipped: 0 });

    expect(
      await screen.findByText("2 books moved to the trash."),
    ).toBeInTheDocument();
  });
});
