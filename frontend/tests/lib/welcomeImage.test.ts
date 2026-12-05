/**
 * Tests for src/lib/welcomeImage.ts.
 *
 * The size a picked picture is drawn at, over a grid of shapes, and the decode
 * and encodes it makes. A test DOM has neither `createImageBitmap` nor
 * `OffscreenCanvas`, so both are stood in on the global, recording what they
 * were asked.
 */

import { describe, expect, it, vi } from "vitest";

import {
  ImageTooLarge,
  LONGEST_EDGE,
  shrinkImage,
  shrunkSize,
  UPLOAD_CAP_BYTES,
} from "../../src/lib/welcomeImage";

/** Sides from 1 to 12000, so shapes up to 12000:1 either way. */
const SIDES = [1, 9, 640, 3000, 3840, 3841, 6000, 8192, 12000];

describe("shrunkSize", () => {
  it("never draws a side over the longest edge", () => {
    for (const width of SIDES) {
      for (const height of SIDES) {
        const size = shrunkSize(width, height);
        expect(Math.max(size.width, size.height)).toBeLessThanOrEqual(
          LONGEST_EDGE,
        );
        expect(Math.min(size.width, size.height)).toBeGreaterThanOrEqual(1);
      }
    }
  });

  it("keeps the shape to within the rounding of one pixel", () => {
    for (const width of SIDES) {
      for (const height of SIDES) {
        const size = shrunkSize(width, height);
        // Each side is rounded by at most half a pixel, which moves the ratio
        // by under two pixels over each side once both are two or more. A
        // side floored to one pixel is the exception: only a strip meets it.
        if (Math.min(size.width, size.height) === 1) continue;
        const drift = Math.abs(
          (size.width / size.height) * (height / width) - 1,
        );
        expect(drift).toBeLessThanOrEqual(2 / size.width + 2 / size.height);
      }
    }
  });

  it("leaves a picture that already fits at its own size", () => {
    expect(shrunkSize(3840, 2160)).toEqual({ width: 3840, height: 2160 });
    expect(shrunkSize(640, 480)).toEqual({ width: 640, height: 480 });
  });

  it("brings the longer edge of a larger one to exactly the bound", () => {
    expect(shrunkSize(8000, 6000)).toEqual({ width: 3840, height: 2880 });
    expect(shrunkSize(3000, 12000)).toEqual({ width: 960, height: 3840 });
  });
});

interface Drawn {
  bitmapOptions: unknown;
  canvas: [number, number];
  drawn: unknown[];
  /** Each call on the context, by name, in order. */
  calls: string[];
  /** The fill style when the canvas was filled. */
  filled: unknown;
  /** Each encoding asked for, in order. */
  encoded: unknown[];
  closed: boolean;
}

/**
 * Stand in a decoder for a picture of the given size, recording each call.
 * `sizeAt`, when given, is the encoded size in bytes at each quality;
 * otherwise every encoding is the four bytes `jpeg`.
 */
function standIn(
  width: number,
  height: number,
  sizeAt?: (quality: number) => number,
): Drawn {
  const record: Drawn = {
    bitmapOptions: undefined,
    canvas: [0, 0],
    drawn: [],
    calls: [],
    filled: undefined,
    encoded: [],
    closed: false,
  };
  vi.stubGlobal(
    "createImageBitmap",
    async (_source: Blob, options: unknown) => {
      record.bitmapOptions = options;
      return {
        width,
        height,
        close: () => {
          record.closed = true;
        },
      };
    },
  );
  class FakeCanvas {
    constructor(w: number, h: number) {
      record.canvas = [w, h];
    }
    getContext() {
      const context = {
        fillStyle: "" as unknown,
        fillRect: () => {
          record.calls.push("fillRect");
          record.filled = context.fillStyle;
        },
        drawImage: (...args: unknown[]) => {
          record.calls.push("drawImage");
          record.drawn = args;
        },
      };
      return context;
    }
    async convertToBlob(options: { type: string; quality: number }) {
      record.encoded.push(options);
      const bytes = sizeAt ? new Uint8Array(sizeAt(options.quality)) : "jpeg";
      return new Blob([bytes], { type: "image/jpeg" });
    }
  }
  vi.stubGlobal("OffscreenCanvas", FakeCanvas);
  return record;
}

describe("shrinkImage", () => {
  it("applies the EXIF orientation and encodes a JPEG at 0.92", async () => {
    const record = standIn(8000, 6000);

    const shrunk = await shrinkImage(new Blob(["raw"]));

    expect(record.bitmapOptions).toEqual({ imageOrientation: "from-image" });
    expect(record.encoded).toEqual([{ type: "image/jpeg", quality: 0.92 }]);
    expect(record.canvas).toEqual([3840, 2880]);
    expect(record.drawn.slice(1)).toEqual([0, 0, 3840, 2880]);
    expect(shrunk).toMatchObject({ width: 3840, height: 2880 });
    expect(shrunk.jpeg.type).toBe("image/jpeg");
  });

  it("hands the same bytes back as a data URL, never a blob URL", async () => {
    // The CSP allows `data:` in an `<img>` and refuses `blob:`.
    standIn(100, 100);

    const shrunk = await shrinkImage(new Blob(["raw"]));

    expect(shrunk.dataUrl).toBe(`data:image/jpeg;base64,${btoa("jpeg")}`);
  });

  it("closes the decoded picture once it is encoded", async () => {
    const record = standIn(100, 100);

    await shrinkImage(new Blob(["raw"]));

    expect(record.closed).toBe(true);
  });

  it("rejects a picture this browser cannot decode", async () => {
    vi.stubGlobal("createImageBitmap", async () => {
      throw new DOMException("undecodable", "InvalidStateError");
    });

    await expect(shrinkImage(new Blob(["heic"]))).rejects.toThrow(
      "undecodable",
    );
  });

  it("paints white under the picture, so a transparent part is not black", async () => {
    // A JPEG has no alpha and a cleared canvas is transparent black.
    const record = standIn(100, 100);

    await shrinkImage(new Blob(["png"]));

    expect(record.calls).toEqual(["fillRect", "drawImage"]);
    expect(record.filled).toBe("#ffffff");
  });

  it("encodes again at a lower quality while the bytes are over the cap", async () => {
    const record = standIn(3840, 3840, (quality) =>
      quality > 0.8 ? UPLOAD_CAP_BYTES + 1 : UPLOAD_CAP_BYTES,
    );

    const shrunk = await shrinkImage(new Blob(["noisy"]));

    expect(record.encoded).toEqual([
      { type: "image/jpeg", quality: 0.92 },
      { type: "image/jpeg", quality: 0.8 },
    ]);
    expect(shrunk.jpeg.size).toBe(UPLOAD_CAP_BYTES);
  });

  it("rejects as too large a picture over the cap at every quality", async () => {
    const record = standIn(3840, 3840, () => UPLOAD_CAP_BYTES + 1);

    await expect(shrinkImage(new Blob(["noisy"]))).rejects.toBeInstanceOf(
      ImageTooLarge,
    );
    expect(record.encoded).toEqual(
      [0.92, 0.8, 0.6].map((quality) => ({ type: "image/jpeg", quality })),
    );
    expect(record.closed).toBe(true);
  });
});
