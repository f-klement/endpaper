import { useState } from "react";

import type {
  Locale,
  MailMessageOut,
  MailTextKeyOut,
  MailTextOut,
  MailTextsOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import {
  refusalsOf,
  useMailPreview,
  type UseMailTextsResult,
  type WriteCallbacks,
} from "../hooks";
import { changedEdits, MESSAGE_TITLES, savedText, SHARED_CARD } from "../types";
import PreviewPane from "./PreviewPane";
import TextField, { keyLabel } from "./TextField";

const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

/** A card's title: the message's, or the shared words'. */
export function cardTitle(t: Translate, card: string): string {
  if (card === SHARED_CARD) return t("mailTexts.group.shared");
  const title = MESSAGE_TITLES[card];
  return title === undefined ? card : t(title);
}

interface MessageEditorProps {
  listing: MailTextsOut;
  /** A message's name, or `SHARED_CARD`. */
  card: string;
  locale: Locale;
  texts: UseMailTextsResult;
  onClose: () => void;
  onOpenShared: () => void;
}

/**
 * One card's texts in one language, its preview beside them.
 *
 * Holds only the admin's edits; every other value is the listing's. A save
 * sends every edited key at once and the server stores none when it refuses
 * one, so the refusals of this editor's last write and of the latest preview
 * are both drawn on their fields. A write's refusal of a key goes once the
 * key is edited again.
 */
export default function MessageEditor({
  listing,
  card,
  locale,
  texts,
  onClose,
  onOpenShared,
}: MessageEditorProps) {
  const { t } = useTranslation();
  const found = cardOf(listing, card);
  const title = cardTitle(t, card);
  const editor = useCardEditor(texts, locale, card, found, title);

  return (
    <SettingsSection title={title} icon="mail">
      <div className="space-y-4">
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t("mailTexts.backToList")}
        </Button>
        <SharedNote message={found.message} onOpenShared={onOpenShared} />
        {found.keys.map((entry) => (
          <KeyEditor
            key={entry.key}
            entry={entry}
            locale={locale}
            value={editor.valueOf(entry)}
            edited={editor.edits[entry.key] !== undefined}
            refusal={editor.refusalOn(entry.key)}
            security={found.security}
            disabled={texts.isWriting}
            onChange={(value) => editor.edit(entry.key, value)}
            onKeepMine={(text) => editor.keepMine(entry.key, text)}
            onReset={() => editor.resetKey(entry.key)}
          />
        ))}
        <CardActions editor={editor} isWriting={texts.isWriting} />
        {found.message !== undefined && (
          <PreviewPane preview={editor.preview} />
        )}
      </div>
    </SettingsSection>
  );
}

interface Card {
  /** Undefined for the shared card, which no message is. */
  message: MailMessageOut | undefined;
  keys: readonly MailTextKeyOut[];
  security: boolean;
  /** The message the preview writes, or null where there is none to write. */
  previewed: string | null;
}

function cardOf(listing: MailTextsOut, card: string): Card {
  const message = listing.messages.find((entry) => entry.name === card);
  if (message === undefined) {
    return {
      message,
      keys: listing.shared,
      security: false,
      previewed: null,
    };
  }
  return {
    message,
    keys: message.keys,
    security: message.security,
    previewed: card,
  };
}

type CardEditor = ReturnType<typeof useCardEditor>;

/** The admin's edits on one card, its preview, and the writes it asks for. */
function useCardEditor(
  texts: UseMailTextsResult,
  locale: Locale,
  card: string,
  found: Card,
  title: string,
) {
  const { t } = useTranslation();
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const changed = changedEdits(found.keys, locale, edits);
  const preview = useMailPreview(locale, found.previewed, changed);
  const outcome = useWriteOutcome();
  const forget = (key: string) =>
    setEdits(({ [key]: _dropped, ...rest }) => rest);
  const stored = () => {
    setEdits({});
    setSaved(true);
  };

  return {
    edits,
    saved,
    changed,
    preview,
    outcome,
    valueOf: (entry: MailTextKeyOut) =>
      edits[entry.key] ?? savedText(entry, locale),
    refusalOn: (key: string) => preview.refusals[key] ?? outcome.refusals[key],
    edit: (key: string, value: string) => {
      setSaved(false);
      outcome.forget(key);
      setEdits((before) => ({ ...before, [key]: value }));
    },
    save: () => texts.save(locale, card, changed, outcome.asked(stored)),
    keepMine: (key: string, text: string) =>
      texts.save(locale, card, { [key]: text }, outcome.asked()),
    resetCard: () => {
      if (!window.confirm(t("mailTexts.resetConfirm", { message: title }))) {
        return;
      }
      texts.reset(
        locale,
        card,
        null,
        outcome.asked(() => setEdits({})),
      );
    },
    resetKey: (key: string) => {
      const field = keyLabel(t, key);
      const question = t("mailTexts.resetKeyConfirm", {
        field,
        message: title,
      });
      if (!window.confirm(question)) return;
      texts.reset(
        locale,
        card,
        key,
        outcome.asked(() => forget(key)),
      );
    },
  };
}

interface SharedNoteProps {
  message: MailMessageOut | undefined;
  onOpenShared: () => void;
}

/** What a card says of the shared words: what they are, or that it reads them. */
function SharedNote({ message, onOpenShared }: SharedNoteProps) {
  const { t } = useTranslation();

  if (message === undefined) {
    return <p className="text-sm">{t("mailTexts.sharedHint")}</p>;
  }
  if (message.shared.length === 0) return null;
  return (
    <p className="text-sm">
      {t("mailTexts.readsShared")}{" "}
      <Button variant="ghost" size="sm" onClick={onOpenShared}>
        {t("mailTexts.openShared")}
      </Button>
    </p>
  );
}

interface CardActionsProps {
  editor: CardEditor;
  isWriting: boolean;
}

/** The last write's failure, the card's save and reset, and the saved line. */
function CardActions({ editor, isWriting }: CardActionsProps) {
  const { t } = useTranslation();
  const dirty = Object.keys(editor.changed).length > 0;

  return (
    <>
      {editor.outcome.error != null && (
        <ErrorState
          error={editor.outcome.error}
          fallback={t("common.somethingWentWrong")}
        />
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={!dirty || isWriting} onClick={editor.save}>
          {t("mailTexts.save")}
        </Button>
        <Button
          variant="secondary"
          disabled={isWriting}
          onClick={editor.resetCard}
        >
          {t("mailTexts.resetMessage")}
        </Button>
      </div>
      {editor.saved && (
        <p role="status" className="text-sm text-green-800 dark:text-green-400">
          {t("settings.saved")}
        </p>
      )}
    </>
  );
}

type Refusals = Readonly<Record<string, string>>;

interface WriteOutcome {
  /** Each key this editor's last write was refused on, until it is edited. */
  refusals: Refusals;
  /** The last write's failure for another reason than a refused text. */
  error: unknown;
  /** The callbacks of a write starting now, which clear the last one's. */
  asked: (onDone?: () => void) => WriteCallbacks;
  /** The admin edited `key`: its refusal no longer says anything of it. */
  forget: (key: string) => void;
}

// A write's refusal belongs to the editor that asked, so it never reaches
// another card or language, and to the text it judged, so editing that text
// takes it off. Kept at page level, an English save's refusal would show on
// the German field of the same key, and stay after the text was fixed.
function useWriteOutcome(): WriteOutcome {
  const [refusals, setRefusals] = useState<Refusals>({});
  const [error, setError] = useState<unknown>(null);

  return {
    refusals,
    error,
    asked: (onDone) => {
      setRefusals({});
      setError(null);
      return {
        onDone,
        onError: (failure) => {
          const refused = refusalsOf(failure);
          setRefusals(refused);
          setError(Object.keys(refused).length > 0 ? null : failure);
        },
      };
    },
    forget: (key) => setRefusals(({ [key]: _judged, ...rest }) => rest),
  };
}

interface KeyEditorProps {
  entry: MailTextKeyOut;
  locale: Locale;
  value: string;
  /** The admin has typed here since the last save. */
  edited: boolean;
  refusal: string | undefined;
  security: boolean;
  disabled: boolean;
  onChange: (value: string) => void;
  onKeepMine: (text: string) => void;
  onReset: () => void;
}

/** One key: its notices, its field, and its own reset. */
function KeyEditor({
  entry,
  locale,
  value,
  edited,
  refusal,
  security,
  disabled,
  onChange,
  onKeepMine,
  onReset,
}: KeyEditorProps) {
  const { t } = useTranslation();
  const { text, override, notInUse, shown } = keyStateOf(
    entry,
    locale,
    refusal,
    edited,
  );

  return (
    <div className="space-y-2 border-t border-paper-200 pt-3 dark:border-paper-700">
      {notInUse && (
        <p role="note" className="text-sm text-amber-800 dark:text-amber-300">
          {t("mailTexts.notInUseNotice")}
        </p>
      )}
      <ChangedWarning
        text={text}
        override={override}
        notInUse={notInUse}
        disabled={disabled}
        onKeepMine={onKeepMine}
        onUseNew={onReset}
      />
      <TextField
        entry={entry}
        value={value}
        shipped={text?.shipped ?? ""}
        onChange={onChange}
        refusal={shown}
        security={security}
        disabled={disabled}
      />
      {override !== null && (
        <KeyFooter
          writer={text?.updated_by}
          disabled={disabled}
          onReset={onReset}
        />
      )}
    </div>
  );
}

interface KeyState {
  text: MailTextOut | undefined;
  /** The library's own text, or null where it saved none. */
  override: string | null;
  /** A saved text today's rule refuses, so the shipped one goes out. */
  notInUse: boolean;
  /** The refusal drawn on the field. */
  shown: string | undefined;
}

function keyStateOf(
  entry: MailTextKeyOut,
  locale: Locale,
  refusal: string | undefined,
  edited: boolean,
): KeyState {
  const text = entry.texts[locale];
  const override = text?.override ?? null;
  const notInUse = override !== null && text?.in_use === false;
  // A text the release refuses is drawn with its refusal until it is edited.
  const shown = refusal ?? releaseRefusal(text, notInUse && !edited);
  return { text, override, notInUse, shown };
}

function releaseRefusal(
  text: MailTextOut | undefined,
  drawn: boolean,
): string | undefined {
  return drawn ? (text?.refusal ?? undefined) : undefined;
}

interface ChangedWarningProps {
  text: MailTextOut | undefined;
  override: string | null;
  notInUse: boolean;
  disabled: boolean;
  onKeepMine: (text: string) => void;
  onUseNew: () => void;
}

/** The changed notice, where the shipped text moved under a text in use. */
function ChangedWarning({
  text,
  override,
  notInUse,
  disabled,
  onKeepMine,
  onUseNew,
}: ChangedWarningProps) {
  if (override === null || notInUse || text?.changed !== true) return null;
  return (
    <ChangedNotice
      then={text.shipped_then ?? ""}
      now={text.shipped}
      disabled={disabled}
      onKeepMine={() => onKeepMine(override)}
      onUseNew={onUseNew}
    />
  );
}

interface KeyFooterProps {
  /** Who saved the library's text, where the server knows. */
  writer: string | null | undefined;
  disabled: boolean;
  onReset: () => void;
}

/** Under a saved text: who wrote it, and the key's own reset. */
function KeyFooter({ writer, disabled, onReset }: KeyFooterProps) {
  const { t } = useTranslation();

  return (
    <div className="flex flex-wrap items-center gap-2">
      {writer && (
        <span className={CAPTION}>
          {t("mailTexts.writtenBy", { name: writer })}
        </span>
      )}
      <Button variant="ghost" size="sm" disabled={disabled} onClick={onReset}>
        {t("mailTexts.resetKey")}
      </Button>
    </div>
  );
}

interface ChangedNoticeProps {
  then: string;
  now: string;
  disabled: boolean;
  onKeepMine: () => void;
  onUseNew: () => void;
}

/** The shipped sentence moved under the library's own: both, and the two ways on. */
function ChangedNotice({
  then,
  now,
  disabled,
  onKeepMine,
  onUseNew,
}: ChangedNoticeProps) {
  const { t } = useTranslation();

  return (
    <div role="note" className="space-y-2 text-sm">
      <p className="text-amber-800 dark:text-amber-300">
        {t("mailTexts.changedNotice")}
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <p className={CAPTION}>{t("mailTexts.shippedThen")}</p>
          <p className="whitespace-pre-wrap font-mono text-xs">{then}</p>
        </div>
        <div>
          <p className={CAPTION}>{t("mailTexts.shippedNow")}</p>
          <p className="whitespace-pre-wrap font-mono text-xs">{now}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={disabled} onClick={onKeepMine}>
          {t("mailTexts.keepMine")}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={disabled}
          onClick={onUseNew}
        >
          {t("mailTexts.useNew")}
        </Button>
      </div>
    </div>
  );
}
