import type {
  SuggestionDecisionInState,
  SuggestionOut,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import type { UsePurchaseSuggestionsResult } from "../hooks";

const QUIET = "text-paper-600 dark:text-paper-400";

/** The three decisions, each a button, in the order a suggestion moves through them. */
const DECISIONS: readonly {
  state: SuggestionDecisionInState;
  label: MessageKey;
}[] = [
  { state: "accepted", label: "maintain.suggestions.accept" },
  { state: "ordered", label: "maintain.suggestions.order" },
  { state: "declined", label: "maintain.suggestions.decline" },
];

/**
 * Titles patrons suggest the library buy (ticket 879, Q401), oldest first:
 * those nobody decided and those accepted and not yet ordered. Staff accept,
 * order or decline each, and the patron reads the state on their account.
 * Nothing at all while there is none, so a library not taking suggestions
 * draws no heading.
 */
export default function PurchaseSuggestions({
  suggestions,
  error,
  decide,
  deciding,
  decideFailed,
}: UsePurchaseSuggestionsResult) {
  const { t } = useTranslation();
  if (error)
    return (
      <ErrorState error={error} fallback={t("maintain.suggestions.failed")} />
    );
  if (suggestions.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold">
        {t("maintain.suggestions.title")}
      </h2>
      {decideFailed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {t("maintain.suggestions.decideFailed")}
        </p>
      )}
      <ul className="space-y-2">
        {suggestions.map((suggestion) => (
          <SuggestionRow
            key={suggestion.id}
            suggestion={suggestion}
            busy={deciding === suggestion.id}
            onDecide={(state) => decide(suggestion.id, state)}
          />
        ))}
      </ul>
    </section>
  );
}

/**
 * One suggestion: the title as typed, the patron's note, who sent it and
 * when. **The card is drawn as the server sends it**, as the reports above
 * draw it. An accepted one says so and offers the two decisions left.
 */
function SuggestionRow({
  suggestion,
  busy,
  onDecide,
}: {
  suggestion: SuggestionOut;
  busy: boolean;
  onDecide: (state: SuggestionDecisionInState) => void;
}) {
  const { t, locale } = useTranslation();
  const names = [suggestion.surname, suggestion.given_names]
    .filter(Boolean)
    .join(", ");
  const card =
    suggestion.card_number != null
      ? t("pickups.card", { card: suggestion.card_number })
      : t("pickups.cardEnding", { digits: suggestion.card_last_four });
  const accepted = suggestion.state === "accepted";
  const line = [names, card, shortMonthDate(suggestion.suggested_at, locale)];
  if (accepted) line.push(t("maintain.suggestions.accepted"));
  const offered = DECISIONS.filter(
    (decision) => !(accepted && decision.state === "accepted"),
  );
  return (
    <li className="space-y-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <p className="font-medium">
        {suggestion.title}
        {suggestion.author && (
          <span className={`font-normal ${QUIET}`}> · {suggestion.author}</span>
        )}
      </p>
      {suggestion.note && (
        <p className="whitespace-pre-line text-sm">{suggestion.note}</p>
      )}
      <p className={`text-sm ${QUIET}`}>{line.join(" · ")}</p>
      <div className="flex flex-wrap gap-2">
        {offered.map((decision) => (
          <Button
            key={decision.state}
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={() => onDecide(decision.state)}
          >
            {t(decision.label)}
          </Button>
        ))}
      </div>
    </li>
  );
}
