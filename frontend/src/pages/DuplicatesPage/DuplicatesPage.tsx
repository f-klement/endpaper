import { EmptyState, ErrorState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import DuplicateCard from "./components/DuplicateCard";
import { useDuplicates } from "./hooks";
import { Page, PageHeader } from "../components";

/**
 * How the last move of a copy went. Above every branch of the page: a move
 * that settled the last group leaves the empty state, and one that did not
 * leaves the list.
 */
function MoveOutcome({
  hasMoved,
  error,
}: {
  hasMoved: boolean;
  error: unknown;
}) {
  const { t } = useTranslation();
  if (error != null) return <ErrorState error={error} />;
  if (!hasMoved) return null;
  return (
    <p
      role="status"
      className="text-sm text-green-800 text-center dark:text-green-400"
    >
      {t("duplicates.moved")}
    </p>
  );
}

export default function DuplicatesPage() {
  const { t } = useTranslation();
  const duplicates = useDuplicates();

  if (duplicates.isLoading) return <Spinner label={t("common.loading")} />;

  return (
    <Page width="narrow">
      <PageHeader icon="search" title={t("duplicates.title")} />

      <MoveOutcome
        hasMoved={duplicates.hasRelinked}
        error={duplicates.relinkError}
      />

      {duplicates.error != null ? (
        <ErrorState
          error={duplicates.error}
          fallback={t("duplicates.couldNotLoad")}
          onRetry={duplicates.refetch}
        />
      ) : duplicates.groups.length === 0 ? (
        <>
          {/* Shown after a merge as well as when there was never anything to
              do, which is why the success line sits above rather than instead. */}
          {duplicates.hasMerged && (
            <p
              role="status"
              className="text-sm text-green-800 text-center dark:text-green-400"
            >
              {t("duplicates.merged")}
            </p>
          )}
          <EmptyState
            icon="sparkle"
            title={t("duplicates.none")}
            hint={t("duplicates.noneHint")}
          />
        </>
      ) : (
        <>
          <p className="text-sm text-paper-600 leading-relaxed dark:text-paper-400">
            {t("duplicates.explain")}
          </p>
          {/* The server caps how many books one answer carries, so the list
              can end while there is still work. Without this line a member
              who clears what is shown reads an empty page as "done", which
              is a claim the server never made. */}
          {duplicates.totalGroups > duplicates.groups.length && (
            <p
              role="status"
              className="text-sm text-paper-600 dark:text-paper-400"
            >
              {t("duplicates.capped", {
                shown: duplicates.groups.length,
                total: duplicates.totalGroups,
              })}
            </p>
          )}
          {duplicates.mergeError != null && (
            <ErrorState error={duplicates.mergeError} />
          )}
          {duplicates.groups.map((group) => (
            <DuplicateCard
              key={group.key}
              group={group}
              isMerging={duplicates.isMerging}
              onMerge={duplicates.merge}
              isRelinking={duplicates.isRelinking}
              onRelink={duplicates.relink}
            />
          ))}
        </>
      )}
    </Page>
  );
}
