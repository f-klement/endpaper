import { useState } from "react";

import type {
  PatronGuarantorOut,
  PatronOut,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { patronFullName } from "../../types";
import { useGuarantor, type UseGuarantorResult } from "../hooks";

const QUIET = "text-sm text-paper-700 mt-0.5 dark:text-paper-300";
const LINK =
  "text-xs text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400";

/**
 * Who answers for this patron, or whom this patron answers for (ticket 885,
 * owner Q403): the admin names a guarantor by their card and takes one away.
 *
 * **One level only, as the server enforces**: a patron who answers for
 * others is offered no guarantor, so the box only says whom they answer for.
 * Names and cards alone, no contact: each is one search away on the register.
 */
export default function GuarantorBox({ patron }: { patron: PatronOut }) {
  const { t } = useTranslation();
  const guarantor = useGuarantor();
  const answersFor = patron.guarantees ?? [];
  return (
    <section className="mt-3 border-t border-paper-200 pt-2 dark:border-paper-700">
      <h3 className="text-xs font-medium text-paper-700 dark:text-paper-300">
        {t("patronGuarantor.title")}
      </h3>
      {answersFor.length > 0 ? (
        <p className={QUIET}>
          {t("patronGuarantor.answersFor", {
            names: answersFor.map(namedWithCard).join("; "),
          })}
        </p>
      ) : (
        <Guarantor patron={patron} guarantor={guarantor} />
      )}
      {guarantor.error != null && (
        <ErrorState
          error={refusal(guarantor.error.cause, t)}
          fallback={t(
            guarantor.error.write === "set"
              ? "patronGuarantor.couldNotSet"
              : "patronGuarantor.couldNotClear",
          )}
        />
      )}
    </section>
  );
}

/** The name, and the card where the server sent it: an export sends none. */
function namedWithCard(person: PatronGuarantorOut): string {
  const name = patronFullName(person);
  return person.card_number == null ? name : `${name} (${person.card_number})`;
}

/** The guarantor named, with a way to take them away, or a way to name one. */
function Guarantor({
  patron,
  guarantor,
}: {
  patron: PatronOut;
  guarantor: UseGuarantorResult;
}) {
  const { t } = useTranslation();
  const named = patron.guaranteed_by;
  if (named == null)
    return <NameGuarantor patron={patron} guarantor={guarantor} />;
  return (
    <>
      <p className={QUIET}>
        {t("patronGuarantor.by", { name: namedWithCard(named) })}
      </p>
      <button
        type="button"
        disabled={guarantor.isBusy}
        onClick={() => {
          const ask = t("patronGuarantor.clearConfirm", {
            name: patronFullName(named),
            patron: patronFullName(patron),
          });
          if (confirm(ask)) guarantor.clear(patron);
        }}
        className={LINK}
      >
        {t("patronGuarantor.clear")}
      </button>
    </>
  );
}

/** A card field, opened on asking, since most patrons never have a guarantor. */
function NameGuarantor({
  patron,
  guarantor,
}: {
  patron: PatronOut;
  guarantor: UseGuarantorResult;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [card, setCard] = useState("");
  if (!open) {
    return (
      <>
        <p className={QUIET}>{t("patronGuarantor.none")}</p>
        <button type="button" onClick={() => setOpen(true)} className={LINK}>
          {t("patronGuarantor.name")}
        </button>
      </>
    );
  }
  return (
    <form
      className="flex flex-wrap items-end gap-2 mt-1"
      onSubmit={(event) => {
        event.preventDefault();
        guarantor.set(patron, card.trim(), () => {
          setOpen(false);
          setCard("");
        });
      }}
    >
      <label className="text-xs text-paper-700 dark:text-paper-300">
        {t("patronGuarantor.card")}
        <input
          value={card}
          onChange={(event) => setCard(event.target.value)}
          className="block px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        />
      </label>
      <Button
        type="submit"
        size="sm"
        disabled={card.trim() === ""}
        isLoading={guarantor.isBusy}
      >
        {t("common.save")}
      </Button>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          setOpen(false);
          setCard("");
        }}
      >
        {t("common.cancel")}
      </Button>
    </form>
  );
}

/** The server's refusals, by the `code` it sent (`routers/patrons.py::set_guarantor`). */
const REFUSALS: Readonly<Record<string, MessageKey>> = {
  guarantor_unknown: "patronGuarantor.refused.unknown",
  own_guarantor: "patronGuarantor.refused.own",
  guarantor_has_a_guarantor: "patronGuarantor.refused.hasGuarantor",
  child_guarantees_others: "patronGuarantor.refused.guaranteesOthers",
  card_withdrawn: "patronGuarantor.refused.withdrawn",
};

function refusal(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || error.code === undefined) return error;
  const key = REFUSALS[error.code];
  return key === undefined ? error : t(key);
}
