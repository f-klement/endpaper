import type { MailPreviewOut } from "../../../../api/generated/model";
import { ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";

interface PreviewPaneProps {
  preview: {
    preview: MailPreviewOut | undefined;
    refusals: Readonly<Record<string, string>>;
    error: unknown;
  };
}

/**
 * The whole message as the server writes it from the drafts, with sample
 * values. Drawn as text in a `<pre>`, never as HTML: every channel sends plain
 * text, so what the admin reads is what a reader gets.
 */
export default function PreviewPane({ preview }: PreviewPaneProps) {
  const { t } = useTranslation();
  const refused = Object.keys(preview.refusals).length > 0;

  return (
    <section
      aria-label={t("mailTexts.preview")}
      className="space-y-2 rounded-lg border border-paper-200 p-3 dark:border-paper-700"
    >
      <h3 className="text-sm font-medium">{t("mailTexts.preview")}</h3>
      {refused && <p className="text-sm">{t("mailTexts.previewRefused")}</p>}
      {preview.error != null && (
        <ErrorState
          error={preview.error}
          fallback={t("mailTexts.previewFailed")}
        />
      )}
      {!refused && preview.preview !== undefined && (
        <pre className="whitespace-pre-wrap break-words font-mono text-xs">
          {`${preview.preview.subject}\n\n${preview.preview.body}`}
        </pre>
      )}
    </section>
  );
}
