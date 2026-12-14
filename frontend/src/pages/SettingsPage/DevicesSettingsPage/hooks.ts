/**
 * Data access for the Devices route: the joined stations and Lecterns, the
 * code that joins one, a device that asked for an admin, and the register's
 * own writes over a joined device, and the print roles its printers share.
 *
 * Every `error` member is `unknown`, for the reason the Data route's hooks
 * give: the generated mutations declare a type nothing at runtime constructs.
 * Narrow with `classifyError` in `components/ErrorState.tsx`.
 */

import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getListStationsQueryKey,
  useApproveAsk,
  useDeclarePrinter,
  useFindAsk,
  useListStations,
  useOpenStation,
  useRemovePrinter,
  useRenameStation,
  useRevokeStation,
} from "../../../api/generated/endpoints/stations/stations";
import { useListLabelStocks } from "../../../api/generated/endpoints/labels/labels";
import {
  getListPrintRolesQueryKey,
  useHoldPrintRole,
  useLetGoOfPrintRole,
  useListPrintRoles,
  useSetPrintLayout,
  useSetPrintTiming,
} from "../../../api/generated/endpoints/printing/printing";
import { useListUsers } from "../../../api/generated/endpoints/users/users";
import {
  StationKind,
  type DeviceApprove,
  type DeviceWaitingOut,
  type LabelStockOut,
  type PrinterIn,
  type PrintLayoutIn,
  type PrintRole,
  type PrintRoleOut,
  type PrintTiming,
  type StationCodeOut,
  type StationOpen,
  type StationOut,
  type UserOut,
} from "../../../api/generated/model";
import { enrolmentAddress } from "../../../lib/station";
import { lecternEnrolmentAddress } from "../../../lib/visit";

export interface ShownStationCode {
  stationId: number;
  kind: StationKind;
  address: string;
  label: string;
  /** Whom a station acts as; null for a Lectern, which acts as nobody. */
  member: string | null;
  expiresAt: string;
  /** When it was shown, so a list answered before then cannot hide it. */
  shownAt: number;
}

export interface UseStationsResult {
  stations: StationOut[];
  /** Whom a station may act as. */
  members: UserOut[];
  isLoading: boolean;
  /** A list query's failure, so `unknown`. See the module docstring. */
  error: unknown;
  /** The code showing, until it is redeemed, withdrawn or expires. */
  code: ShownStationCode | null;
  open: (asking: StationAsk) => void;
  revoke: (stationId: number) => void;
  /** Either write is in flight. */
  isWorking: boolean;
  /** Whichever write failed, the showing first. */
  actionError: unknown;
}

/**
 * What an admin asks a code for: a station, which names the member it acts as,
 * or a Lectern, which names nobody. A union, so a Lectern cannot carry a member
 * the server would refuse with a 422.
 */
export type StationAsk =
  | { kind: typeof StationKind.station; userId: number; label: string }
  | { kind: typeof StationKind.visitor; label: string };

/** The request body for one ask. */
function opening(asking: StationAsk): StationOpen {
  if (asking.kind === StationKind.visitor)
    return { kind: asking.kind, label: asking.label };
  return { kind: asking.kind, user_id: asking.userId, label: asking.label };
}

/** How often the list is asked again while a code shows, so it goes once scanned. */
const POLL_WHILE_SHOWING_MS = 2000;

/**
 * How often the list is asked again otherwise, so "online" and "last seen" move
 * on while the register is open: the app never refetches on focus. A minute is
 * `auth.SEEN_EVERY`, the server's own stamping step, so polling faster shows
 * nothing new.
 */
const POLL_OPEN_MS = 60_000;

/**
 * The joined scanning stations, and showing the code that joins one.
 *
 * The secret exists in one response, so it is kept in this hook's state, as
 * `useResetRequests` keeps a reset code. **The code leaves the screen the
 * moment it stops being redeemable**: the list is polled while it shows, and
 * a row no longer pending, a row gone, or the expiry passing each drops it.
 * A code left on screen after a station joined is a second credential
 * waiting for whoever photographs it, even though the server would refuse it.
 */
export function useStations(enabled: boolean): UseStationsResult {
  const queryClient = useQueryClient();
  const [code, setCode] = useState<ShownStationCode | null>(null);
  const list = useListStations({
    query: {
      enabled,
      retry: false,
      refetchInterval: (query) =>
        stillRedeemable(code, query.state.data ?? [], query.state.dataUpdatedAt)
          ? POLL_WHILE_SHOWING_MS
          : POLL_OPEN_MS,
    },
  });
  const members = useListUsers({ query: { enabled, retry: false } });

  // The roles too: a printer on a revoked device holds a role offline.
  const refresh = () => refreshDevices(queryClient);

  const open = useOpenStation({
    mutation: {
      onSuccess: (result: StationCodeOut) => {
        setCode(shownCode(result));
        refresh();
      },
    },
  });
  const revoke = useRevokeStation({
    mutation: {
      onSuccess: (_result, variables) => {
        if (code?.stationId === variables.stationId) setCode(null);
        refresh();
      },
    },
  });

  const stations = list.data ?? [];
  return {
    stations,
    members: members.data ?? [],
    isLoading: list.isLoading,
    error: list.error,
    code: stillRedeemable(code, stations, list.dataUpdatedAt),
    open: (asking) => open.mutate({ data: opening(asking) }),
    revoke: (stationId) => revoke.mutate({ stationId }),
    isWorking: open.isPending || revoke.isPending,
    actionError: open.error ?? revoke.error,
  };
}

function shownCode(result: StationCodeOut): ShownStationCode | null {
  const { station, secret } = result;
  if (station.expires_at == null) return null;
  return {
    stationId: station.id,
    kind: station.kind,
    address: codeAddress(station, secret),
    label: station.label,
    member: station.member,
    expiresAt: station.expires_at,
    shownAt: Date.now(),
  };
}

/** Where a code points: a Lectern's lands on its own screen, a station's on the enrolment page. */
function codeAddress(station: StationOut, secret: string): string {
  return station.kind === StationKind.visitor
    ? lecternEnrolmentAddress(window.location.origin, secret)
    : enrolmentAddress(window.location.origin, secret);
}

/**
 * The code, if it can still be spent, judged against the list's last answer
 * and when it came. A list answered before the code was shown cannot hide it;
 * one answered after, without the row, means the code is gone.
 */
function stillRedeemable(
  code: ShownStationCode | null,
  stations: StationOut[],
  answeredAt: number,
): ShownStationCode | null {
  if (code === null || answeredAt <= code.shownAt) return code;
  if (new Date(code.expiresAt).getTime() <= answeredAt) return null;
  const row = stations.find((station) => station.id === code.stationId);
  return row?.state === "pending" ? code : null;
}

/** A waiting device an admin has found by its code, and the code that found it. */
export interface FoundDevice {
  code: string;
  device: DeviceWaitingOut;
}

/**
 * What an admin joins a waiting device as: a station acting as a member, or a
 * Lectern acting as nobody. A union for `StationAsk`'s reason: a Lectern
 * naming a member is the server's 422.
 */
export type DeviceJoining =
  | { kind: typeof StationKind.station; userId: number }
  | { kind: typeof StationKind.visitor };

export interface UseWaitingDeviceResult {
  /** The device the typed code names, until it is approved or put down. */
  found: FoundDevice | null;
  /** The name of the device approved last, for the sentence saying so. */
  approved: string | null;
  find: (code: string) => void;
  approve: (joining: DeviceJoining) => void;
  /** Put the found device down without approving it. */
  cancel: () => void;
  isWorking: boolean;
  /** Whichever write failed: a wrong code is the server's 404, said as it says it. */
  error: unknown;
}

/** The request body for one approval. */
function approval(code: string, joining: DeviceJoining): DeviceApprove {
  if (joining.kind === StationKind.visitor) return { code, kind: joining.kind };
  return { code, kind: joining.kind, user_id: joining.userId };
}

/**
 * A device that asked for an admin, found by the code it shows and approved.
 *
 * **Finding changes nothing on the server**: it shows the admin the device's
 * name, kind and address before anything joins, because a code read out by a
 * stranger is the one way this is abused. The approval sends the code again
 * with the admin's choice of kind and member, so nothing found is trusted
 * across the two calls. The joined device appears in the station list, which
 * is asked again on success.
 */
export function useWaitingDevice(): UseWaitingDeviceResult {
  const queryClient = useQueryClient();
  const [found, setFound] = useState<FoundDevice | null>(null);
  const [approved, setApproved] = useState<string | null>(null);
  const finding = useFindAsk({
    mutation: {
      onSuccess: (device, { data }) => {
        setFound({ code: data.code, device });
        setApproved(null);
      },
    },
  });
  const approving = useApproveAsk({
    mutation: {
      onSuccess: (station) => {
        setFound(null);
        setApproved(station.label);
        void queryClient.invalidateQueries({
          queryKey: getListStationsQueryKey(),
        });
      },
    },
  });
  const reset = () => {
    finding.reset();
    approving.reset();
  };
  return {
    found,
    approved,
    find: (code) => {
      reset();
      finding.mutate({ data: { code } });
    },
    approve: (joining) => {
      if (found !== null)
        approving.mutate({ data: approval(found.code, joining) });
    },
    cancel: () => {
      reset();
      setFound(null);
    },
    isWorking: finding.isPending || approving.isPending,
    error: finding.error ?? approving.error,
  };
}

export interface UseDeviceRegisterResult {
  /** The label stocks a printer may be declared as loaded with. */
  stocks: LabelStockOut[];
  rename: (stationId: number, label: string) => void;
  declarePrinter: (stationId: number, printer: PrinterIn) => void;
  removePrinter: (stationId: number, printerId: number) => void;
  /** Any of the four writes is in flight. */
  isWorking: boolean;
  /** The last write's failure, until another write starts or `clear`. See the module docstring. */
  error: unknown;
  /** Forgets a failure, as another device's modal opens: one register serves every modal. */
  clear: () => void;
}

/**
 * The register's writes over one joined device: its name and its declared
 * printers. Each asks the list and the roles again on success; the list is
 * where the modal reads the device from, so nothing here keeps a copy of it.
 */
export function useDeviceRegister(enabled: boolean): UseDeviceRegisterResult {
  const queryClient = useQueryClient();
  const stocks = useListLabelStocks({ query: { enabled, retry: false } });
  const refresh = { onSuccess: () => refreshDevices(queryClient) };
  const renaming = useRenameStation({ mutation: refresh });
  const declaring = useDeclarePrinter({ mutation: refresh });
  const removing = useRemovePrinter({ mutation: refresh });
  // Each write starts from no failure, so an old one never sits beside a later success.
  const clear = () => {
    renaming.reset();
    declaring.reset();
    removing.reset();
  };
  return {
    stocks: stocks.data ?? [],
    rename: (stationId, label) => {
      clear();
      renaming.mutate({ stationId, data: { label } });
    },
    declarePrinter: (stationId, printer) => {
      clear();
      declaring.mutate({ stationId, data: printer });
    },
    removePrinter: (stationId, printerId) => {
      clear();
      removing.mutate({ stationId, printerId });
    },
    isWorking: renaming.isPending || declaring.isPending || removing.isPending,
    error: renaming.error ?? declaring.error ?? removing.error,
    clear,
  };
}

/**
 * Asks the device list and the print roles again. Both, after any write over
 * a device or a printer: a role's holders are printers, so removing one, or
 * revoking its device, changes what the roles show.
 */
function refreshDevices(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: getListStationsQueryKey() });
  void queryClient.invalidateQueries({ queryKey: getListPrintRolesQueryKey() });
}

export interface UsePrintRolesResult {
  /** Every role, as the server orders them, with its layout, holders and queue. */
  roles: PrintRoleOut[];
  isLoading: boolean;
  /** A list query's failure, so `unknown`. See the module docstring. */
  error: unknown;
  setLayout: (role: PrintRole, layout: PrintLayoutIn) => void;
  hold: (role: PrintRole, printerId: number) => void;
  letGo: (role: PrintRole, printerId: number) => void;
  /** When the role's jobs reach a printer: at once, or in batches. */
  setTiming: (role: PrintRole, timing: PrintTiming) => void;
  /** Any of the four writes is in flight. */
  isWorking: boolean;
  /** The last write's failure, until another write starts: the server's refusal, said as it says it. */
  actionError: unknown;
}

/**
 * The print roles (ticket 825 phase 14): what each prints on, the printers
 * sharing it, and how many jobs wait. **Every refusal is the server's**, from
 * the one rule its job doors also apply: a printer loaded otherwise, a role
 * not laid out yet, a card on a station not acting as an admin.
 *
 * Polled as the device list is, so "online" moves on while the page is open.
 */
export function usePrintRoles(enabled: boolean): UsePrintRolesResult {
  const queryClient = useQueryClient();
  const list = useListPrintRoles({
    query: { enabled, retry: false, refetchInterval: POLL_OPEN_MS },
  });
  const refresh = {
    onSuccess: () =>
      void queryClient.invalidateQueries({
        queryKey: getListPrintRolesQueryKey(),
      }),
  };
  const laying = useSetPrintLayout({ mutation: refresh });
  const holding = useHoldPrintRole({ mutation: refresh });
  const lettingGo = useLetGoOfPrintRole({ mutation: refresh });
  const timing = useSetPrintTiming({ mutation: refresh });
  // Each write starts from no failure, so an old one never sits beside a later success.
  const clear = () => {
    laying.reset();
    holding.reset();
    lettingGo.reset();
    timing.reset();
  };
  return {
    roles: list.data ?? [],
    isLoading: list.isLoading,
    error: list.error,
    setLayout: (role, layout) => {
      clear();
      laying.mutate({ role, data: layout });
    },
    hold: (role, printerId) => {
      clear();
      holding.mutate({ role, printerId });
    },
    letGo: (role, printerId) => {
      clear();
      lettingGo.mutate({ role, printerId });
    },
    setTiming: (role, data) => {
      clear();
      timing.mutate({ role, data });
    },
    isWorking:
      laying.isPending ||
      holding.isPending ||
      lettingGo.isPending ||
      timing.isPending,
    actionError:
      laying.error ?? holding.error ?? lettingGo.error ?? timing.error,
  };
}
