/**
 * A picked file turned into the JPEG a welcome image is uploaded as.
 *
 * **Shrunk in the browser so a phone's photo fits the upload cap.** A 12 to 50
 * megapixel photo can be over 5 MB, so it is drawn no larger than 3840 on its
 * longer edge and encoded as JPEG at 0.92, or lower where that is still over
 * the cap, and refused where nothing fits. Its EXIF orientation is applied,
 * and anything this browser can decode (HEIC on Safari) arrives as a JPEG.
 * The server decodes and re-encodes whatever arrives regardless, so this is
 * for the cap, never for safety.
 *
 * It takes a `Blob`, which is what a file input hands over: nothing here can
 * receive a camera frame, and the house rule on encoders holds it to that.
 * The preview is the same pixels read back as a `data:` URL, because the CSP
 * allows `data:` in an `<img>` and refuses `blob:`.
 */

/** The longer edge, at most, in pixels: the server's own bound. */
export const LONGEST_EDGE = 3840;

/**
 * The largest upload the server takes, in bytes: `MAX_UPLOAD_BYTES` in
 * `backend/config.py`, which answers 413 over it.
 */
export const UPLOAD_CAP_BYTES = 5 * 1024 * 1024;

/**
 * The qualities tried in turn until the JPEG fits the cap. Nearly every
 * picture goes at the first; the lower ones are for a large picture full of
 * fine detail, which can pass the cap at the first.
 */
const QUALITIES: readonly number[] = [0.92, 0.8, 0.6];

/**
 * What a picture's transparent parts become. A JPEG has no alpha and a
 * cleared canvas is transparent black, so without this a logo on a
 * transparent background arrives on black.
 */
const UNDER_TRANSPARENCY = "#ffffff";

/** A picture still over the cap at the lowest quality. */
export class ImageTooLarge extends Error {
  constructor() {
    super("over the upload cap at every quality");
    this.name = "ImageTooLarge";
  }
}

export interface ShrunkImage {
  /** The bytes to upload. */
  jpeg: Blob;
  /** The same bytes, for an `<img>`. */
  dataUrl: string;
  width: number;
  height: number;
}

/**
 * The size an image is drawn at: unchanged when it fits, otherwise scaled down
 * until the longer edge is `LONGEST_EDGE`, each side at least one pixel.
 */
export function shrunkSize(
  width: number,
  height: number,
): { width: number; height: number } {
  const scale = Math.min(1, LONGEST_EDGE / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

function asDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result)));
    reader.addEventListener("error", () =>
      reject(reader.error ?? new Error("unreadable")),
    );
    reader.readAsDataURL(blob);
  });
}

/**
 * The canvas as a JPEG at the first quality that fits the cap.
 *
 * **Each quality is tried only once the one above it failed**, since nearly
 * every picture fits at the first and an encode at 3840 is the costly step.
 * Recursive rather than a loop: at most three encodes of one canvas are not a
 * walk over work, and any await in a loop is what the lint rule reads as one,
 * and one on a parameter is what the house rule in
 * `tests/lib/bulkWrite.test.ts` does.
 */
async function underTheCap(
  canvas: OffscreenCanvas,
  qualities: readonly number[] = QUALITIES,
): Promise<Blob> {
  const [quality, ...lower] = qualities;
  if (quality === undefined) throw new ImageTooLarge();
  const jpeg = await canvas.convertToBlob({ type: "image/jpeg", quality });
  return jpeg.size <= UPLOAD_CAP_BYTES ? jpeg : underTheCap(canvas, lower);
}

/**
 * Decode, shrink and encode one picked file. Rejects where this browser cannot
 * decode it, which the editor reports rather than uploading the file as it is,
 * and with `ImageTooLarge` where no quality fits the cap, so the admin hears
 * it before framing a picture the server would refuse.
 */
export async function shrinkImage(file: Blob): Promise<ShrunkImage> {
  const bitmap = await createImageBitmap(file, {
    imageOrientation: "from-image",
  });
  try {
    const { width, height } = shrunkSize(bitmap.width, bitmap.height);
    const canvas = new OffscreenCanvas(width, height);
    const context = canvas.getContext("2d");
    if (context === null) throw new Error("no 2d context");
    context.fillStyle = UNDER_TRANSPARENCY;
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0, width, height);
    const jpeg = await underTheCap(canvas);
    return { jpeg, dataUrl: await asDataUrl(jpeg), width, height };
  } finally {
    bitmap.close();
  }
}
