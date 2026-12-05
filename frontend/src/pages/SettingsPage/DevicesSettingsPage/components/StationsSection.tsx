import { useState, type FormEvent } from "react";

import {
  StationKind,
  type StationOut,
  type UserOut,
} from "../../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { clockTime, numericDate, timeAgo } from "../../../../lib/date";
import type {
  DeviceJoining,
  FoundDevice,
  ShownStationCode,
  StationAsk,
  UseDeviceRegisterResult,
  UseWaitingDeviceResult,
} from "../hooks";
import { judgedAt, printerLoad } from "../types";
import DeviceModal from "./DeviceModal";
import QrCode from "./QrCode";

interface StationsSectionProps {
  stations: StationOut[];
  members: UserOut[];
  isLoading: boolean;
  error: unknown;
  code: ShownStationCode | null;
  /** Whether a Lectern may be asked for: library mode is on, which the server requires. */
  offersLecterns: boolean;
  onOpen: (asking: StationAsk) => void;
  onRevoke: (stationId: number) => void;
  isWorking: boolean;
  actionError: unknown;
  /** A device that asked for an admin, found and approved by its code. */
  device: UseWaitingDeviceResult;
  /** The register's writes over a joined device, which its modal makes. */
  register: UseDeviceRegisterResult;
}

/**
 * Joining a phone or a second desk as a scanning station, or a computer as a
 * Lectern for visitors, and the list of them.
 *
 * **A confirmation step says what the code grants before it is drawn**, because
 * the code is a credential for whoever photographs it first, and the place it
 * must never be shown is a screen the public can see.
 *
 * Presentational. Every refusal is the server's.
 */
export default function StationsSection({
  stations,
  members,
  isLoading,
  error,
  code,
  offersLecterns,
  onOpen,
  onRevoke,
  isWorking,
  actionError,
  device,
  register,
}: StationsSectionProps) {
  const { t } = useTranslation();
  // The joined device whose modal is open. Its row is read from the list, so
  // the modal shows each write once the list is asked again.
  const [openId, setOpenId] = useState<number | null>(null);
  const opened = stations.find((station) => station.id === openId);
  // What is being asked for, held until the admin confirms what it grants.
  const [asking, setAsking] = useState<StationAsk | null>(null);
  // What the form held when the admin cancelled, so it comes back as it was.
  const [draft, setDraft] = useState<StationAsk | null>(null);

  const confirm = () => {
    if (asking === null) return;
    onOpen(asking);
    setAsking(null);
    setDraft(null);
  };
  const cancel = () => {
    setDraft(asking);
    setAsking(null);
  };

  return (
    <div className="space-y-4">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("settings.stationsHint")}
      </p>

      <Status isLoading={isLoading} error={error} actionError={actionError} />

      {code && <ShownCode code={code} />}

      <StationList
        stations={stations}
        isLoading={isLoading}
        onRevoke={onRevoke}
        onOpenDevice={(stationId) => {
          register.clear();
          setOpenId(stationId);
        }}
        isWorking={isWorking}
      />

      {opened && (
        <DeviceModal
          station={opened}
          register={register}
          onRevoke={onRevoke}
          onClose={() => setOpenId(null)}
        />
      )}

      {asking ? (
        <Confirming
          message={confirmation(asking, members, t)}
          onConfirm={confirm}
          onCancel={cancel}
          isWorking={isWorking}
        />
      ) : (
        <AskForm
          members={members}
          offersLecterns={offersLecterns}
          draft={draft}
          onAsk={setAsking}
          isWorking={isWorking}
        />
      )}

      <DeviceCodeEntry
        device={device}
        members={members}
        offersLecterns={offersLecterns}
      />
    </div>
  );
}

interface StatusProps {
  isLoading: boolean;
  error: unknown;
  actionError: unknown;
}

/** The list loading, the list failing, and a write failing. */
function Status({ isLoading, error, actionError }: StatusProps) {
  const { t } = useTranslation();
  return (
    <>
      {isLoading && <Spinner label={t("common.loading")} />}
      {error != null && (
        <ErrorState error={error} fallback={t("settings.couldNotLoad")} />
      )}
      {actionError != null && (
        <ErrorState
          error={actionError}
          fallback={t("settings.stationsFailed")}
        />
      )}
    </>
  );
}

interface StationListProps {
  stations: StationOut[];
  isLoading: boolean;
  onRevoke: (stationId: number) => void;
  onOpenDevice: (stationId: number) => void;
  isWorking: boolean;
}

/** Every station, or the sentence saying there are none yet. */
function StationList({
  stations,
  isLoading,
  onRevoke,
  onOpenDevice,
  isWorking,
}: StationListProps) {
  const { t } = useTranslation();
  return (
    <>
      {!isLoading && stations.length === 0 && (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("settings.stationsEmpty")}
        </p>
      )}
      <ul className="space-y-3">
        {stations.map((station) => (
          <StationRow
            key={station.id}
            station={station}
            onRevoke={onRevoke}
            onOpen={() => onOpenDevice(station.id)}
            isWorking={isWorking}
          />
        ))}
      </ul>
    </>
  );
}

/** What the code grants, in words: a Lectern grants the visitors' view, a station a member's scan page. */
function confirmation(
  asking: StationAsk,
  members: UserOut[],
  t: Translate,
): string {
  if (asking.kind === StationKind.visitor)
    return t("settings.stationsLecternConfirm");
  const name =
    members.find((member) => member.id === asking.userId)?.username ?? "";
  return t("settings.stationsConfirm", { name });
}

interface ConfirmingProps {
  /** What the code grants. */
  message: string;
  onConfirm: () => void;
  onCancel: () => void;
  isWorking: boolean;
}

/** What the code grants, said before it is drawn. */
function Confirming({
  message,
  onConfirm,
  onCancel,
  isWorking,
}: ConfirmingProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2 rounded-lg bg-paper-50 p-3 dark:bg-paper-800">
      <p className="text-sm text-paper-900 dark:text-paper-100">{message}</p>
      <div className="flex gap-2">
        <Button size="sm" onClick={onConfirm} disabled={isWorking}>
          {t("settings.stationsConfirmShow")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          {t("settings.stationsCancel")}
        </Button>
      </div>
    </div>
  );
}

interface AskFormProps {
  members: UserOut[];
  offersLecterns: boolean;
  /** What the form held before a cancelled confirmation, or null. */
  draft: StationAsk | null;
  onAsk: (asking: StationAsk) => void;
  isWorking: boolean;
}

/** What the form holds while it is being filled in. */
interface Filling {
  kind: StationKind;
  userId: number | null;
  label: string;
}

/** What the form opens on: the cancelled draft, or a station, nobody picked and no name. */
function startingFrom(draft: StationAsk | null): Filling {
  if (draft === null)
    return { kind: StationKind.station, userId: null, label: "" };
  return {
    kind: draft.kind,
    userId: draft.kind === StationKind.station ? draft.userId : null,
    label: draft.label,
  };
}

/** The member the form names: the one picked, else the first listed, else none. */
function chosenMember(
  userId: number | null,
  members: UserOut[],
): number | null {
  return userId ?? members[0]?.id ?? null;
}

/** The ask the form makes, or null while a station names nobody to act as. */
function askOf(
  kind: StationKind,
  member: number | null,
  label: string,
): StationAsk | null {
  if (kind === StationKind.visitor) return { kind, label };
  return member === null ? null : { kind, userId: member, label };
}

/** What the code joins, whom a station acts as, and what it is called. */
function AskForm({
  members,
  offersLecterns,
  draft,
  onAsk,
  isWorking,
}: AskFormProps) {
  const { t } = useTranslation();
  const start = startingFrom(draft);
  const [kind, setKind] = useState(start.kind);
  const [userId, setUserId] = useState(start.userId);
  const [label, setLabel] = useState(start.label);
  const asked = askOf(kind, chosenMember(userId, members), label);

  const ask = (event: FormEvent) => {
    event.preventDefault();
    if (asked !== null) onAsk(asked);
  };

  return (
    <form onSubmit={ask} className="flex flex-wrap gap-2 pt-1">
      {offersLecterns && (
        <KindChoice id="station-kind" kind={kind} onChange={setKind} />
      )}
      {kind === StationKind.station && (
        <MemberChoice
          id="station-member"
          members={members}
          chosen={chosenMember(userId, members)}
          onChange={setUserId}
        />
      )}
      <label htmlFor="station-label" className="sr-only">
        {t("settings.stationsLabel")}
      </label>
      <input
        id="station-label"
        type="text"
        className="field flex-1"
        autoComplete="off"
        required
        // The server's cap, restated so the browser stops the typing; the
        // enforcement is `StationOpen`.
        maxLength={60}
        value={label}
        onChange={(event) => setLabel(event.target.value)}
        placeholder={t("settings.stationsLabelPlaceholder")}
      />
      <Button type="submit" size="sm" disabled={asked === null || isWorking}>
        {t("settings.stationsShow")}
      </Button>
    </form>
  );
}

/** A scanning station or a Lectern. Drawn only in library mode, where a Lectern may join. */
function KindChoice({
  id,
  kind,
  onChange,
}: {
  /** Unique on the page: the ask form and the device form each draw one. */
  id: string;
  kind: StationKind;
  onChange: (kind: StationKind) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <label htmlFor={id} className="sr-only">
        {t("settings.stationsKind")}
      </label>
      <select
        id={id}
        className="field flex-1"
        value={kind}
        onChange={(event) => onChange(event.target.value as StationKind)}
      >
        <option value={StationKind.station}>
          {t("settings.stationsKindStation")}
        </option>
        <option value={StationKind.visitor}>
          {t("settings.stationsKindLectern")}
        </option>
      </select>
    </>
  );
}

/** Whom a station acts as. A Lectern acts as nobody, so it is not drawn for one. */
function MemberChoice({
  id,
  members,
  chosen,
  onChange,
}: {
  /** Unique on the page, as `KindChoice`s. */
  id: string;
  members: UserOut[];
  chosen: number | null;
  onChange: (userId: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <label htmlFor={id} className="sr-only">
        {t("settings.stationsMember")}
      </label>
      <select
        id={id}
        className="field flex-1"
        value={chosen ?? ""}
        onChange={(event) => onChange(Number(event.target.value))}
      >
        {members.map((member) => (
          <option key={member.id} value={member.id}>
            {member.username}
          </option>
        ))}
      </select>
    </>
  );
}

/**
 * The code, and the sentence saying how long it lasts. A Lectern's address is
 * written out as well, because a computer at a reading room desk often has no
 * camera to scan it with.
 */
function ShownCode({ code }: { code: ShownStationCode }) {
  const { t, locale } = useTranslation();
  const time = clockTime(code.expiresAt, locale);
  return (
    <div className="flex flex-col items-center gap-2 rounded-lg bg-paper-50 p-3 dark:bg-paper-800">
      <QrCode
        value={code.address}
        label={t("settings.stationsQr", { name: code.label })}
      />
      <p className="text-sm text-paper-900 dark:text-paper-100">
        {code.member === null
          ? t("settings.stationsLecternScan", { time })
          : t("settings.stationsScan", { name: code.member, time })}
      </p>
      {code.kind === StationKind.visitor && (
        <code className="break-all text-xs text-paper-700 select-all dark:text-paper-200">
          {code.address}
        </code>
      )}
    </div>
  );
}

interface StationRowProps {
  station: StationOut;
  onRevoke: (stationId: number) => void;
  /** Opens the joined device's modal. */
  onOpen: () => void;
  isWorking: boolean;
}

/**
 * One station: its name, whom it acts as, where it stands, its printers, and
 * revoking it. A joined device's name opens its modal; a pending or ended one
 * has nothing to show there yet.
 */
function StationRow({ station, onRevoke, onOpen, isWorking }: StationRowProps) {
  const { t, locale } = useTranslation();
  const seen = seenLine(station, t, locale);
  return (
    <li className="flex items-start justify-between gap-2 rounded-lg border border-paper-100 p-3 dark:border-paper-800">
      <div className="space-y-1">
        <RowName station={station} onOpen={onOpen} />
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {stateLine(station, t, locale)}
        </p>
        {seen !== null && (
          <p className="text-xs text-paper-600 dark:text-paper-400">{seen}</p>
        )}
        <PrinterChips station={station} />
      </div>
      <Button
        size="sm"
        variant="danger"
        disabled={isWorking}
        aria-label={t("settings.stationsRevokeFor", { name: station.label })}
        onClick={() => onRevoke(station.id)}
      >
        {t("settings.stationsRevoke")}
      </Button>
    </li>
  );
}

/** The device's name: a button opening its modal once it has joined, text before. */
function RowName({
  station,
  onOpen,
}: {
  station: StationOut;
  onOpen: () => void;
}) {
  const name = "text-sm font-medium text-paper-900 dark:text-paper-100";
  if (station.state !== "enrolled")
    return <p className={name}>{station.label}</p>;
  return (
    <button
      type="button"
      className={`${name} underline-offset-2 hover:underline`}
      onClick={onOpen}
    >
      {station.label}
    </button>
  );
}

/** The printers declared on a station, each as a chip. */
function PrinterChips({ station }: { station: StationOut }) {
  const { t } = useTranslation();
  if (station.printers.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-1">
      {station.printers.map((printer) => (
        <li
          key={printer.id}
          className="rounded-full bg-paper-100 px-2 py-0.5 text-xs text-paper-700 dark:bg-paper-800 dark:text-paper-200"
        >
          {t("settings.devicesPrinterChip", {
            name: printer.name,
            load: printerLoad(printer),
          })}
        </li>
      ))}
    </ul>
  );
}

/**
 * Whether a joined device is online, else when it was last seen. Null for a
 * pending or ended one, whose state line says all there is. Online is the
 * server's judgement, so a device's clock never decides it.
 */
function seenLine(
  station: StationOut,
  t: Translate,
  locale: ReturnType<typeof useTranslation>["locale"],
): string | null {
  if (station.state !== "enrolled") return null;
  if (station.online) return t("settings.devicesOnline");
  if (station.last_seen_at === null) return t("settings.devicesNeverSeen");
  return t("settings.devicesLastSeen", {
    ago: timeAgo(station.last_seen_at, judgedAt(station), locale),
  });
}

function stateLine(
  station: StationOut,
  t: Translate,
  locale: ReturnType<typeof useTranslation>["locale"],
): string {
  if (station.state === "pending") return t("settings.stationsPending");
  if (station.state === "ended") return t("settings.stationsEnded");
  const date = numericDate(station.enrolled_at ?? station.created_at, locale);
  // A Lectern acts as nobody, so its line says when its pass ends instead.
  if (station.member === null)
    return t("settings.stationsLecternEnrolled", {
      date,
      end: numericDate(station.pass_ends_at ?? station.created_at, locale),
    });
  return t("settings.stationsEnrolled", { name: station.member, date });
}

interface DeviceCodeEntryProps {
  device: UseWaitingDeviceResult;
  members: UserOut[];
  offersLecterns: boolean;
}

/**
 * A device elsewhere that asked for an admin: its code typed here, what it
 * says it is checked, and the admin's choice of what it joins as.
 */
function DeviceCodeEntry({
  device,
  members,
  offersLecterns,
}: DeviceCodeEntryProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2 border-t border-paper-100 pt-4 dark:border-paper-800">
      <h3 className="text-sm font-medium text-paper-900 dark:text-paper-100">
        {t("settings.devicesTitle")}
      </h3>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("settings.devicesHint")}
      </p>
      {device.error != null && (
        <ErrorState
          error={device.error}
          fallback={t("settings.devicesFailed")}
        />
      )}
      {device.approved !== null && (
        <p role="status" className="text-sm text-paper-900 dark:text-paper-100">
          {t("settings.devicesApproved", { name: device.approved })}
        </p>
      )}
      {device.found === null ? (
        <CodeForm onFind={device.find} isWorking={device.isWorking} />
      ) : (
        <Approving
          // A second device found starts from its own ask, not the last one's choice.
          key={device.found.code}
          found={device.found}
          members={members}
          offersLecterns={offersLecterns}
          onApprove={device.approve}
          onCancel={device.cancel}
          isWorking={device.isWorking}
        />
      )}
    </div>
  );
}

/** The code a waiting device shows, as the admin types it. */
function CodeForm({
  onFind,
  isWorking,
}: {
  onFind: (code: string) => void;
  isWorking: boolean;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const typed = code.trim();
  const find = (event: FormEvent) => {
    event.preventDefault();
    if (typed !== "") onFind(typed);
  };
  return (
    <form onSubmit={find} className="flex flex-wrap gap-2">
      <label htmlFor="device-code" className="sr-only">
        {t("settings.devicesCode")}
      </label>
      <input
        id="device-code"
        type="text"
        className="field flex-1 font-mono uppercase"
        autoComplete="off"
        // Room for the hyphen and spaces a person types; the server folds
        // them away and caps the length at `DeviceCode`.
        maxLength={16}
        value={code}
        onChange={(event) => setCode(event.target.value)}
        placeholder="ABCD-EFGH"
      />
      <Button type="submit" size="sm" disabled={typed === "" || isWorking}>
        {t("settings.devicesFind")}
      </Button>
    </form>
  );
}

interface ApprovingProps {
  found: FoundDevice;
  members: UserOut[];
  offersLecterns: boolean;
  onApprove: (joining: DeviceJoining) => void;
  onCancel: () => void;
  isWorking: boolean;
}

/** The kind a found device starts as: the one it asked for, where that kind is offered. */
function startingKind(asked: StationKind, offersLecterns: boolean) {
  return offersLecterns ? asked : StationKind.station;
}

/** What the admin joins the device as, or null while a station names nobody. */
function joiningOf(
  kind: StationKind,
  member: number | null,
): DeviceJoining | null {
  if (kind === StationKind.visitor) return { kind };
  return member === null ? null : { kind, userId: member };
}

/**
 * The found device as it describes itself, and where it asked from, beside
 * the admin's choice. **The address is the one detail a stranger cannot
 * choose**, so it is shown before Approve, not after. Behind a reverse proxy
 * it is the proxy's for every device, and tells the admin nothing.
 */
function Approving({
  found,
  members,
  offersLecterns,
  onApprove,
  onCancel,
  isWorking,
}: ApprovingProps) {
  const { t, locale } = useTranslation();
  const { device } = found;
  const [kind, setKind] = useState(startingKind(device.kind, offersLecterns));
  const [userId, setUserId] = useState<number | null>(null);
  const member = chosenMember(userId, members);
  const joining = joiningOf(kind, member);
  return (
    <div
      role="group"
      aria-label={device.label}
      className="space-y-2 rounded-lg bg-paper-50 p-3 dark:bg-paper-800"
    >
      <p className="text-sm font-medium text-paper-900 dark:text-paper-100">
        {device.label}
      </p>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t(
          device.kind === StationKind.visitor
            ? "settings.devicesAskedLectern"
            : "settings.devicesAskedStation",
          {
            address: device.address,
            time: clockTime(device.expires_at, locale),
          },
        )}
      </p>
      <div className="flex flex-wrap gap-2">
        {offersLecterns && (
          <KindChoice id="device-kind" kind={kind} onChange={setKind} />
        )}
        {kind === StationKind.station && (
          <MemberChoice
            id="device-member"
            members={members}
            chosen={member}
            onChange={setUserId}
          />
        )}
      </div>
      <div className="flex gap-2">
        <Button
          size="sm"
          disabled={joining === null || isWorking}
          onClick={() => joining !== null && onApprove(joining)}
        >
          {t("settings.devicesApprove")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          {t("settings.stationsCancel")}
        </Button>
      </div>
    </div>
  );
}
