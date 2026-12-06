import { useId, useLayoutEffect, useRef } from "react";

import type { MailTextKeyOut } from "../../../../api/generated/model";
import { useTranslation, type Translate } from "../../../../i18n";
import { REFUSALS, ROLE_LABELS, roleOf } from "../types";

const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

/** What a key's field is called: its role, its form for a plural pair, else the key. */
export function keyLabel(t: Translate, key: string): string {
  const { role, form, month } = roleOf(key);
  if (month !== undefined) return t("mailTexts.role.month", { number: month });
  const label = ROLE_LABELS[role];
  const named = label === undefined ? key : t(label);
  if (form === undefined) return named;
  return t(form === "one" ? "mailTexts.form.one" : "mailTexts.form.other", {
    label: named,
  });
}

/** The sentence a refusal code is worded as. */
export function refusalText(t: Translate, code: string): string {
  const key = REFUSALS[code];
  return key === undefined ? t("mailTexts.refusal.other") : t(key);
}

interface TextFieldProps {
  entry: MailTextKeyOut;
  value: string;
  shipped: string;
  onChange: (value: string) => void;
  /** The code the server refused this text with, if it did. */
  refusal: string | undefined;
  /** A security message: its placeholders keep the mail usable. */
  security: boolean;
  disabled: boolean;
}

/**
 * One key's text, with its placeholders as chips that insert at the cursor
 * and the shipped text beneath. The rule the text meets is the server's: a
 * refusal arrives from the preview or the save and is drawn here.
 */
export default function TextField({
  entry,
  value,
  shipped,
  onChange,
  refusal,
  security,
  disabled,
}: TextFieldProps) {
  const { t } = useTranslation();
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  // Where the caret goes once an inserted placeholder has rendered.
  const caret = useRef<number | null>(null);

  // Runs once `value` holds the placeholder. The caret is held inside the text
  // it is placed in, which a later change may have shortened.
  useLayoutEffect(() => {
    const at = caret.current;
    if (at === null || field.current === null) return;
    caret.current = null;
    const within = Math.min(at, value.length);
    field.current.focus();
    field.current.setSelectionRange(within, within);
  }, [value]);

  const insert = (name: string) => {
    const placed = withPlaceholder(field.current, value, name);
    caret.current = placed.caret;
    onChange(placed.text);
  };

  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium">
        {keyLabel(t, entry.key)}
      </label>
      <textarea
        id={id}
        ref={field}
        value={value}
        disabled={disabled}
        rows={Math.min(8, Math.max(2, value.split("\n").length + 1))}
        aria-invalid={refusal !== undefined}
        aria-describedby={refusal === undefined ? undefined : `${id}-refusal`}
        onChange={(event) => onChange(event.target.value)}
        className="w-full px-3 py-2 rounded-lg border border-paper-200 font-mono text-sm dark:border-paper-700"
      />
      {refusal !== undefined && (
        <p
          id={`${id}-refusal`}
          className="text-sm text-red-700 dark:text-red-400"
        >
          {refusalText(t, refusal)}
        </p>
      )}
      <PlaceholderChips
        entry={entry}
        security={security}
        disabled={disabled}
        onInsert={insert}
      />
      <p className={CAPTION}>
        {t("mailTexts.shipped")}{" "}
        <span className="whitespace-pre-wrap font-mono">
          {shipped === "" ? t("mailTexts.shippedBlank") : shipped}
        </span>
      </p>
    </div>
  );
}

/** `value` with the placeholder `name` put over the field's selection. */
function withPlaceholder(
  area: HTMLTextAreaElement | null,
  value: string,
  name: string,
): { text: string; caret: number } {
  const start = area?.selectionStart ?? value.length;
  const end = area?.selectionEnd ?? start;
  const token = `{${name}}`;
  return {
    text: value.slice(0, start) + token + value.slice(end),
    caret: start + token.length,
  };
}

interface PlaceholderChipsProps {
  entry: MailTextKeyOut;
  security: boolean;
  disabled: boolean;
  onInsert: (name: string) => void;
}

/** A chip per placeholder the key takes; on a security message, which it must. */
function PlaceholderChips({
  entry,
  security,
  disabled,
  onInsert,
}: PlaceholderChipsProps) {
  const { t } = useTranslation();

  if (entry.placeholders.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1">
      {entry.placeholders.map((name) => (
        <button
          key={name}
          type="button"
          disabled={disabled}
          onClick={() => onInsert(name)}
          aria-label={t("mailTexts.insert", { name })}
          className="rounded border border-paper-300 px-1.5 py-0.5 font-mono text-xs dark:border-paper-600"
        >
          {`{${name}}`}
        </button>
      ))}
      {security && entry.required.length > 0 && (
        <span className={CAPTION}>{t("mailTexts.required")}</span>
      )}
    </div>
  );
}
