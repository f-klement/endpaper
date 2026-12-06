import { useLocation } from "react-router-dom";

import { useTranslation } from "../../i18n";
import { VISIT_ENROL_PATH } from "../../lib/visit";
import { StationMessage } from "../StationPage";
import Lectern from "./components/Lectern";
import LecternEnrolment from "./components/LecternEnrolment";
import {
  useClearBetweenVisitors,
  useLecternManifest,
  usePassEnded,
} from "./hooks";

interface VisitPageProps {
  /** Whether this browser was joined as a Lectern: the marker is set. */
  joined: boolean;
}

/**
 * The whole app, as a Lectern shows it: the catalogue in the building and
 * nothing else.
 *
 * **No navigation bar, no sign in and no login form**, ever: the screen is
 * public, and a staff password must not be typed on it (Q36). A token that
 * stops working draws the pass ended sentence instead, because the client
 * treats a 401 under `/visit` as the pass ending (`api/mutator.ts`).
 */
export default function VisitPage({ joined }: VisitPageProps) {
  const { pathname } = useLocation();
  useLecternManifest();
  if (pathname === VISIT_ENROL_PATH) return <LecternEnrolment />;
  return <JoinedLectern joined={joined} />;
}

/** The Lectern for whoever is standing at it, or why there is none. */
function JoinedLectern({ joined }: VisitPageProps) {
  const { t } = useTranslation();
  const ended = usePassEnded();
  const { visitor, clear } = useClearBetweenVisitors();

  if (!ended) return <Lectern key={visitor} clear={clear} />;
  return (
    <StationMessage
      message={t(joined ? "lectern.passEnded" : "lectern.notJoined")}
    />
  );
}
