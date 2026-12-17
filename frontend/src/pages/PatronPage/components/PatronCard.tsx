import { ErrorState, Spinner } from "../../../components";
import type { PasswordSetVia, PatronMeOut } from "../../../api/generated/model";
import { useTranslation, type MessageKey } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import {
  LECTERN_PATRON_CAP_MS,
  LECTERN_PATRON_IDLE_MS,
} from "../../../lib/visit";
import { PATRON_HOME_IDLE_MS, type UsePatronResult } from "../hooks";
import Guaranteed from "./Guaranteed";
import MyContact from "./MyContact";
import MyDueDates from "./MyDueDates";
import MyFees from "./MyFees";
import MyList from "./MyList";
import MyLibraryCard from "./MyLibraryCard";
import MyLoans from "./MyLoans";
import MySuggestions from "./MySuggestions";

/** How the password was last set, so a reset the patron did not ask for shows. */
const SET_VIA_TEXT: Record<PasswordSetVia, MessageKey> = {
  invite: "patron.passwordSetInvite",
  mail: "patron.passwordSetMail",
  desk: "patron.passwordSetDesk",
  self: "patron.passwordSetSelf",
};

/**
 * A signed in patron: their first name, their names on the record and their
 * card's last four, when their password was last set, until when their card is
 * valid where the library says so, their own loans, private list and fees,
 * and Sign out.
 * The Lectern's panel draws the same, saying its own idle (`atLectern`),
 * **except the whole card, the due dates feed, the contact details and the
 * purchase suggestions**,
 * which stand at home alone (`AtHome`):
 * a Lectern stands in a public room, and the server refuses them there too.
 */
export default function PatronCard({
  patron,
  atLectern = false,
}: {
  patron: UsePatronResult;
  atLectern?: boolean;
}) {
  const { t, locale } = useTranslation();
  const { me } = patron;

  return (
    <div className="space-y-4">
      {me === undefined ? (
        <Answering patron={patron} />
      ) : (
        <>
          <h2 className="text-lg font-semibold text-paper-900 dark:text-paper-100">
            {me.first_name === ""
              ? t("patron.helloNoName")
              : t("patron.hello", { name: me.first_name })}
          </h2>
          <p className="text-sm text-paper-700 dark:text-paper-300">
            {t("patron.recordName", { name: recordName(me) })}
          </p>
          {me.card_last_four != null && (
            <p className="text-sm text-paper-700 dark:text-paper-300">
              {t("patron.cardEnding", { digits: me.card_last_four })}
            </p>
          )}
          <p className="text-sm text-paper-700 dark:text-paper-300">
            {t(SET_VIA_TEXT[me.password_set_via], {
              date: longMonthDate(me.password_set_at, locale),
            })}
          </p>
          {me.valid_until != null && (
            <p className="text-sm text-paper-700 dark:text-paper-300">
              {t("patron.validUntil", {
                date: longMonthDate(me.valid_until, locale),
              })}
            </p>
          )}
          <MyLoans signedIn={patron.signedIn} atLectern={atLectern} />
          <MyList signedIn={patron.signedIn} />
          <MyFees signedIn={patron.signedIn} atLectern={atLectern} />
          {!atLectern && <AtHome signedIn={patron.signedIn} />}
        </>
      )}
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {atLectern
          ? t("lectern.patronIdle", {
              seconds: LECTERN_PATRON_IDLE_MS / 1000,
              minutes: LECTERN_PATRON_CAP_MS / 60_000,
            })
          : t("patron.idle", { count: PATRON_HOME_IDLE_MS / 60_000 })}
      </p>
      <button
        type="button"
        onClick={() => patron.signOut()}
        disabled={patron.isSigningOut}
        className="w-full py-2.5 rounded-lg border border-paper-200 text-sm font-semibold text-paper-800 hover:bg-paper-50 dark:border-paper-700 dark:text-paper-100 dark:hover:bg-paper-800"
      >
        {patron.isSigningOut ? t("patron.signingOut") : t("patron.signOut")}
      </button>
    </div>
  );
}

/** The names on the record, given names first where the record has them. */
function recordName(me: PatronMeOut): string {
  return [me.given_names, me.surname].filter(Boolean).join(" ");
}

/** While `/api/patron/me` is out, or what it said when it failed short of a 401. */
function Answering({ patron }: { patron: UsePatronResult }) {
  const { t } = useTranslation();
  if (patron.meError != null) {
    return (
      <ErrorState error={patron.meError} fallback={t("patron.couldNotLoad")} />
    );
  }
  return <Spinner label={t("common.loading")} />;
}

/** What a Lectern never draws: the whole card, the due dates feed, the contact details and the purchase suggestions. */
function AtHome({ signedIn }: { signedIn: boolean }) {
  return (
    <>
      <MyLibraryCard signedIn={signedIn} />
      <MyDueDates signedIn={signedIn} />
      <MyContact signedIn={signedIn} />
      <MySuggestions signedIn={signedIn} />
      <Guaranteed signedIn={signedIn} />
    </>
  );
}
