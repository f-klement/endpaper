import { useState } from "react";

import { Locale } from "../../../api/generated/model";
import { useLibraryMode } from "../../../app/hooks";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import SettingsSubPage from "../components/SettingsSubPage";
import MessageEditor from "./components/MessageEditor";
import MessageList from "./components/MessageList";
import { SHARED_CARD } from "./types";
import { useMailTexts, type UseMailTextsResult } from "./hooks";

const LANGUAGES: Record<Locale, MessageKey> = {
  en: "settings.language.en",
  de: "settings.language.de",
};

/**
 * Settings, Messages: the words the server writes to people, as the library
 * wants them said.
 *
 * Admin only: a member meets one sentence, as on every admin settings screen.
 * Not library only, since the staff digest and the address check go out in a
 * household too; the patron messages are left off the list outside library
 * mode, a filter that can only offer less than the server allows, never more.
 * One tab per language, the one in force marked: a text saved in another
 * waits until that language is in force (owner, Q283).
 */
export default function MailTextsSettingsPage() {
  const { t } = useTranslation();
  const texts = useMailTexts();
  const libraryMode = useLibraryMode();
  const [chosen, setChosen] = useState<Locale | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const listing = texts.listing;
  const locale = chosen ?? listing?.locale ?? Locale.en;

  return (
    <SettingsSubPage icon="mail" title={t("settings.mail.title")}>
      <LoadState texts={texts} />
      {listing !== undefined && (
        <>
          <p className="text-sm">{t("mailTexts.intro")}</p>
          <LanguageTabs
            inForce={listing.locale}
            locale={locale}
            onChoose={setChosen}
          />
          {open === null ? (
            <MessageList
              listing={listing}
              locale={locale}
              libraryMode={libraryMode}
              onOpen={setOpen}
            />
          ) : (
            <MessageEditor
              key={`${open} ${locale}`}
              listing={listing}
              card={open}
              locale={locale}
              texts={texts}
              onClose={() => setOpen(null)}
              onOpenShared={() => setOpen(SHARED_CARD)}
            />
          )}
        </>
      )}
    </SettingsSubPage>
  );
}

/** The listing on its way, a member's one sentence, or why it did not come. */
function LoadState({ texts }: { texts: UseMailTextsResult }) {
  const { t } = useTranslation();

  return (
    <>
      {texts.listing === undefined && texts.loadError == null && (
        <Spinner label={t("common.loading")} />
      )}
      {texts.isForbidden && (
        <p className="text-sm text-paper-600 text-center dark:text-paper-400">
          {t("settings.adminOnly")}
        </p>
      )}
      {texts.loadError != null && !texts.isForbidden && (
        <ErrorState
          error={texts.loadError}
          fallback={t("settings.couldNotLoad")}
        />
      )}
    </>
  );
}

interface LanguageTabsProps {
  /** The language mail goes out in today. */
  inForce: Locale;
  /** The tab open. */
  locale: Locale;
  onChoose: (language: Locale) => void;
}

/** One tab per language, the one in force marked. */
function LanguageTabs({ inForce, locale, onChoose }: LanguageTabsProps) {
  const { t } = useTranslation();

  return (
    <div role="tablist" className="flex gap-2">
      {Object.values(Locale).map((language) => (
        <button
          key={language}
          type="button"
          role="tab"
          aria-selected={language === locale}
          onClick={() => onChoose(language)}
          className={`rounded-lg px-3 py-1.5 text-sm ${language === locale ? "bg-accent-100 font-medium dark:bg-accent-900" : ""}`}
        >
          {language === inForce
            ? t("mailTexts.inForce", { language: t(LANGUAGES[language]) })
            : t(LANGUAGES[language])}
        </button>
      ))}
    </div>
  );
}
