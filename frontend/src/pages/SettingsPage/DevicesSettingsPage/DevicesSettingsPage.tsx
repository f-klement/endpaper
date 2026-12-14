import { AuthMode } from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { SettingsSection } from "../../components";
import AdminSettings from "../components/AdminSettings";
import SettingsSubPage from "../components/SettingsSubPage";
import { useSettings } from "../hooks";
import AutomaticPrintSection from "./components/AutomaticPrintSection";
import PrintRolesSection from "./components/PrintRolesSection";
import StationsSection from "./components/StationsSection";
import {
  useDeviceRegister,
  usePrintRoles,
  useStations,
  useWaitingDevice,
} from "./hooks";

interface DevicesSettingsPageProps {
  /** Under proxy auth the upstream owns identity, so no device joins. */
  mode: AuthMode;
}

/**
 * Settings, Devices: the joined stations and Lecterns, joining another, and
 * the print roles their printers share.
 */
export default function DevicesSettingsPage({
  mode,
}: DevicesSettingsPageProps) {
  const { t } = useTranslation();
  const state = useSettings();
  // Admin only, and refused under proxy auth, where the upstream owns
  // identity: the section is not drawn there rather than drawn to fail, and
  // a sentence says why the page the index offered is empty.
  const offersStations = mode !== AuthMode.proxy;
  const loaded = state.settings !== undefined && offersStations;
  const stations = useStations(loaded);
  const waitingDevice = useWaitingDevice();
  const register = useDeviceRegister(loaded);
  const roles = usePrintRoles(loaded);

  return (
    <SettingsSubPage icon="camera" title={t("settings.devices.title")}>
      <AdminSettings state={state}>
        {(settings) =>
          offersStations ? (
            <>
              <SettingsSection title={t("settings.stations")} icon="user">
                <StationsSection
                  stations={stations.stations}
                  members={stations.members}
                  isLoading={stations.isLoading}
                  error={stations.error}
                  code={stations.code}
                  offersLecterns={state.settings?.library_mode === true}
                  onOpen={stations.open}
                  onRevoke={stations.revoke}
                  isWorking={stations.isWorking}
                  actionError={stations.actionError}
                  device={waitingDevice}
                  register={register}
                />
              </SettingsSection>
              <SettingsSection title={t("print.roles.title")} icon="tag">
                <PrintRolesSection
                  roles={roles}
                  stations={stations.stations}
                  stocks={register.stocks}
                />
              </SettingsSection>
              <SettingsSection
                title={t("print.automatic.title")}
                icon="sparkle"
              >
                <AutomaticPrintSection
                  settings={settings}
                  isSaving={state.isSaving}
                  onSave={state.save}
                />
              </SettingsSection>
            </>
          ) : (
            <p className="text-sm text-paper-600 dark:text-paper-400">
              {t("settings.devicesUnderProxy")}
            </p>
          )
        }
      </AdminSettings>
    </SettingsSubPage>
  );
}
