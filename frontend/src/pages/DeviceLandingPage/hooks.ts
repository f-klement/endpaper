import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  useAskForAnAdmin,
  usePollAsk,
} from "../../api/generated/endpoints/stations/stations";
import { StationKind, type UserOut } from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import { usePreference } from "../../app/hooks";
import { signInDoorPreference, type SignInDoor } from "../../lib/signInDoor";
import { ENROL_PATH } from "../../lib/station";
import { VISIT_ENROL_PATH } from "../../lib/visit";
import type { Door, JoinedDoor } from "./types";

export interface UseDoorsResult {
  /** The door open now, or null for the landing itself. */
  door: Door | null;
  open: (door: Door) => void;
  back: () => void;
  /** The sign in handler for a door, which remembers it once it worked. */
  signedInThrough: (door: SignInDoor) => (user: UserOut, token: string) => void;
}

/**
 * Which door is open, starting from the one this browser last signed in
 * through.
 *
 * **Remembered on a sign in that worked, not on a tap.** A person who opens
 * the staff form by mistake and goes back has not used it, so the next visit
 * still opens on the doors.
 *
 * **What is remembered changes no request.** It picks the first screen and is
 * read nowhere else; the form behind the door is the same form, sending the
 * same body, either way.
 */
export function useDoors(
  onSignIn: (user: UserOut, token: string) => void,
): UseDoorsResult {
  const remembered = usePreference(signInDoorPreference);
  // Undefined until a door is chosen here, so the remembered one is the
  // starting screen without a second copy of it held in state.
  const [chosen, setChosen] = useState<Door | null | undefined>(undefined);
  return {
    door: chosen === undefined ? remembered.value : chosen,
    open: setChosen,
    back: () => setChosen(null),
    signedInThrough: (door) => (user, token) => {
      remembered.set(door);
      onSignIn(user, token);
    },
  };
}

/** How often a waiting device asks whether an admin has joined it. */
export const POLL_INTERVAL_MS = 5_000;

/** The `code` the server's refusal under proxy auth carries: `routers/stations.py`. */
const UNDER_PROXY = "station_under_proxy";

/** Where asking for an admin stands. */
export type Asking =
  | { state: "naming" }
  | { state: "asking" }
  | { state: "waiting"; code: string; secret: string }
  | { state: "lapsed" }
  | { state: "busy" }
  | { state: "notHttps" }
  | { state: "underProxy" }
  | { state: "failed" };

export interface UseAskAnAdminResult {
  asking: Asking;
  /** Ask, proposing `label` as this device's name. */
  ask: (label: string) => void;
  /** Back to naming the device, after a refusal or a lapse. */
  again: () => void;
}

/**
 * This device asking an admin to join it, and waiting until one has.
 *
 * **The secret stays in this hook's memory**, never in storage or the address
 * bar while it waits: it is what an approval becomes a station for. Once an
 * admin approves, the device opens its kind's enrolment address with the
 * secret in the fragment and is joined there exactly as by a code an admin
 * showed it. **The kind is the admin's**, read off the poll, not the door this
 * device asked through.
 */
export function useAskAnAdmin(door: JoinedDoor): UseAskAnAdminResult {
  const navigate = useNavigate();
  const [asking, setAsking] = useState<Asking>({ state: "naming" });
  const asked = useAskForAnAdmin();
  const poll = usePollAsk().mutate;
  const secret = asking.state === "waiting" ? asking.secret : null;

  useEffect(() => {
    if (secret === null) return;
    const timer = window.setInterval(() => {
      poll(
        { data: { secret } },
        {
          onSuccess: ({ approved_as }) => {
            if (approved_as !== null)
              navigate(joinAddress(approved_as, secret), { replace: true });
          },
          onError: (error) => {
            const stopped = pollRefusal(error);
            if (stopped !== null) setAsking(stopped);
          },
        },
      );
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [secret, poll, navigate]);

  return {
    asking,
    ask: (label) => {
      setAsking({ state: "asking" });
      asked.mutate(
        {
          data: {
            kind:
              door === "lectern" ? StationKind.visitor : StationKind.station,
            label,
          },
        },
        {
          onSuccess: ({ code, secret: kept }) =>
            setAsking({ state: "waiting", code, secret: kept }),
          onError: (error) => setAsking(askRefusal(error)),
        },
      );
    },
    again: () => setAsking({ state: "naming" }),
  };
}

/** Where an approved device spends its secret: its kind's enrolment page. */
function joinAddress(kind: StationKind, secret: string): string {
  const path = kind === StationKind.visitor ? VISIT_ENROL_PATH : ENROL_PATH;
  return `${path}#${secret}`;
}

/**
 * Why an ask was refused. Three refusals are 409: proxy auth and a Lectern
 * outside library mode carry a `code`, and plain HTTP is the one without, so
 * an unknown code is a failure rather than blamed on HTTPS.
 */
function askRefusal(error: unknown): Asking {
  if (!(error instanceof ApiError)) return { state: "failed" };
  if (error.status === 429) return { state: "busy" };
  if (error.status !== 409) return { state: "failed" };
  if (error.code === UNDER_PROXY) return { state: "underProxy" };
  return error.code === undefined ? { state: "notHttps" } : { state: "failed" };
}

/**
 * What stops the waiting, or null to keep polling. **Only the server's own
 * refusals stop it**: a dropped connection or a busy limiter is a poll missed,
 * and the next one, five seconds on, asks again.
 */
function pollRefusal(error: unknown): Asking | null {
  if (!(error instanceof ApiError)) return null;
  if (error.status === 403) return { state: "lapsed" };
  return error.status === 409 ? askRefusal(error) : null;
}
