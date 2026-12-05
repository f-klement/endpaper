import type { UserOut } from "../../api/generated/model";
import { Icon } from "../../components";
import { useTranslation } from "../../i18n";
import { LegalFooter } from "../components";
import LoginPage from "../LoginPage";
import DoorButton from "./components/DoorButton";
import JoinSteps from "./components/JoinSteps";
import { useDoors } from "./hooks";
import type { Door } from "./types";

interface DeviceLandingPageProps {
  onSignIn: (user: UserOut, token: string) => void;
}

/**
 * What a signed out browser on a library install sees first: the ways this
 * device may be used, in place of the bare login form a household keeps.
 *
 * **A door is which screen opens, never what is allowed.** The staff door is
 * today's login form, unchanged; a station or a Lectern is joined by an
 * admin's code exactly as before. A station or a Lectern already joined never
 * reaches this page: the shell draws its own screen first.
 */
export default function DeviceLandingPage({
  onSignIn,
}: DeviceLandingPageProps) {
  const { t } = useTranslation();
  const doors = useDoors(onSignIn);

  if (doors.door === "staff") {
    return (
      <LoginPage
        onSignIn={doors.signedInThrough("staff")}
        below={
          <p className="text-center text-sm mt-6">
            <button
              type="button"
              onClick={doors.back}
              className="font-medium text-accent-700 dark:text-accent-300"
            >
              {t("landing.otherWays")}
            </button>
          </p>
        }
      />
    );
  }

  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-b from-accent-50 to-paper-0">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <span className="mx-auto mb-4 grid place-items-center w-14 h-14 rounded-2xl bg-accent-fill text-on-accent shadow-[var(--shadow-lift)]">
            <Icon name="library" className="w-7 h-7" />
          </span>
          <h1 className="text-2xl font-semibold text-paper-900 dark:text-paper-100">
            {t("landing.title")}
          </h1>
          <p className="text-paper-600 text-sm mt-1 dark:text-paper-400">
            {t("landing.hint")}
          </p>
        </div>
        {doors.door === null ? (
          <DoorList onOpen={doors.open} />
        ) : (
          <JoinSteps door={doors.door} onBack={doors.back} />
        )}
        <LegalFooter className="mt-6" />
      </div>
    </div>
  );
}

/** The doors, staff first: the one most browsers here are for. */
function DoorList({ onOpen }: { onOpen: (door: Door) => void }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3">
      <DoorButton
        icon="user"
        title={t("landing.staff")}
        hint={t("landing.staffHint")}
        onOpen={() => onOpen("staff")}
      />
      <DoorButton
        icon="camera"
        title={t("landing.station")}
        hint={t("landing.stationHint")}
        note={t("landing.needsAdmin")}
        onOpen={() => onOpen("station")}
      />
      <DoorButton
        icon="search"
        title={t("landing.lectern")}
        hint={t("landing.lecternHint")}
        note={t("landing.needsAdmin")}
        onOpen={() => onOpen("lectern")}
      />
    </div>
  );
}
