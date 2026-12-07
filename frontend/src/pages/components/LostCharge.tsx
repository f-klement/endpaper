import { useState } from "react";

import type { Locale, ReplacementOut } from "../../api/generated/model";
import { useTranslation, type MessageKey } from "../../i18n";
import {
  decimalSeparator,
  feeForInput,
  formatFee,
  parseFee,
} from "../../lib/money";
import { useLostChargeQuote } from "../hooks";
import { UNREADABLE, type ChargeBoxProps, type Chosen } from "./LoanLoss";

/**
 * The replacement, prefilled with what the server would charge and naming
 * where that figure came from, and the processing fee beside it. Drawn once
 * the quote and the fee settings are read, and only where fees are in force:
 * elsewhere a typed amount is refused, as nobody can owe it.
 *
 * **Its own module, out of the `pages/components` barrel**, and handed to
 * `LoanLossVerbs` by the screens that offer it: the fee settings it reads are
 * an admin's, and the station's screen imports that barrel, so a box drawn from
 * `LoanLoss.tsx` would put the read among the routes `StationPage.test.tsx`
 * refuses a station's token.
 */
export default function LostCharge({ loanId, onChange }: ChargeBoxProps) {
  const { t } = useTranslation();
  const charge = useLostChargeQuote(loanId);
  if (charge.error != null) {
    return <p className="text-sm">{t("loans.replacementUnread")}</p>;
  }
  if (!charge.chargeable || charge.quote === undefined) return null;
  return (
    <ChargeBox
      quote={charge.quote}
      currency={charge.currency ?? ""}
      exponent={charge.exponent ?? 0}
      onChange={onChange}
    />
  );
}

function ChargeBox({
  quote,
  currency,
  exponent,
  onChange,
}: {
  quote: ReplacementOut;
  currency: string;
  exponent: number;
  onChange: (chosen: Chosen) => void;
}) {
  const { t, locale } = useTranslation();
  // Frozen at the first render: a refetch of the quote with a new amount would
  // otherwise read the untouched box as typed, and send the stale figure.
  const [prefill] = useState(() =>
    feeForInput(quote.amount_minor, exponent, locale),
  );
  const [draft, setDraft] = useState(prefill);
  const chosen = chosenOf(draft, prefill, exponent, locale);
  const charged = chosen === undefined ? quote.amount_minor : chosen;
  const type = (value: string) => {
    setDraft(value);
    onChange(chosenOf(value, prefill, exponent, locale));
  };
  return (
    <div className="space-y-1 text-sm">
      <label className="block">
        <span className="block text-paper-700 mb-1 dark:text-paper-300">
          {t("loans.replacement", { currency })}
        </span>
        <input
          type="text"
          value={draft}
          inputMode="decimal"
          autoComplete="off"
          onChange={(event) => type(event.target.value)}
          className="w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
        />
      </label>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {chosen === UNREADABLE
          ? t("fees.unreadableAmount", { separator: decimalSeparator(locale) })
          : t(sourceOf(chosen, quote))}
      </p>
      {quote.processing_minor !== null && typeof charged === "number" && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("loans.processingBeside", {
            amount: formatFee(
              quote.processing_minor,
              currency,
              exponent,
              locale,
            ),
          })}
        </p>
      )}
    </div>
  );
}

/** What the box holds, as the declare sends it; the prefill untouched sends nothing. */
function chosenOf(
  draft: string,
  prefill: string,
  exponent: number,
  locale: Locale,
): Chosen {
  if (draft === prefill) return undefined;
  const typed = parseFee(draft, exponent, locale);
  return typed === undefined ? UNREADABLE : typed;
}

/** The line under the box: where the amount comes from, or that none is charged. */
function sourceOf(chosen: Chosen, quote: ReplacementOut): MessageKey {
  if (chosen === null) return "loans.replacementCleared";
  if (chosen !== undefined) return "loans.replacementTyped";
  if (quote.source === "price") return "loans.replacementFromPrice";
  if (quote.source === "default") return "loans.replacementFromDefault";
  return "loans.replacementNone";
}
