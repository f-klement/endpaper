import { keepPreviousData } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "../../api/mutator";
import {
  useLeaveStation,
  useRedeemStation,
  useReportStation,
} from "../../api/generated/endpoints/stations/stations";
import { useListVisitBooksInfinite } from "../../api/generated/endpoints/visit/visit";
import type {
  PageVisitBookOut,
  UsbPrinter,
  UserOut,
  VisitBookOut,
} from "../../api/generated/model";
import {
  browserBrand,
  enrolmentSecret,
  keyRun,
  NO_KEYS,
  stationPreference,
  type BrowserBrand,
  USB_PRINTER_CLASS,
  usbPrinters,
  type UsbDeviceLike,
} from "../../lib/station";
import {
  catalogueParams,
  type CatalogueFilterValues,
} from "../components/CatalogueFilters";

/** The `code` a redemption refused under proxy auth carries: `routers/stations.py`. */
const UNDER_PROXY = "station_under_proxy";

/** Where joining stands: asking, refused (and why), or joined. */
export type Joining =
  | { state: "joining" }
  | { state: "noCode" }
  | { state: "notHttps" }
  | { state: "underProxy" }
  | { state: "refused" }
  | { state: "joined" };

/**
 * Spend the code in this address's fragment, once, and sign the station in.
 *
 * The fragment is dropped from the address before the request goes, so the
 * secret does not stay in the history or reach a bookmark. **Once per mount**,
 * because React may run an effect twice and a second redemption of one code is
 * refused: the first answer is the one that counts.
 */
export function useJoinStation(
  onSignIn: (user: UserOut, token: string) => void,
): Joining {
  const [secret] = useState(() => enrolmentSecret(window.location.hash));
  const [joining, setJoining] = useState<Joining>(
    secret === null ? { state: "noCode" } : { state: "joining" },
  );
  const asked = useRef(false);
  const redeem = useRedeemStation();
  const mutate = redeem.mutate;

  useEffect(() => {
    if (secret === null || asked.current) return;
    asked.current = true;
    window.history.replaceState(null, "", window.location.pathname);
    mutate(
      { data: { secret } },
      {
        onSuccess: (result) => {
          stationPreference.write(result.label);
          onSignIn(result.user, result.access_token);
          setJoining({ state: "joined" });
        },
        onError: (error) => setJoining(refusal(error)),
      },
    );
  }, [secret, mutate, onSignIn]);

  return joining;
}

/** Why a redemption was refused. Both server refusals that are not the code's are 409. */
function refusal(error: unknown): Joining {
  if (!(error instanceof ApiError) || error.status !== 409)
    return { state: "refused" };
  return error.code === UNDER_PROXY
    ? { state: "underProxy" }
    : { state: "notHttps" };
}

export interface UseLeaveStationResult {
  leave: () => void;
  isLeaving: boolean;
  error: unknown;
}

/**
 * The station ending itself. On success the token and every cached answer go
 * through `onLeft`, which is the session's own sign out, and then the marker.
 *
 * **The session is ended by its owner, never here**: `useSession` is the one
 * module that writes it, so the cache it clears on an identity change cannot
 * be skipped by a caller that forgot to (`houseRules.test.ts`). The token
 * first, so the frame between the two writes draws the ended station, which
 * calls nothing, rather than the full shell under a revoked token.
 */
export function useLeave(onLeft: () => void): UseLeaveStationResult {
  const leave = useLeaveStation({
    mutation: {
      onSuccess: () => {
        onLeft();
        stationPreference.write(null);
      },
    },
  });
  return {
    leave: () => leave.mutate(),
    isLeaving: leave.isPending,
    error: leave.error,
  };
}

/** How many records one page of the catalogue in the building holds. */
export const VISIT_PAGE_SIZE = 24;

/** What the station's Catalogue mode asks for: a search, the shared filters, and copies in. */
export interface VisitSearch {
  query: string;
  filters: CatalogueFilterValues;
  /** Only the titles with a copy on the shelves now. */
  copyIn: boolean;
}

export interface UseVisitCatalogueResult {
  /** Every page fetched so far, flattened, in order. */
  books: VisitBookOut[];
  total: number;
  /** True while the first page is on its way, not while a later one is. */
  isLoading: boolean;
  error: unknown;
  /** True when the server said there is no catalogue in the building: library mode is off. */
  isClosed: boolean;
  hasMore: boolean;
  isLoadingMore: boolean;
  loadMore: () => void;
}

/**
 * The catalogue in the building, page by page, accumulating, as
 * `PublicCataloguePage/hooks.ts` pages the published one and for its reasons:
 * an infinite query so "Show more" adds, `keepPreviousData` so the list holds
 * still while a search runs.
 *
 * **No `staleTime`**, unlike the public hooks: a checkout at this station's own
 * desk changes a title's copies in, and opening the mode again asks again
 * rather than showing a count from before the loan.
 */
export function useVisitCatalogue({
  query,
  filters,
  copyIn,
}: VisitSearch): UseVisitCatalogueResult {
  const result = useListVisitBooksInfinite(
    {
      q: query || undefined,
      ...catalogueParams(filters),
      copy_in: copyIn || undefined,
      page_size: VISIT_PAGE_SIZE,
    },
    {
      query: {
        initialPageParam: 1,
        placeholderData: keepPreviousData,
        // A 404 is library mode being off, which a retry will not change.
        retry: false,
        getNextPageParam: nextVisitPage,
      },
    },
  );
  const pages = result.data?.pages ?? [];
  return {
    books: pages.flatMap((page) => page.items),
    total: pages[0]?.total ?? 0,
    isLoading: result.isLoading,
    error: result.error,
    isClosed: result.error instanceof ApiError && result.error.status === 404,
    hasMore: result.hasNextPage,
    isLoadingMore: result.isFetchingNextPage,
    loadMore: () => void result.fetchNextPage(),
  };
}

/** The next page while the pages so far fall short of the total; `undefined` stops. */
function nextVisitPage(
  lastPage: PageVisitBookOut,
  allPages: PageVisitBookOut[],
): number | undefined {
  const loaded = allPages.reduce((count, page) => count + page.items.length, 0);
  return loaded < lastPage.total ? allPages.length + 1 : undefined;
}

/** How often a station reports itself at most, as the server stamps its last seen. */
const REPORT_EVERY_MS = 60_000;
/** The most cameras the server keeps a count of, as `StationReport` caps it. */
const MAX_CAMERAS = 16;

/** `navigator.userAgentData`, which only some browsers offer and the DOM types omit. */
interface AgentData {
  userAgentData?: { brands?: readonly BrowserBrand[] };
}

/** What is used of `navigator.usb`, which Chromium alone offers and the DOM types omit. */
interface WebUsb {
  getDevices(): Promise<UsbDeviceLike[]>;
  requestDevice(options: {
    filters: { classCode: number }[];
  }): Promise<UsbDeviceLike>;
}

/** `navigator.usb` where the browser offers it. */
function webUsb(): WebUsb | undefined {
  return (navigator as { usb?: WebUsb }).usb;
}

/** How many cameras the browser lists, or null where it lists nothing or refuses. */
async function cameraCount(): Promise<number | null> {
  try {
    const devices = await navigator.mediaDevices?.enumerateDevices();
    if (devices === undefined) return null;
    const cameras = devices.filter((device) => device.kind === "videoinput");
    return Math.min(cameras.length, MAX_CAMERAS);
  } catch {
    return null;
  }
}

/** The USB printers this browser was granted, or null where it offers no WebUSB or refuses. */
async function grantedUsbPrinters(): Promise<UsbPrinter[] | null> {
  const usb = webUsb();
  if (usb === undefined) return null;
  try {
    return usbPrinters(await usb.getDevices());
  } catch {
    return null;
  }
}

/** A station's report, and the one thing it does on an admin's say. */
export interface UseStationReportResult {
  /**
   * Opens the browser's chooser for a USB printer and reports what it then
   * holds; null where the browser offers no WebUSB. Called straight from a
   * press, since the chooser opens only on a user gesture.
   */
  findUsbPrinter: (() => void) | null;
}

/**
 * The station telling the admin what it is: its browser, cameras and granted
 * USB printers once on load, and again after wedge input, **at most once a
 * minute**, so a scanner reading a shelf sends one report rather than one per
 * book. A USB printer picked in the chooser is reported at once.
 *
 * Evidence for the admin's register and nothing else; a refused report says
 * nothing to the person scanning, so it is sent with `mutate` and forgotten.
 */
export function useStationReport(): UseStationReportResult {
  const send = useReportStation().mutate;
  const reportNow = useRef<() => void>(() => {});

  useEffect(() => {
    let lastSent = Number.NEGATIVE_INFINITY;
    let waiting: ReturnType<typeof setTimeout> | undefined;
    let run = NO_KEYS;
    let wedgeSeen = false;

    const report = () => {
      clearTimeout(waiting);
      waiting = undefined;
      lastSent = Date.now();
      const wedgeInput = wedgeSeen;
      wedgeSeen = false;
      const agent = (navigator as AgentData).userAgentData;
      void Promise.all([cameraCount(), grantedUsbPrinters()]).then(
        ([cameras, usb]) =>
          send({
            data: {
              browser: browserBrand(agent?.brands),
              cameras,
              usb_printers: usb,
              wedge_input: wedgeInput,
            },
          }),
      );
    };
    const onKey = (event: KeyboardEvent) => {
      run = keyRun(run, event.key, Date.now());
      if (!run.wedge) return;
      wedgeSeen = true;
      waiting ??= setTimeout(
        report,
        Math.max(0, lastSent + REPORT_EVERY_MS - Date.now()),
      );
    };

    reportNow.current = report;
    report();
    // The capture phase, so a field that stops the key from bubbling still lets it be seen.
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      clearTimeout(waiting);
      reportNow.current = () => {};
    };
  }, [send]);

  const usb = webUsb();
  return {
    findUsbPrinter:
      usb === undefined
        ? null
        : () => {
            usb
              .requestDevice({ filters: [{ classCode: USB_PRINTER_CLASS }] })
              .then(
                () => reportNow.current(),
                // Closing the chooser with nothing picked refuses; nothing changed.
                () => {},
              );
          },
  };
}
