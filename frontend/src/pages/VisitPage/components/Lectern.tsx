import { useEffect, useRef, useState } from "react";

import type { LegalPages, VisitBookOut } from "../../../api/generated/model";
import { Modal } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import type { LegalKind } from "../../../lib/legalText";
import { LEGAL_ASKED_AGAIN_MS } from "../../../lib/visit";
import {
  LEGAL_TITLE,
  LegalLinks,
  LegalPageBody,
  LibraryNews,
} from "../../components";
import { usePublicLegalPages } from "../../hooks";
import { Catalogue } from "../../StationPage";
import {
  useLecternNews,
  useLecternPass,
  useWakeOnInput,
  useWelcomeRead,
} from "../hooks";
import AskByCard from "./AskByCard";
import MyCard from "./MyCard";
import WelcomeScreen from "./WelcomeScreen";

interface LecternProps {
  /** The reset between visitors, at once: `useClearBetweenVisitors`. */
  clear: () => void;
}

/**
 * One visitor's Lectern: the catalogue in the building, each title with a
 * request by a typed card number (Q131), and a small line for the staff
 * saying which Lectern this is and when its pass ends.
 *
 * **It starts on the welcome screen**, and the idle reset draws a new one by
 * its `key`, so the screen shows on start and at each reset, over a catalogue
 * the reset has already cleared, and never over a half finished search. The
 * first touch or key leaves it and puts the visitor in the search box.
 *
 * **Every request the catalogue draws goes to `/api/visit`**, the only routes
 * the Lectern's token reaches; anything else answers 401, which ends the pass
 * on this screen. Widening what is drawn means widening what the server lets a
 * Lectern read. The welcome screen's two reads are public and need no token,
 * and so does the legal pages' read under the catalogue (ticket 872).
 */
export default function Lectern({ clear }: LecternProps) {
  const { t, locale } = useTranslation();
  const pass = useLecternPass();
  const [asleep, setAsleep] = useState(true);
  const catalogue = useRef<HTMLDivElement>(null);

  useWakeOnInput(asleep, () => setAsleep(false));
  useEffect(() => {
    if (asleep) return;
    catalogue.current
      ?.querySelector<HTMLInputElement>('input[type="search"]')
      ?.focus();
  }, [asleep]);

  return (
    <>
      {/* Inert while covered, so a key cannot tab into what nobody can see. */}
      <div ref={catalogue} inert={asleep}>
        <div className="flex justify-end px-4 pt-3">
          <MyCard clearLectern={clear} />
        </div>
        <LecternNews />
        <Catalogue rowAction={askByCard} />
        <LecternLegalLinks />
        {pass && (
          <footer className="px-4 py-2 text-right text-xs text-paper-600 dark:text-paper-400">
            {t("lectern.pass", {
              label: pass.label,
              date: numericDate(pass.ends_at, locale),
            })}
          </footer>
        )}
      </div>
      {asleep && <Welcome />}
    </>
  );
}

/** Under each title, its request by a typed card, keyed so no answer carries to another row. */
function askByCard(book: VisitBookOut) {
  return <AskByCard key={book.id} bookId={book.id} />;
}

/**
 * The news an admin marked for the Lectern (owner, Q402 amended), above the
 * catalogue rather than on the welcome screen, whose words stay the three Q38
 * chose: the news is read by a visitor who has woken the screen.
 */
function LecternNews() {
  return (
    <div className="px-4 pt-3">
      <LibraryNews items={useLecternNews()} />
    </div>
  );
}

/** The welcome screen with its reads, which run afresh at each show. */
function Welcome() {
  const read = useWelcomeRead();
  return <WelcomeScreen screen={read.screen} profile={read.profile} />;
}

/**
 * The library's address and legal pages. **Each opens in a dialog**, since a
 * Lectern leaves its own screen for no address; a page the library publishes
 * elsewhere names that address there rather than linking to it.
 */
function LecternLegalLinks() {
  const legal = usePublicLegalPages(true, LEGAL_ASKED_AGAIN_MS).pages;
  const [open, setOpen] = useState<LegalKind | null>(null);
  return (
    <div className="px-4 pt-4">
      <LegalLinks pages={legal} onOpen={setOpen} />
      {open !== null && legal !== undefined && (
        <LegalDialog kind={open} pages={legal} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}

function LegalDialog({
  kind,
  pages,
  onClose,
}: {
  kind: LegalKind;
  pages: LegalPages;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Modal title={t(LEGAL_TITLE[kind])} onClose={onClose}>
      <LegalPageBody kind={kind} pages={pages} followable={false} />
    </Modal>
  );
}
