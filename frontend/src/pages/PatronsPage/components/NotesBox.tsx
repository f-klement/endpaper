import { useId, useState } from "react";

import type { PatronNoteOut } from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { usePatronNotes, type UsePatronNotesResult } from "../hooks";

/** The longest note the server keeps (`PATRON_NOTE_MAX`). */
const NOTE_MAX = 2000;

interface NotesBoxProps {
  patronId: number;
  notes: PatronNoteOut[];
  /** An admin edits and deletes; a member reads and adds. */
  isAdmin: boolean;
}

/**
 * The staff notes on a patron's record (Q133).
 *
 * **Every field that takes a note says the patron may ask to read it**, since
 * the right of access reaches a note and the admin's export carries every
 * one. The label is what stops anybody writing what they would not show, so
 * an edit carries it as the new note does.
 *
 * The server refuses a member the edit and the delete; offering neither keeps
 * the desk from a refusal it can do nothing about.
 */
export default function NotesBox({ patronId, notes, isAdmin }: NotesBoxProps) {
  const { t } = useTranslation();
  const writes = usePatronNotes(patronId);
  return (
    <section>
      <h3 className="text-xs font-medium text-paper-700 dark:text-paper-300">
        {t("patronNotes.title")}
      </h3>
      {notes.length === 0 ? (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("patronNotes.none")}
        </p>
      ) : (
        <ul className="mt-1 grid gap-2">
          {notes.map((note) => (
            <Note key={note.id} note={note} isAdmin={isAdmin} writes={writes} />
          ))}
        </ul>
      )}
      {writes.error != null && (
        <div className="mt-2">
          <ErrorState
            error={writes.error}
            fallback={t("patronNotes.couldNotSave")}
          />
        </div>
      )}
      <NoteForm
        label={t("patronNotes.add")}
        initial=""
        isBusy={writes.isBusy}
        onSave={(body, done) => writes.add(body, done)}
      />
    </section>
  );
}

/** One note: its text, who wrote it and when, and an admin's edit and delete. */
function Note({
  note,
  isAdmin,
  writes,
}: {
  note: PatronNoteOut;
  isAdmin: boolean;
  writes: UsePatronNotesResult;
}) {
  const { t, locale } = useTranslation();
  const [isEditing, setIsEditing] = useState(false);
  if (isEditing) {
    return (
      <li>
        <NoteForm
          label={t("patronNotes.edit")}
          initial={note.body}
          isBusy={writes.isBusy}
          onSave={(body, done) =>
            writes.edit(note.id, body, () => {
              done();
              setIsEditing(false);
            })
          }
          onCancel={() => setIsEditing(false)}
        />
      </li>
    );
  }
  return (
    <li className="rounded-xl border border-paper-200 px-3 py-2 dark:border-paper-700">
      <p className="whitespace-pre-wrap break-words">{note.body}</p>
      <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
        {t("patronNotes.byline", {
          writer: note.written_by,
          date: numericDate(note.written_at, locale),
        })}
        {note.edited_at != null &&
          `. ${t("patronNotes.edited", { date: numericDate(note.edited_at, locale) })}`}
      </p>
      {isAdmin && (
        <div className="flex gap-3 mt-1 text-xs">
          <button
            type="button"
            disabled={writes.isBusy}
            onClick={() => setIsEditing(true)}
            className="text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
          >
            {t("common.edit")}
          </button>
          <button
            type="button"
            disabled={writes.isBusy}
            onClick={() => {
              if (confirm(t("patronNotes.deleteConfirm"))) {
                writes.remove(note.id);
              }
            }}
            className="text-danger-600 hover:underline disabled:opacity-40 dark:text-danger-300"
          >
            {t("common.delete")}
          </button>
        </div>
      )}
    </li>
  );
}

/**
 * A note's text, labelled, with the line saying the patron may ask to read
 * it. Cleared once saved; a blank note is never sent, which the server would
 * refuse.
 */
function NoteForm({
  label,
  initial,
  isBusy,
  onSave,
  onCancel,
}: {
  label: string;
  initial: string;
  isBusy: boolean;
  onSave: (body: string, done: () => void) => void;
  onCancel?: () => void;
}) {
  const { t } = useTranslation();
  const [body, setBody] = useState(initial);
  const fieldId = useId();
  const hintId = useId();
  const text = body.trim();
  return (
    <form
      className="mt-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (text !== "") onSave(text, () => setBody(""));
      }}
    >
      <label
        htmlFor={fieldId}
        className="block text-xs font-medium text-paper-700 dark:text-paper-300"
      >
        {label}
      </label>
      <p id={hintId} className="text-xs text-paper-600 dark:text-paper-400">
        {t("patronNotes.mayAsk")}
      </p>
      <textarea
        id={fieldId}
        aria-describedby={hintId}
        value={body}
        maxLength={NOTE_MAX}
        rows={2}
        onChange={(event) => setBody(event.target.value)}
        className="mt-1 w-full rounded-lg border border-paper-300 bg-paper-0 px-2 py-1 text-sm dark:border-paper-600 dark:bg-paper-900"
      />
      <div className="flex gap-2 mt-1">
        <Button size="sm" type="submit" disabled={isBusy || text === ""}>
          {t(isBusy ? "common.saving" : "common.save")}
        </Button>
        {onCancel && (
          <Button size="sm" variant="secondary" onClick={onCancel}>
            {t("common.cancel")}
          </Button>
        )}
      </div>
    </form>
  );
}
