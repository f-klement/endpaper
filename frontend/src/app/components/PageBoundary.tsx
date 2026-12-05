import { Suspense, type ReactNode } from "react";
import { useLocation } from "react-router-dom";

import { Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { ErrorBoundary } from "../../pages/errors";
import { isChunkFailure, reloadOnce } from "../chunkLoads";

/**
 * Where a screen loaded on demand waits, and where it lands if it will not load.
 *
 * **One per shell, around the whole route table, not one per route**: a route
 * added later cannot forget it. The fallback is drawn only on a first load,
 * because React Router moves between routes inside a transition and React
 * keeps the old screen up while the next one's chunk arrives. The bar outside
 * stays mounted either way, so focus in it is kept.
 *
 * A chunk that will not load reloads the document once and otherwise gets
 * `UnloadedPage`, whose reload is the one thing that recovers it
 * (`app/chunkLoads.ts`). **The reload is here and nowhere else**, because a
 * screen that failed to load holds no input to lose. Any other crash gets the
 * error page here rather than at the app's boundary, so the bar stays and the
 * reader can go somewhere else. Both clear when the path changes.
 */
export default function PageBoundary({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  return (
    <ErrorBoundary
      resetKey={pathname}
      unloaded={isChunkFailure}
      onUnloaded={reloadOnce}
    >
      <Suspense fallback={<Spinner label={t("common.loading")} />}>
        {children}
      </Suspense>
    </ErrorBoundary>
  );
}
