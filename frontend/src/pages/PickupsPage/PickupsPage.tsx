import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import {
  InboxSort,
  InboxTab,
  type PickupInboxCountsOut,
} from "../../api/generated/model";
import { EmptyState, ErrorState, Spinner } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { HeldFor } from "../components";
import { inReadersWords } from "../refusals";
import FillRow from "./components/FillRow";
import PickupRow from "./components/PickupRow";
import {
  useFillAction,
  useFillable,
  useInbox,
  useInboxAction,
  type UseInboxActionResult,
  type UseInboxResult,
} from "./hooks";
import { TO_FILL, type PageTab } from "./types";

const TABS: { tab: PageTab; label: MessageKey; empty: MessageKey }[] = [
  {
    tab: InboxTab.to_fetch,
    label: "pickups.tab.toFetch",
    empty: "pickups.empty.toFetch",
  },
  {
    tab: InboxTab.on_the_counter,
    label: "pickups.tab.onTheCounter",
    empty: "pickups.empty.onTheCounter",
  },
  {
    tab: InboxTab.to_put_back,
    label: "pickups.tab.toPutBack",
    empty: "pickups.empty.toPutBack",
  },
  {
    tab: TO_FILL,
    label: "pickups.tab.toFill",
    empty: "pickups.empty.toFill",
  },
];

/** The refusals a verb answers, by the `code` the server sent (`lending.PickupRefused`). */
const REFUSALS: Record<string, MessageKey> = {
  not_to_fetch: "pickups.refused.notToFetch",
  not_live: "pickups.refused.notLive",
  nothing_to_put_back: "pickups.refused.nothingToPutBack",
};

/** The refusals a Fill answers, by the `code` the server sent (`lending.HoldRefused`). */
const FILL_REFUSALS: Record<string, MessageKey> = {
  not_waiting: "holds.refused.notWaiting",
  nothing_in: "pickups.refused.nothingIn",
};

const SORTS: { sort: InboxSort; label: MessageKey }[] = [
  { sort: InboxSort.shelf, label: "pickups.sort.shelf" },
  { sort: InboxSort.surname, label: "pickups.sort.surname" },
];

/** The order a list opens in, as the server reads it with no `sort`. */
function defaultSort(tab: InboxTab): InboxSort {
  return tab === InboxTab.on_the_counter ? InboxSort.surname : InboxSort.shelf;
}

interface PickupsPageProps {
  /** A joined station, which has no Desk page link to go back by. */
  atStation?: boolean;
  /**
   * What a member's own route draws below the inbox, the print queue. A slot
   * and not an import: the print doors carry no station mark, so a station's
   * module graph must not reach them.
   */
  below?: ReactNode;
}

/**
 * The fetch inbox (ticket 825, pickup design section 2): the copies to fetch
 * from the shelf, the copies on the counter until their date, the copies to
 * put back, and the titles to fill (ticket 843). Every member's in library
 * mode, and a station's (Q109). Below them, what the member's route
 * hands in (the print queue).
 */
export default function PickupsPage({
  atStation = false,
  below,
}: PickupsPageProps) {
  const { t } = useTranslation();
  const [tab, setTab] = useState<PageTab>(InboxTab.to_fetch);
  const [sort, setSort] = useState<InboxSort | null>(null);
  const inbox = useInbox(tab, sort);
  const action = useInboxAction();

  return (
    <div className="mx-auto max-w-2xl space-y-4 p-4">
      {!atStation && (
        <Link
          to="/desk"
          className="text-sm text-accent-700 dark:text-accent-200"
        >
          {t("pickups.backToDesk")}
        </Link>
      )}
      <h1 className="text-2xl font-semibold">{t("pickups.title")}</h1>
      <Tabs
        tab={tab}
        counts={inbox.counts}
        onChange={(next) => {
          setTab(next);
          setSort(null);
        }}
      />
      {tab === TO_FILL ? (
        <ToFill />
      ) : (
        <PickupList
          tab={tab}
          order={sort ?? defaultSort(tab)}
          onSort={setSort}
          inbox={inbox}
          action={action}
        />
      )}
      {below}
    </div>
  );
}

/** One list of pickups, its order switch, and what the last verb did. */
function PickupList({
  tab,
  order,
  onSort,
  inbox,
  action,
}: {
  tab: InboxTab;
  order: InboxSort;
  onSort: (sort: InboxSort) => void;
  inbox: UseInboxResult;
  action: UseInboxActionResult;
}) {
  const { t } = useTranslation();
  const current = TABS.find((entry) => entry.tab === tab)!;
  return (
    <>
      <div
        role="group"
        aria-label={t("pickups.sort.label")}
        className="flex gap-2"
      >
        {SORTS.map((entry) => (
          <button
            key={entry.sort}
            type="button"
            aria-pressed={order === entry.sort}
            onClick={() => onSort(entry.sort)}
            className="rounded-lg px-3 py-1 text-sm text-paper-700 aria-pressed:bg-accent-100 aria-pressed:text-accent-800 dark:text-paper-200 dark:aria-pressed:bg-accent-900 dark:aria-pressed:text-accent-100"
          >
            {t(entry.label)}
          </button>
        ))}
      </div>
      <Outcome action={action} />
      {inbox.error != null ? (
        <ErrorState error={inbox.error} fallback={t("pickups.loadFailed")} />
      ) : inbox.isLoading ? (
        <Spinner label={t("common.loading")} />
      ) : inbox.rows.length === 0 ? (
        <EmptyState icon="handshake" title={t(current.empty)} />
      ) : (
        <>
          <ul className="space-y-2">
            {inbox.rows.map((row) => (
              <PickupRow
                key={row.id}
                row={row}
                tab={tab}
                busy={action.pendingId === row.id}
                onAct={action.act}
              />
            ))}
          </ul>
          <FirstOf shown={inbox.rows.length} total={inbox.counts?.[tab]} />
        </>
      )}
    </>
  );
}

/**
 * To fill (ticket 843): each title with a copy in and a patron waiting, with
 * Fill, whose answer names the patron and offers Ready as a desk return does.
 * No order switch: the list is first placed first.
 */
function ToFill() {
  const { t } = useTranslation();
  const fillable = useFillable();
  const action = useFillAction();
  return (
    <>
      {action.error != null && (
        <ErrorState
          error={inReadersWords(action.error, t, FILL_REFUSALS)}
          fallback={t("pickups.actionFailed")}
        />
      )}
      {action.held && (
        <HeldFor key={action.held.pickup_id} held={action.held} />
      )}
      {fillable.error != null ? (
        <ErrorState
          error={fillable.error}
          fallback={t("pickups.fillLoadFailed")}
        />
      ) : fillable.isLoading ? (
        <Spinner label={t("common.loading")} />
      ) : fillable.rows.length === 0 ? (
        <EmptyState icon="handshake" title={t("pickups.empty.toFill")} />
      ) : (
        <ul className="space-y-2">
          {fillable.rows.map((row) => (
            <FillRow
              key={row.hold_id}
              row={row}
              busy={action.pendingId === row.hold_id}
              onFill={action.fill}
            />
          ))}
        </ul>
      )}
    </>
  );
}

/**
 * Where a list holds fewer rows than its tab counts: the server lists at most
 * `lending.INBOX_MAX`, and a backlog's tail would otherwise go unsaid. The
 * list and the counts poll together and every verb drops both, so the two
 * disagree only for a moment.
 */
function FirstOf({
  shown,
  total,
}: {
  shown: number;
  total: number | undefined;
}) {
  const { t } = useTranslation();
  if (total === undefined || total <= shown) return null;
  return (
    <p className="text-xs text-paper-600 dark:text-paper-400">
      {t("pickups.firstOf", { shown, total })}
    </p>
  );
}

function Tabs({
  tab,
  counts,
  onChange,
}: {
  tab: PageTab;
  counts: PickupInboxCountsOut | undefined;
  onChange: (tab: PageTab) => void;
}) {
  const { t } = useTranslation();
  return (
    <div role="tablist" className="flex flex-wrap gap-2">
      {TABS.map((entry) => (
        <button
          key={entry.tab}
          type="button"
          role="tab"
          aria-selected={tab === entry.tab}
          onClick={() => onChange(entry.tab)}
          className="rounded-lg px-3 py-1.5 text-sm font-medium text-paper-700 hover:bg-paper-100 aria-selected:bg-accent-100 aria-selected:text-accent-800 dark:text-paper-200 dark:hover:bg-paper-800 dark:aria-selected:bg-accent-900 dark:aria-selected:text-accent-100"
        >
          {counts === undefined
            ? t(entry.label)
            : t("pickups.tabCount", {
                label: t(entry.label),
                count: counts[entry.tab],
              })}
        </button>
      ))}
    </div>
  );
}

/**
 * What the last verb did: a refusal in the desk's words, where a Not found
 * sent the pickup, or who a put back copy was kept for (ticket 843).
 */
function Outcome({ action }: { action: UseInboxActionResult }) {
  const { t } = useTranslation();
  if (action.error != null) {
    return (
      <ErrorState
        error={inReadersWords(action.error, t, REFUSALS)}
        fallback={t("pickups.actionFailed")}
      />
    );
  }
  const held = action.done?.pickup.held_for;
  if (held) return <HeldFor key={held.pickup_id} held={held} />;
  if (action.done?.verb !== "notFound") return null;
  const passed = action.done.pickup.passed_on_to_book_id != null;
  return (
    <p role="status" className="text-sm text-paper-700 dark:text-paper-200">
      {t(passed ? "pickups.passedOn" : "pickups.nothingElseIn")}
    </p>
  );
}
