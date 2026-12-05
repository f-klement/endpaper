import { Link, useParams } from "react-router-dom";

import type { LegalPages } from "../../api/generated/model";
import { useFeatureFlagsState } from "../../app/hooks";
import { EmptyState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { legalKindOf, type LegalKind } from "../../lib/legalText";
import { LEGAL_TITLE, LegalPageBody, Page, PageHeader } from "../components";
import { usePublicLegalPages } from "../hooks";
import PublicShell from "./components/PublicShell";

/**
 * One legal page, `/legal/:page`: the imprint, the privacy notice or the
 * accessibility statement an admin wrote (ticket 872). Library mode only, as
 * the read is; a household, an unknown page and a failed read are one "not
 * found", the way a public record's three kinds are.
 */
export default function LegalPage() {
  const { t } = useTranslation();
  const kind = legalKindOf(useParams().page);
  const { flags, isResolved } = useFeatureFlagsState();
  const libraryMode = flags?.library_mode ?? false;
  const read = usePublicLegalPages(libraryMode && kind !== null);
  const missing = kind === null || (isResolved && !libraryMode) || read.failed;

  return (
    <PublicShell>
      <Page width="narrow">
        {missing ? (
          <NotFound />
        ) : read.pages === undefined ? (
          <Spinner label={t("common.loading")} />
        ) : (
          <Written kind={kind} pages={read.pages} />
        )}
      </Page>
    </PublicShell>
  );
}

function Written({ kind, pages }: { kind: LegalKind; pages: LegalPages }) {
  const { t } = useTranslation();
  return (
    <>
      <PageHeader icon="library" title={t(LEGAL_TITLE[kind])} />
      <LegalPageBody kind={kind} pages={pages} followable />
    </>
  );
}

function NotFound() {
  const { t } = useTranslation();
  return (
    <EmptyState
      icon="library"
      title={t("legal.unwritten")}
      hint={
        <Link to="/catalogue" className="text-accent-700 dark:text-accent-300">
          {t("public.backToCatalogue")}
        </Link>
      }
    />
  );
}
