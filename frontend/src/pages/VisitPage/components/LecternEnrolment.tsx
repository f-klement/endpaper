import { Navigate } from "react-router-dom";

import { Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { VISIT_PATH } from "../../../lib/visit";
import { StationMessage } from "../../StationPage";
import { useJoinLectern } from "../hooks";

/**
 * Where an admin's Lectern code lands: spends the secret in the fragment and
 * keeps the Lectern's token. Once joined it leaves for the Lectern's screen.
 */
export default function LecternEnrolment() {
  const { t } = useTranslation();
  const joining = useJoinLectern();

  switch (joining.state) {
    case "joining":
      return <Spinner label={t("lectern.joining")} />;
    case "joined":
      return <Navigate to={VISIT_PATH} replace />;
    case "noCode":
      return <StationMessage message={t("lectern.noCode")} />;
    case "notHttps":
      return <StationMessage message={t("lectern.notHttps")} />;
    case "underProxy":
      return <StationMessage message={t("lectern.underProxy")} />;
    case "refused":
      return <StationMessage message={t("lectern.refused")} />;
  }
}
