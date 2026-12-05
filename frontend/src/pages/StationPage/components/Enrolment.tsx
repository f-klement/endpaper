import { Navigate } from "react-router-dom";

import type { UserOut } from "../../../api/generated/model";
import { Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useJoinStation } from "../hooks";
import StationMessage from "./StationMessage";

interface EnrolmentProps {
  onSignIn: (user: UserOut, token: string) => void;
}

/**
 * Where an admin's code lands: spends the secret in the fragment and signs the
 * device in as a station. Once joined it leaves the enrolment address, because
 * the shell draws this page there before any session, a station's included.
 */
export default function Enrolment({ onSignIn }: EnrolmentProps) {
  const { t } = useTranslation();
  const joining = useJoinStation(onSignIn);

  switch (joining.state) {
    case "joining":
      return <Spinner label={t("station.joining")} />;
    case "joined":
      return <Navigate to="/" replace />;
    case "noCode":
      return <StationMessage message={t("station.noCode")} />;
    case "notHttps":
      return <StationMessage message={t("station.notHttps")} />;
    case "underProxy":
      return <StationMessage message={t("station.underProxy")} />;
    case "refused":
      return <StationMessage message={t("station.refused")} />;
  }
}
