import { useState, type FormEvent } from "react";

import { Button, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useAskAnAdmin, type Asking } from "../hooks";
import type { JoinedDoor } from "../types";

interface JoinStepsProps {
  door: JoinedDoor;
  onBack: () => void;
}

/**
 * Joining this device: asking an admin who is elsewhere, or reading the code
 * one shows in the room. Either way the admin decides; this page proposes a
 * name and the kind its door says, and leaves for the device's own enrolment
 * page once an admin has joined it.
 */
export default function JoinSteps({ door, onBack }: JoinStepsProps) {
  const { t } = useTranslation();
  const { asking, ask, again } = useAskAnAdmin(door);
  return (
    <div className="card space-y-4 p-6">
      <h2 className="text-lg font-semibold text-paper-900 dark:text-paper-100">
        {t(door === "station" ? "landing.station" : "landing.lectern")}
      </h2>
      <AskStep asking={asking} onAsk={ask} onAgain={again} />
      <p className="text-sm text-paper-700 dark:text-paper-300">
        {t(
          door === "station" ? "landing.stationSteps" : "landing.lecternSteps",
        )}
      </p>
      <Button variant="secondary" onClick={onBack}>
        {t("landing.back")}
      </Button>
    </div>
  );
}

interface AskStepProps {
  asking: Asking;
  onAsk: (label: string) => void;
  onAgain: () => void;
}

/** The ask as it stands: naming the device, waiting with its code, or why it stopped. */
function AskStep({ asking, onAsk, onAgain }: AskStepProps) {
  const { t } = useTranslation();
  switch (asking.state) {
    case "naming":
      return <NameForm onAsk={onAsk} />;
    case "asking":
      return <Spinner label={t("landing.asking")} />;
    case "waiting":
      return <Waiting code={asking.code} />;
    default:
      return (
        <div className="space-y-2" role="alert">
          <p className="text-sm text-paper-900 dark:text-paper-100">
            {t(STOPPED[asking.state])}
          </p>
          <Button size="sm" onClick={onAgain}>
            {t("landing.askAgain")}
          </Button>
        </div>
      );
  }
}

/** Why the ask stopped, by state. */
const STOPPED = {
  lapsed: "landing.askLapsed",
  busy: "landing.askBusy",
  notHttps: "landing.askNotHttps",
  underProxy: "landing.askUnderProxy",
  failed: "landing.askFailed",
} as const;

/** The name this device proposes, which the admin sees beside its code. */
function NameForm({ onAsk }: { onAsk: (label: string) => void }) {
  const { t } = useTranslation();
  const [label, setLabel] = useState("");
  const name = label.trim();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (name !== "") onAsk(name);
  };
  return (
    <form onSubmit={submit} className="space-y-2">
      <p className="text-sm text-paper-700 dark:text-paper-300">
        {t("landing.askHint")}
      </p>
      <label
        htmlFor="device-label"
        className="block text-sm font-medium text-paper-900 dark:text-paper-100"
      >
        {t("landing.askLabel")}
      </label>
      <input
        id="device-label"
        type="text"
        className="field w-full"
        autoComplete="off"
        // The server's cap, restated so the browser stops the typing; the
        // enforcement is `DeviceAskIn`.
        maxLength={60}
        value={label}
        onChange={(event) => setLabel(event.target.value)}
      />
      <Button type="submit" disabled={name === ""}>
        {t("landing.ask")}
      </Button>
    </form>
  );
}

/** The code an admin types, large enough to read across a desk. */
function Waiting({ code }: { code: string }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2 text-center">
      <p className="text-sm text-paper-700 dark:text-paper-300">
        {t("landing.askWaiting")}
      </p>
      <p
        className="font-mono text-3xl font-semibold tracking-widest text-paper-900 select-all dark:text-paper-100"
        aria-label={t("landing.askCode", { code: spaced(code) })}
      >
        {shownCode(code)}
      </p>
    </div>
  );
}

/** Two groups of four, which is how a person reads eight characters aloud. */
function shownCode(code: string): string {
  return `${code.slice(0, 4)}-${code.slice(4)}`;
}

/** One character at a time, for a screen reader. */
function spaced(code: string): string {
  return code.split("").join(" ");
}
