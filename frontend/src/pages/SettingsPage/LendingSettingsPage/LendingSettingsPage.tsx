import type { SettingsOut, SettingsUpdate } from "../../../api/generated/model";
import { useLibraryMode } from "../../../app/hooks";
import { useTranslation } from "../../../i18n";
import { SettingsSection } from "../../components";
import AdminSettings from "../components/AdminSettings";
import SettingsSubPage from "../components/SettingsSubPage";
import { useSettings } from "../hooks";
import CirculationSection from "./components/CirculationSection";
import CirculationStatisticsSection from "./components/CirculationStatisticsSection";
import DaysField from "./components/DaysField";
import LoanTermsSection from "./components/LoanTermsSection";
import LcpSection from "./components/LcpSection";
import OpenAthensSection from "./components/OpenAthensSection";
import OverdueSection from "./components/OverdueSection";
import ReminderSendersSection from "./components/ReminderSendersSection";
import ShelfTermsSection from "./components/ShelfTermsSection";
import StaffLogSection from "./components/StaffLogSection";
import {
  useCirculation,
  useCirculationStatistics,
  useLoanTerms,
  useLcpSettings,
  useOpenAthensSettings,
  useOverdueDigest,
  useSenderHealth,
  useShelfTerms,
  useStaffLog,
} from "./hooks";

/**
 * Loans, and how somebody gets told about one that is late.
 *
 * The overdue cards, and they are one screen because neither is usable without the
 * other: the digest decides what is sent and when, and the senders decide where
 * it goes. Reading them on separate routes would let a household turn the
 * reminder on and never find out that nothing is configured to carry it.
 * The circulation desk's loan rule and retention follow, as the policy behind
 * the loans those cards chase, then in library mode the terms each patron
 * category borrows under and each collection lends under, then what the loans
 * retention deleted left behind as monthly counts, and in library mode the
 * staff action log. In library mode, the Readium
 * LCP servers follow, since a lent ebook's licence is issued through them, and
 * the OpenAthens connector closes the page, which signs patrons in to what the
 * library licenses online.
 *
 * Admin only, both, so the whole body sits inside `AdminSettings`.
 */
export default function LendingSettingsPage() {
  const { t } = useTranslation();
  const state = useSettings();
  const overdue = useOverdueDigest();
  // One request for the whole card, split per channel below. Each section
  // draws its own line, and a channel that is switched off is absent from the
  // map rather than carrying a flag saying it is.
  const health = useSenderHealth();
  const circulation = useCirculation();
  const statistics = useCirculationStatistics();
  const libraryMode = useLibraryMode();
  const lcp = useLcpSettings(libraryMode);
  const openAthens = useOpenAthensSettings(libraryMode);

  return (
    <SettingsSubPage icon="handshake" title={t("settings.lending.title")}>
      <AdminSettings state={state}>
        {(settings) => (
          <>
            <OverdueSection
              settings={settings}
              isSaving={state.isSaving}
              onSave={state.save}
              onSendNow={overdue.send}
              isSending={overdue.isSending}
              sendResult={overdue.result}
              sendError={overdue.error}
              health={health.webhook}
              libraryMode={libraryMode}
            />

            <ReminderSendersSection
              settings={settings}
              isSaving={state.isSaving}
              onSave={state.save}
              health={health}
            />

            {circulation.policy && (
              <CirculationSection
                circulation={circulation}
                policy={circulation.policy}
              />
            )}

            <HoldPauseSetting
              settings={settings}
              isSaving={state.isSaving}
              onSave={state.save}
            />

            <ReshelvingSetting
              settings={settings}
              isSaving={state.isSaving}
              onSave={state.save}
            />

            <LoanTermsSetting />

            <ShelfTermsSetting />

            <CirculationStatisticsSection statistics={statistics} />

            <StaffLogSetting />

            <LcpSection lcp={lcp} />

            <OpenAthensSection openAthens={openAthens} />
          </>
        )}
      </AdminSettings>
    </SettingsSubPage>
  );
}

/** The server's `MAX_HOLD_PAUSE_DAYS`. */
const HOLD_PAUSE_MAX_DAYS = 365;

/**
 * How many days ahead a hold may be paused (owner, Q270), in library mode
 * only: a household has no holds.
 */
function HoldPauseSetting({
  settings,
  isSaving,
  onSave,
}: {
  settings: SettingsOut;
  isSaving: boolean;
  onSave: (patch: SettingsUpdate) => void;
}) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  if (!libraryMode) return null;
  return (
    <SettingsSection title={t("settings.holds.title")} icon="handshake">
      <DaysField
        id="hold-pause-max-days"
        label="settings.holds.pauseMaxDays"
        hint="settings.holds.pauseMaxDaysHint"
        saveLabel="settings.daysSave"
        stored={settings.hold_pause_max_days}
        fallback={90}
        max={HOLD_PAUSE_MAX_DAYS}
        isSaving={isSaving}
        onSave={(days) => onSave({ hold_pause_max_days: days })}
      />
    </SettingsSection>
  );
}

/** The server's `MAX_RESHELVING_HOURS`. */
const RESHELVING_MAX_HOURS = 168;

/**
 * How many hours a returned copy shows at the desk as being reshelved
 * (ticket 859), 0 for off, in library mode only: a household has no cart.
 */
function ReshelvingSetting({
  settings,
  isSaving,
  onSave,
}: {
  settings: SettingsOut;
  isSaving: boolean;
  onSave: (patch: SettingsUpdate) => void;
}) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  if (!libraryMode) return null;
  return (
    <SettingsSection title={t("settings.reshelving.title")} icon="handshake">
      <DaysField
        id="reshelving-hours"
        label="settings.reshelving.hours"
        hint="settings.reshelving.hoursHint"
        saveLabel="settings.reshelving.save"
        stored={settings.reshelving_hours}
        fallback={0}
        min={0}
        max={RESHELVING_MAX_HOURS}
        isSaving={isSaving}
        onSave={(hours) => onSave({ reshelving_hours: hours })}
      />
    </SettingsSection>
  );
}

/**
 * The terms per category, inside the admin body, so drawn for an admin only,
 * and only in library mode: a household has no categories and every route
 * behind the card answers it 404, so it is never asked.
 */
function LoanTermsSetting() {
  const libraryMode = useLibraryMode();
  const terms = useLoanTerms(libraryMode);
  if (!libraryMode) return null;
  return <LoanTermsSection terms={terms} />;
}

/**
 * The terms per collection and per category on one, drawn and asked under the
 * same gate as the terms per category: every route behind it answers a
 * household 404.
 */
function ShelfTermsSetting() {
  const libraryMode = useLibraryMode();
  const terms = useShelfTerms(libraryMode);
  if (!libraryMode) return null;
  return <ShelfTermsSection terms={terms} />;
}

/**
 * The staff action log, under the terms' gate: it logs patrons and desk due
 * dates, which a household has none of.
 */
function StaffLogSetting() {
  const libraryMode = useLibraryMode();
  const log = useStaffLog(libraryMode);
  if (!libraryMode) return null;
  return <StaffLogSection log={log} />;
}
