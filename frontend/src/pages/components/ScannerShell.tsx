/**
 * The half of the barcode scanner that needs no decoder: what the camera is
 * asked for, what counts as a book's barcode, and the frame the scanner is
 * drawn in.
 *
 * **Nothing here may import `@zxing/library`, statically or through a module
 * that does.** The decoder is most of a first load's script when it is in the
 * entry, and every page reaches this folder's barrel, so the barrel's scanner
 * is the lazy one below and the decoder arrives only when a camera opens.
 * `tests/firstLoad.test.ts` walks the static graph from `main.tsx` and reds on
 * any module that names the library.
 */
import {
  lazy,
  Suspense,
  type ComponentProps,
  type ComponentType,
  type ReactNode,
} from "react";

import { Icon } from "../../components";
import { useTranslation } from "../../i18n";
import { parseIsbn } from "../../lib/isbn";

/**
 * Is this barcode a book, and if so which one?
 *
 * Returns the canonical ISBN-13 or null. Delegating to the shared parser means
 * the check digit is verified, so a misread frame is discarded instead of
 * firing a lookup for a book that cannot exist, and an ISBN-10 ending in X is
 * accepted rather than silently ignored.
 */
export function readIsbnBarcode(text: string): string | null {
  return parseIsbn(text);
}

/**
 * What to ask the camera for.
 *
 * The resolution is the other half of why scanning was unreliable. Asking for
 * nothing gets whatever the browser defaults to, typically 640x480, and an
 * EAN-13 has 95 modules across it: at that width, held at a comfortable
 * distance, the bars land on well under a pixel each and no amount of decoding
 * effort recovers them. Asking for 1080p costs nothing when the camera cannot
 * do it, because `ideal` degrades instead of failing.
 *
 * `facingMode` is `ideal` rather than `exact` on purpose: `exact` fails outright
 * on a laptop with only a front camera, and a front camera that works beats a
 * rear camera that does not exist.
 */
export const CAMERA_CONSTRAINTS: MediaStreamConstraints = {
  video: {
    facingMode: { ideal: "environment" },
    width: { ideal: 1920 },
    height: { ideal: 1080 },
  },
};

/**
 * The black 4:3 box the camera's picture fills. Empty, it is what a page shows
 * while the decoder loads, so the page around it does not move when it arrives.
 */
export function ScannerFrame({ children }: { children?: ReactNode }) {
  return (
    <div className="relative w-full aspect-[4/3] bg-black rounded-xl overflow-hidden">
      {children}
    </div>
  );
}

/**
 * What stands in the frame when the reader's code will not load: the
 * connection dropped, or an update removed the old build's files.
 *
 * Drawn in place of the camera rather than thrown, because the nearest
 * boundary is the page's, which would replace the whole screen and a half
 * entered form with it, while the typed field beside the camera still works.
 */
function ReaderUnloaded() {
  const { t } = useTranslation();
  return (
    <ScannerFrame>
      <div className="absolute inset-0 flex items-center justify-center">
        <div className="text-center text-white p-4">
          <Icon name="camera" className="w-7 h-7 mx-auto mb-2 opacity-80" />
          <p className="font-medium">{t("scan.cameraUnavailable")}</p>
          <p className="text-sm text-paper-300 mt-1">
            {t("scan.cameraUnloaded")}
          </p>
        </div>
      </div>
    </ScannerFrame>
  );
}

/**
 * The reader's loader, answering `ReaderUnloaded` when the import fails.
 *
 * Exported for its test, which hands it a failing import: the real one cannot
 * be made to fail without a module double.
 */
export function orReaderUnloaded<P>(
  load: () => Promise<{ default: ComponentType<P> }>,
): () => Promise<{ default: ComponentType<P> }> {
  return () => load().catch(() => ({ default: ReaderUnloaded }));
}

const Reader = lazy(orReaderUnloaded(() => import("./BarcodeScanner")));

/**
 * The camera viewfinder, loaded on its first render.
 *
 * The `Suspense` is here rather than at each page that opens a camera, so no
 * page can forget it: without one the nearest boundary is the route's, and the
 * whole page would blank while the decoder loads.
 */
export default function LazyBarcodeScanner(
  props: ComponentProps<typeof Reader>,
) {
  return (
    <Suspense fallback={<ScannerFrame />}>
      <Reader {...props} />
    </Suspense>
  );
}
