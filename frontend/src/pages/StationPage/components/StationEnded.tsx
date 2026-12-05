import { Button } from "../../../components";
import { useTranslation } from "../../../i18n";
import { stationPreference } from "../../../lib/station";
import StationMessage from "./StationMessage";

/**
 * A station whose token stopped working: revoked, lapsed, or ended by a
 * restore. Drawn instead of the login form, which nobody at a shelf can use;
 * the button is for a person who means to use this browser as themselves.
 */
export default function StationEnded() {
  const { t } = useTranslation();
  return (
    <StationMessage
      message={t("station.ended")}
      action={
        <Button
          variant="secondary"
          onClick={() => stationPreference.write(null)}
        >
          {t("station.signInInstead")}
        </Button>
      }
    />
  );
}
