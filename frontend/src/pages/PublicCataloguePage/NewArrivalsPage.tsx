import { Link } from "react-router-dom";

import {
  useFeatureFlagsState,
  usePublicNewArrivalsShown,
} from "../../app/hooks";
import { EmptyState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { Page, PageHeader } from "../components";
import PublicBookCard from "./components/PublicBookCard";
import PublicShell from "./components/PublicShell";
import { usePublicNewArrivals } from "./hooks";

/**
 * "New on the shelf", `/catalogue/new` (ticket 883, owner Q385): the latest
 * titles the catalogue shows, newest first. **No date**: the server orders by
 * the published id and sends none, so the page has none to draw. Switched off
 * and a failed read are one "not published", as `NumbersPage` has it.
 */
export default function NewArrivalsPage() {
  const { t } = useTranslation();
  const shown = usePublicNewArrivalsShown();
  const { isResolved } = useFeatureFlagsState();
  const read = usePublicNewArrivals(shown);

  return (
    <PublicShell>
      <Page width="wide">
        {(isResolved && !shown) || read.isMissing ? (
          <EmptyState
            icon="library"
            title={t("public.newArrivals.unpublished")}
            hint={<BackToCatalogue />}
          />
        ) : read.books === undefined ? (
          <Spinner label={t("common.loading")} />
        ) : (
          <>
            <PageHeader icon="library" title={t("public.newArrivals.title")} />
            {read.books.length === 0 ? (
              <EmptyState
                icon="library"
                title={t("public.newArrivals.nothing")}
              />
            ) : (
              // `role="list"` beside `list-none`: the catalogue page says why.
              <ul
                role="list"
                className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 list-none p-0"
              >
                {read.books.map((book) => (
                  <PublicBookCard key={book.id} book={book} />
                ))}
              </ul>
            )}
          </>
        )}
      </Page>
    </PublicShell>
  );
}

function BackToCatalogue() {
  const { t } = useTranslation();
  return (
    <Link to="/catalogue" className="text-accent-700 dark:text-accent-300">
      {t("public.backToCatalogue")}
    </Link>
  );
}
