import { useState, type FormEvent } from "react";

import type {
  OwnSuggestionOut,
  SuggestionState,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import {
  usePatronOwnSuggestions,
  type UsePatronSuggestionsResult,
} from "../hooks";

const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-paper-600 dark:text-paper-400";
const QUIET = "text-sm text-paper-600 dark:text-paper-400";

/** What each state reads as on the patron's own list. */
const STATE_TEXT: Record<SuggestionState, MessageKey> = {
  suggested: "patron.suggestions.stateSuggested",
  accepted: "patron.suggestions.stateAccepted",
  ordered: "patron.suggestions.stateOrdered",
  declined: "patron.suggestions.stateDeclined",
};

/**
 * The signed in patron's suggestions of a title to buy (ticket 879, Q401): a
 * form to send one, then each sent with where it stands, the latest first.
 * **Nothing at all while the library takes no suggestions**, which is
 * the server's answer too.
 */
export default function MySuggestions({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const mine = usePatronOwnSuggestions(signedIn);
  if (!mine.taken) return null;
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.suggestions.title")}</h3>
      <SuggestForm mine={mine} />
      <List mine={mine} />
    </section>
  );
}

/**
 * Title, author and a note, emptied once the server took them. The three
 * `maxLength`s repeat the backend's `TITLE_MAX`, `AUTHOR_LINE_MAX` and
 * `SUGGESTION_NOTE_MAX`; past one, the server's 422 reads as "could not send".
 */
function SuggestForm({ mine }: { mine: UsePatronSuggestionsResult }) {
  const { t } = useTranslation();
  const [title, setTitle] = useState("");
  const [author, setAuthor] = useState("");
  const [note, setNote] = useState("");
  const send = (event: FormEvent) => {
    event.preventDefault();
    mine.suggest({ title, author, note }, () => {
      setTitle("");
      setAuthor("");
      setNote("");
    });
  };
  return (
    <form onSubmit={send} className="space-y-2 text-sm">
      <label className="flex flex-col gap-1">
        {t("patron.suggestions.titleField")}
        <input
          required
          maxLength={500}
          className="field"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1">
        {t("patron.suggestions.authorField")}
        <input
          maxLength={500}
          className="field"
          value={author}
          onChange={(event) => setAuthor(event.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1">
        {t("patron.suggestions.noteField")}
        <textarea
          maxLength={1000}
          rows={2}
          className="field"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      <Button type="submit" size="sm" isLoading={mine.isSuggesting}>
        {t("patron.suggestions.send")}
      </Button>
      {mine.sent && <p role="status">{t("patron.suggestions.sent")}</p>}
      {mine.refusal !== null && (
        <p role="alert" className="text-red-700 dark:text-red-400">
          {t(
            mine.refusal === "tooMany"
              ? "patron.suggestions.tooMany"
              : "patron.suggestions.couldNotSend",
          )}
        </p>
      )}
    </form>
  );
}

function List({ mine }: { mine: UsePatronSuggestionsResult }) {
  const { t } = useTranslation();
  if (mine.suggestions === undefined) {
    return mine.error != null ? (
      <ErrorState
        error={mine.error}
        fallback={t("patron.suggestions.couldNotLoad")}
      />
    ) : null;
  }
  if (mine.suggestions.length === 0) return null;
  return (
    <ul className="space-y-3">
      {mine.suggestions.map((suggestion) => (
        <Sent key={suggestion.id} suggestion={suggestion} />
      ))}
    </ul>
  );
}

/** One suggestion: the title as sent, when, and where it stands. */
function Sent({ suggestion }: { suggestion: OwnSuggestionOut }) {
  const { t, locale } = useTranslation();
  const sentOn = t("patron.suggestions.sentOn", {
    date: longMonthDate(suggestion.suggested_at, locale),
  });
  const decidedOn =
    suggestion.decided_at == null
      ? ""
      : ` ${t("patron.suggestions.decidedOn", {
          date: longMonthDate(suggestion.decided_at, locale),
        })}`;
  return (
    <li className="space-y-1">
      <p className="text-sm">
        <span className="font-semibold text-paper-900 dark:text-paper-100">
          {suggestion.title}
        </span>
        {suggestion.author && (
          <span className="block text-paper-700 dark:text-paper-300">
            {suggestion.author}
          </span>
        )}
      </p>
      <p className={QUIET}>
        {sentOn} {t(STATE_TEXT[suggestion.state])}
        {decidedOn}
      </p>
    </li>
  );
}
