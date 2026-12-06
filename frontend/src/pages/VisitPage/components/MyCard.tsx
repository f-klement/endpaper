import { useEffect, useEffectEvent, useState } from "react";

import { Modal } from "../../../components";
import { useTranslation } from "../../../i18n";
import { STILL_THERE_MS } from "../../../lib/visit";
import {
  PatronCard,
  SignInForm,
  usePatronSession,
  type UsePatronResult,
} from "../../PatronPage";
import { useLecternPatronIdle } from "../hooks";

interface MyCardProps {
  /** The Lectern's reset between visitors, run once a patron who walked away is signed out. */
  clearLectern: () => void;
}

/**
 * A patron's own card at a Lectern (826 phase 5): a button that opens the
 * sign in, then the same card a patron reads at home, limits line included.
 *
 * **A token held while the panel is closed is signed out**, however the
 * panel closed: by hand, by the cap, or before the server answered a sign in.
 * That last is a race, not a corner: the sign in's `onSuccess` runs even after
 * the panel or the whole Lectern unmounted, and the card it opens is watched
 * by no idle and no cap, so the next visitor to press My card would read it.
 * The token lives in memory alone (`api/mutator.ts`), so a reload signs out
 * too.
 *
 * **The idle sign out clears the Lectern as well**, as the design has it: a
 * patron who walked away leaves the catalogue they browsed. Only once the sign
 * out is answered, because the reset drops the token the request still has to
 * carry.
 */
export default function MyCard({ clearLectern }: MyCardProps) {
  const { t } = useTranslation();
  const patron = usePatronSession();
  const [open, setOpen] = useState(false);
  const signOutUnwatched = useEffectEvent(() => patron.signOut());

  useEffect(() => {
    if (patron.signedIn && !open) signOutUnwatched();
  }, [patron.signedIn, open]);

  const walkedAway = () => {
    patron.signOut(clearLectern);
    setOpen(false);
  };
  const close = () => setOpen(false);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="px-3 py-2 rounded-lg border border-paper-200 text-sm font-semibold text-paper-800 hover:bg-paper-50 dark:border-paper-700 dark:text-paper-100 dark:hover:bg-paper-800"
      >
        {t("lectern.myCard")}
      </button>
      {open && (
        <Modal title={t("lectern.myCard")} onClose={close}>
          {patron.signedIn ? (
            <SignedIn
              patron={patron}
              onWalkedAway={walkedAway}
              onCapped={close}
            />
          ) : (
            <SignInForm patron={patron} atLectern />
          )}
        </Modal>
      )}
    </>
  );
}

/** The card, watched from the sign in by the Lectern's idle and cap. */
function SignedIn({
  patron,
  onWalkedAway,
  onCapped,
}: {
  patron: UsePatronResult;
  onWalkedAway: () => void;
  onCapped: () => void;
}) {
  const asking = useLecternPatronIdle(onWalkedAway, onCapped);
  return (
    <div className="space-y-4">
      {asking && <StillThere />}
      <PatronCard patron={patron} atLectern />
    </div>
  );
}

/**
 * The question before the idle signs out. Its button only has to be pressed:
 * any touch or key answers it (`useLecternPatronIdle`).
 */
function StillThere() {
  const { t } = useTranslation();
  return (
    <div
      role="alertdialog"
      aria-labelledby="lectern-still-there"
      className="rounded-lg border border-accent-300 bg-accent-50 p-4 space-y-2 dark:border-accent-700 dark:bg-paper-800"
    >
      <p
        id="lectern-still-there"
        className="font-semibold text-paper-900 dark:text-paper-100"
      >
        {t("lectern.stillThere")}
      </p>
      <p className="text-sm text-paper-700 dark:text-paper-300">
        {t("lectern.stillThereText", { seconds: STILL_THERE_MS / 1000 })}
      </p>
      <button
        type="button"
        className="w-full py-2.5 bg-accent-fill hover:bg-accent-fill-hover text-on-accent font-semibold rounded-lg text-sm"
      >
        {t("lectern.stillHere")}
      </button>
    </div>
  );
}
