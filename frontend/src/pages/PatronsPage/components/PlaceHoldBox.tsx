import { useState } from "react";

import type { BookOut, HoldPlacedOut } from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { SearchBar } from "../../components";
import {
  type HoldAnswer,
  type UsePlaceHoldResult,
  usePlaceHold,
  useTitleSearch,
} from "../hooks";

/** The refusals of a placing this box words itself, by the server's `code`. */
const REFUSALS: Record<string, MessageKey> = {
  not_holdable: "holds.refused.notHoldable",
  already_has_it: "holds.refused.alreadyHasIt",
  already_waiting: "holds.refused.alreadyWaiting",
  patron_blocked: "holds.refused.patronBlocked",
  request_limit: "holds.refused.requestLimit",
  lost_race: "holds.refused.lostRace",
};

const HEADING = "text-xs font-medium text-paper-700 dark:text-paper-300";
const QUIET = "text-xs text-paper-600 dark:text-paper-400";

/**
 * Place a hold for this patron from their record (ticket 843): find the
 * title, then place. Where every copy is out the patron joins the queue and
 * reads their place in it; where one is in, the server puts it aside instead.
 * **An admin alone passes the request limit**, and the server refuses a
 * member that flag whatever this offers.
 */
export default function PlaceHoldBox({
  patronId,
  isAdmin,
}: {
  patronId: number;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const search = useTitleSearch(term);
  const hold = usePlaceHold(patronId);
  return (
    <section className="border-t border-paper-200 pt-3 dark:border-paper-700">
      <h3 className={HEADING}>{t("holds.place.title")}</h3>
      <div className="my-2">
        <SearchBar
          onSearch={setTerm}
          label={t("holds.place.search")}
          placeholder={t("holds.place.searchPlaceholder")}
        />
      </div>
      {search.isLoading && <Spinner label={t("common.loading")} />}
      {search.error != null && (
        <ErrorState
          error={search.error}
          fallback={t("holds.place.couldNotFind")}
        />
      )}
      {search.hasTerm && !search.isLoading && search.books.length === 0 && (
        <p className={QUIET}>{t("holds.place.noMatch")}</p>
      )}
      <ul className="grid gap-2">
        {search.books.map((book) => (
          <TitleRow key={book.id} book={book} hold={hold} isAdmin={isAdmin} />
        ))}
      </ul>
    </section>
  );
}

/** One copy found, its Place hold, and the answer when it was the one asked. */
function TitleRow({
  book,
  hold,
  isAdmin,
}: {
  book: BookOut;
  hold: UsePlaceHoldResult;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  const answer = hold.answer?.bookId === book.id ? hold.answer : null;
  return (
    <li>
      <div className="flex items-center justify-between gap-2">
        <span>
          {book.title}
          {book.author && <span className={QUIET}> {book.author}</span>}
        </span>
        <Button
          size="sm"
          variant="secondary"
          disabled={hold.isPlacing}
          onClick={() => hold.place(book.id)}
        >
          {t("holds.place.place")}
        </Button>
      </div>
      {answer !== null && (
        <Answer answer={answer} hold={hold} isAdmin={isAdmin} />
      )}
    </li>
  );
}

/** What the placing did, or why it was refused, with an admin's way past the limit. */
function Answer({
  answer,
  hold,
  isAdmin,
}: {
  answer: HoldAnswer;
  hold: UsePlaceHoldResult;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  if ("placed" in answer) {
    return (
      <p role="status" className={QUIET}>
        {placedText(answer, t)}
      </p>
    );
  }
  const refusal = refusalOf(answer.refused);
  if (refusal === null) {
    return (
      <ErrorState
        error={answer.refused}
        fallback={t("holds.place.couldNotPlace")}
      />
    );
  }
  return (
    <div role="alert" className="text-xs text-danger-600 dark:text-danger-300">
      <p>{t(refusal)}</p>
      {isAdmin && refusal === REFUSALS.request_limit && (
        <Button
          size="sm"
          variant="secondary"
          disabled={hold.isPlacing}
          onClick={() => hold.place(answer.bookId, true)}
        >
          {t("holds.place.anyway")}
        </Button>
      )}
    </div>
  );
}

/**
 * "In the queue, number 3" or, where a copy was in, "put aside", to read in
 * the room where that copy is on a reading room shelf (ticket 848).
 */
function placedText(
  answer: Extract<HoldAnswer, { placed: unknown }>,
  t: Translate,
): string {
  if (answer.placed.outcome === "pickup") return pickupText(answer.placed, t);
  const position = answer.placed.hold?.position;
  return position == null
    ? t("holds.place.queuedNoPlace")
    : t("holds.place.queued", { position });
}

function pickupText(placed: HoldPlacedOut, t: Translate): string {
  return placed.in_building
    ? t("holds.place.putAsideReadingRoom")
    : t("holds.place.putAside");
}

/** The message key for a refusal this box words, or null for any other error. */
function refusalOf(error: unknown): MessageKey | null {
  if (!(error instanceof ApiError) || error.code === undefined) return null;
  return Object.hasOwn(REFUSALS, error.code)
    ? (REFUSALS[error.code] ?? null)
    : null;
}
