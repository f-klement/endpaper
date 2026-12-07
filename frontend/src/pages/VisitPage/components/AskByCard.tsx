import { useId, useState, type FormEvent } from "react";

import { Button } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { useAskByCard, type TypedCardAsk } from "../hooks";

/** What each answer says under the form; nothing before the first send. */
const ANSWER_TEXT: Record<Exclude<TypedCardAsk, "idle">, MessageKey> = {
  mistyped: "lectern.ask.mistyped",
  sending: "lectern.ask.sending",
  sent: "lectern.ask.sent",
  tooMany: "lectern.ask.tooMany",
  failed: "lectern.ask.failed",
};

/** The answers that refuse, read out as an alert rather than a status. */
const REFUSED: ReadonlySet<TypedCardAsk> = new Set([
  "mistyped",
  "tooMany",
  "failed",
]);

/**
 * Ask for one title at a Lectern by typing a library card number (Q131).
 *
 * **Closed until asked**, so a row is one button until a visitor wants it.
 * **The same thanks for every number sent**: the server answers a holder's, a
 * stranger's and a refused one alike, and this screen says no more than it
 * does. The number field is cleared once sent, so the next visitor at the
 * Lectern does not find it, and kept on a mistype, to be corrected.
 */
export default function AskByCard({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const asking = useAskByCard(bookId);
  const [open, setOpen] = useState(false);
  const [card, setCard] = useState("");
  const id = useId();

  if (!open) {
    return (
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
        {t("lectern.ask.open")}
      </Button>
    );
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (card.trim() === "" || asking.state === "sending") return;
    if (asking.ask(card)) setCard("");
  };

  return (
    <form onSubmit={submit} className="mt-2 space-y-2">
      <label
        htmlFor={id}
        className="block text-xs font-medium text-paper-600 dark:text-paper-300"
      >
        {t("lectern.ask.cardLabel")}
      </label>
      <div className="flex gap-2">
        <input
          id={id}
          type="text"
          autoComplete="off"
          value={card}
          onChange={(event) => setCard(event.target.value)}
          className="w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
        />
        <Button size="sm" type="submit">
          {t("lectern.ask.send")}
        </Button>
      </div>
      <Answer state={asking.state} />
    </form>
  );
}

function Answer({ state }: { state: TypedCardAsk }) {
  const { t } = useTranslation();
  if (state === "idle") return null;
  return (
    <p
      role={REFUSED.has(state) ? "alert" : "status"}
      className="text-sm text-paper-700 dark:text-paper-300"
    >
      {t(ANSWER_TEXT[state])}
    </p>
  );
}
