import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  ApiError,
  clearPatronToken,
  hasLecternToken,
  onLecternPassEnded,
  setLecternToken,
} from "../../api/mutator";
import { useRedeemLectern } from "../../api/generated/endpoints/stations/stations";
import { useGetPublicLibraryProfile } from "../../api/generated/endpoints/library/library";
import {
  useAskWithATypedCard,
  useGetVisitPass,
  useListVisitNews,
} from "../../api/generated/endpoints/visit/visit";
import { useGetWelcomeScreen } from "../../api/generated/endpoints/welcome/welcome";
import type {
  LecternPassOut,
  LibraryProfile,
  PublicNewsItemOut,
  WelcomeScreen,
} from "../../api/generated/model";
import { isMistypedCard } from "../../lib/accession";
import { enrolmentSecret, stationPreference } from "../../lib/station";
import {
  IDLE_RESET_MS,
  LECTERN_PATRON_CAP_MS,
  LECTERN_PATRON_IDLE_MS,
  STILL_THERE_MS,
  VISIT_PATH,
  lecternPreference,
} from "../../lib/visit";
import { useIdleTimer } from "../hooks";

/** The `code` a redemption refused under proxy auth carries: `routers/stations.py`. */
const UNDER_PROXY = "station_under_proxy";

/** Where joining stands: asking, refused (and why), or joined. */
export type LecternJoining =
  | { state: "joining" }
  | { state: "noCode" }
  | { state: "notHttps" }
  | { state: "underProxy" }
  | { state: "refused" }
  | { state: "joined" };

/**
 * Spend the code in this address's fragment, once, and keep the Lectern's
 * token and name, leaving nothing of whoever used this browser before.
 *
 * The fragment is dropped from the address before the request goes, so the
 * secret does not stay in the history. **Once per mount**, for the reason
 * `useJoinStation` gives: a second redemption of one code is refused.
 */
export function useJoinLectern(): LecternJoining {
  const [secret] = useState(() => enrolmentSecret(window.location.hash));
  const [joining, setJoining] = useState<LecternJoining>(
    secret === null ? { state: "noCode" } : { state: "joining" },
  );
  const asked = useRef(false);
  const queryClient = useQueryClient();
  const mutate = useRedeemLectern().mutate;

  useEffect(() => {
    if (secret === null || asked.current) return;
    asked.current = true;
    window.history.replaceState(null, "", window.location.pathname);
    mutate(
      { data: { secret } },
      {
        // The token before the marker, so the frame between the two writes
        // draws the Lectern with a token rather than a pass ended screen.
        onSuccess: (result) => {
          setLecternToken(result.access_token);
          // What an admin signed in here left behind: their cached answers, a
          // station's marker. The token and the account go in `setLecternToken`,
          // the cover cookie in the server's answer.
          queryClient.clear();
          stationPreference.write(null);
          lecternPreference.write(result.label);
          setJoining({ state: "joined" });
        },
        onError: (error) => setJoining(refusal(error)),
      },
    );
  }, [secret, mutate, queryClient]);

  return joining;
}

/** Why a redemption was refused. Both server refusals that are not the code's are 409. */
function refusal(error: unknown): LecternJoining {
  if (!(error instanceof ApiError) || error.status !== 409)
    return { state: "refused" };
  return error.code === UNDER_PROXY
    ? { state: "underProxy" }
    : { state: "notHttps" };
}

/**
 * Whether the Lectern's pass has ended: no token is held, or a request under
 * `/visit` was answered 401 (`api/mutator.ts` drops the token and says so).
 * The cache goes with it, so nothing a visitor searched outlives the screen.
 */
export function usePassEnded(): boolean {
  const queryClient = useQueryClient();
  const [ended, setEnded] = useState(() => !hasLecternToken());

  useEffect(
    () =>
      onLecternPassEnded(() => {
        // A patron signed in at it too: the panel that would sign them out
        // is gone with the Lectern's screen.
        clearPatronToken();
        queryClient.clear();
        setEnded(true);
      }),
    [queryClient],
  );

  return ended;
}

/** How often an untouched Lectern asks after its pass, so a revoked one says so unprompted. */
const PASS_POLL_MS = 5 * 60_000;

/** The Lectern's name and when its pass ends, for the staff line; undefined until answered. */
export function useLecternPass(): LecternPassOut | undefined {
  return useGetVisitPass({
    query: { retry: false, refetchInterval: PASS_POLL_MS },
  }).data;
}

/**
 * Clear the Lectern for the next visitor after `IDLE_RESET_MS` without input:
 * the query cache, the search, the filters and any half typed field, the
 * scroll, and the address back to `/visit`.
 *
 * Returns which visitor this is, for the screen's `key`: **a remount is what
 * clears the typing**, since every field keeps its own state and a list of
 * them to reset would miss the next one added. And `clear`, the same reset
 * at once: a patron's panel runs it when its own idle signs them out, since a
 * patron who walked away is a visitor who walked away (826 phase 5).
 *
 * A patron still signed in loses their token here too, for a sign out the
 * network has not yet answered: the next visitor is never them.
 */
export function useClearBetweenVisitors(): {
  visitor: number;
  clear: () => void;
} {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [visitor, setVisitor] = useState(0);

  const clear = () => {
    clearPatronToken();
    queryClient.clear();
    setVisitor((count) => count + 1);
    window.scrollTo(0, 0);
    navigate(VISIT_PATH, { replace: true });
  };
  useIdleTimer(clear, IDLE_RESET_MS);

  return { visitor, clear };
}

/**
 * A signed in patron's watch at a Lectern, from the sign in: after
 * `LECTERN_PATRON_IDLE_MS` untouched it asks whether they are still there,
 * any touch or key answers yes, and `walkedAway` runs `STILL_THERE_MS` later
 * unanswered; `capped` runs `LECTERN_PATRON_CAP_MS` after the sign in however
 * used. Two callbacks because only a patron who walked away takes the
 * Lectern's reset with them: a capped one is still standing at it.
 * Whether it is asking, for the panel to draw the question.
 *
 * Mounted only while signed in, so its clocks start at the sign in.
 */
export function useLecternPatronIdle(
  walkedAway: () => void,
  capped: () => void,
): boolean {
  const ended = useEffectEvent(walkedAway);
  const cap = useEffectEvent(capped);
  const [asking, setAsking] = useState(false);

  useIdleTimer(() => setAsking(true), LECTERN_PATRON_IDLE_MS, {
    armAtOnce: true,
    onTouch: () => setAsking(false),
  });
  useEffect(() => {
    if (!asking) return;
    const timer = setTimeout(() => ended(), STILL_THERE_MS);
    return () => clearTimeout(timer);
  }, [asking]);
  useEffect(() => {
    const timer = setTimeout(() => cap(), LECTERN_PATRON_CAP_MS);
    return () => clearTimeout(timer);
  }, []);

  return asking;
}

/** The Lectern's own manifest: `start_url` `/visit`, fullscreen, any orientation. */
export const LECTERN_MANIFEST = "/visit/manifest.webmanifest";

/**
 * Point the page's manifest link at the Lectern's while its screen is drawn,
 * so a computer that installs the page installs the Lectern, opening on
 * `/visit` rather than on the login form. Put back on unmount.
 */
export function useLecternManifest(): void {
  useEffect(() => {
    const link = document.querySelector<HTMLLinkElement>(
      'link[rel="manifest"]',
    );
    if (link === null) return;
    const before = link.getAttribute("href");
    link.setAttribute("href", LECTERN_MANIFEST);
    return () => {
      if (before === null) link.removeAttribute("href");
      else link.setAttribute("href", before);
    };
  }, []);
}

/** What the welcome screen draws; either is undefined until answered, or where it failed. */
export interface WelcomeRead {
  screen: WelcomeScreen | undefined;
  profile: LibraryProfile | undefined;
}

/** Asked afresh each time the screen is shown, and never retried: a failure draws the template. */
const SHOWN_AFRESH = { retry: false, refetchOnMount: "always" } as const;

/**
 * The welcome screen's pictures and switches, and the library's name and
 * hours, from the two public reads.
 *
 * **Asked again on every show**, so an admin's change reaches each Lectern at
 * its next idle reset without a reload. Neither read needs the Lectern's
 * token, so neither can end its pass with a 401.
 */
export function useWelcomeRead(): WelcomeRead {
  const screen = useGetWelcomeScreen({ query: SHOWN_AFRESH });
  const profile = useGetPublicLibraryProfile({ query: SHOWN_AFRESH });
  return { screen: screen.data, profile: profile.data };
}

/** What wakes the welcome screen. */
const WAKING = ["pointerdown", "keydown", "wheel"] as const;

/** Stop an event before anything beneath the welcome screen sees it. */
function swallow(event: Event): void {
  event.preventDefault();
  event.stopPropagation();
}

/**
 * Call `wake` on the first touch, key or wheel while `asleep`, and let that
 * input reach nothing else.
 *
 * **Caught on `document` in the capture phase**, so the touch that wakes the
 * screen never presses the book under the finger, and the key never types
 * into the search box. The idle timer listens on `window`, which captures
 * first, so the waking input still counts as somebody at the Lectern.
 */
export function useWakeOnInput(asleep: boolean, wake: () => void): void {
  const woken = useEffectEvent(wake);

  useEffect(() => {
    if (!asleep) return;
    const onInput = (event: Event) => {
      swallow(event);
      if (event.type === "pointerdown") swallowTrailingClick();
      woken();
    };
    const options = { capture: true, passive: false };
    for (const name of WAKING)
      document.addEventListener(name, onInput, options);
    return () => {
      for (const name of WAKING)
        document.removeEventListener(name, onInput, { capture: true });
    };
  }, [asleep]);
}

/**
 * What ends the waking touch where no click does: a swipe the browser took
 * over, or the next touch or key. Without them a touch that ended in no click
 * would swallow the click a later key presses a button with.
 */
const GESTURE_ENDS = ["pointercancel", "pointerdown", "keydown"] as const;

/**
 * Swallow the click that ends the waking touch, and only that one. Preventing
 * a `pointerdown` does not prevent its click, which would otherwise land on
 * whatever the screen uncovered under the finger.
 */
function swallowTrailingClick(): void {
  const click = (event: Event) => {
    swallow(event);
    done();
  };
  const done = () => {
    document.removeEventListener("click", click, { capture: true });
    for (const name of GESTURE_ENDS)
      document.removeEventListener(name, done, { capture: true });
  };
  document.addEventListener("click", click, { capture: true });
  for (const name of GESTURE_ENDS)
    document.addEventListener(name, done, { capture: true });
}

/**
 * Where a card typed at the Lectern stands: not yet sent, refused before
 * sending, on its way, sent, refused for asking too often, or failed.
 */
export type TypedCardAsk =
  | "idle"
  | "mistyped"
  | "sending"
  | "sent"
  | "tooMany"
  | "failed";

/**
 * Ask for the title of `bookId` in the name of a card typed at this Lectern
 * (Q131).
 *
 * **A minted card with an unsound check digit is refused here, before the
 * server** (Q290), so a mistype never spends a count. Every answer the server
 * gives a sent number is the same 202, whoever carries it: what was filed
 * reaches the holder by mail and on their card, never this screen. `ask`
 * answers whether the number went off.
 */
export function useAskByCard(bookId: number): {
  state: TypedCardAsk;
  ask: (card: string) => boolean;
} {
  const sending = useAskWithATypedCard();
  const [state, setState] = useState<TypedCardAsk>("idle");
  const ask = (card: string) => {
    if (isMistypedCard(card)) {
      setState("mistyped");
      return false;
    }
    setState("sending");
    sending.mutate(
      { data: { book_id: bookId, card_number: card } },
      {
        onSuccess: () => setState("sent"),
        onError: (error) => setState(typedCardFailure(error)),
      },
    );
    return true;
  };
  return { state, ask };
}

/**
 * What a refused send says: 429 past a count, 422 for a number the server
 * cannot read as a card, anything else failed.
 */
export function typedCardFailure(
  error: unknown,
): "tooMany" | "mistyped" | "failed" {
  if (!(error instanceof ApiError)) return "failed";
  if (error.status === 429) return "tooMany";
  return error.status === 422 ? "mistyped" : "failed";
}

/**
 * The library news an admin marked for the Lectern (ticket 884), newest
 * first; empty until answered and on any failure, so a news read never stands
 * between a visitor and the catalogue. Asked again at each idle reset, which
 * remounts the Lectern over an emptied cache.
 */
export function useLecternNews(): PublicNewsItemOut[] {
  return useListVisitNews({ query: { retry: false } }).data ?? [];
}
