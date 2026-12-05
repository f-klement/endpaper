import { useId, useState, type FormEvent } from "react";

import type {
  AccessibilityStatement,
  Conformance,
  LegalPages,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { LEGAL_KINDS, type LegalKind } from "../../../../lib/legalText";
import { LEGAL_TITLE, SettingsSection } from "../../../components";
import type { UseLegalPagesResult } from "../hooks";

/** The schema's ceilings in the backend's schemas/library.py. Courtesies, not checks. */
const TEXT_MAX = 50_000;
const LINK_MAX = 2_000;
const ADDRESS_MAX = 500;

const INPUT =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

const CONFORMANCE: { value: Conformance | ""; label: MessageKey }[] = [
  { value: "", label: "legalPages.conformanceUnset" },
  { value: "full", label: "legalPages.conformanceFull" },
  { value: "partial", label: "legalPages.conformancePartial" },
  { value: "none", label: "legalPages.conformanceNone" },
];

interface LegalPagesSectionProps {
  /** Loaded: the section is drawn only once the pages have arrived. */
  pages: LegalPages;
  setup: UseLegalPagesResult;
}

/**
 * The library's postal address and its imprint, privacy notice and
 * accessibility statement (ticket 872, owner Q232): each page a text, a link
 * to where the library already publishes it, or both, and the statement's
 * conformance status. **Edited as a draft and saved whole**, because the
 * server replaces them at once; the server checks every link.
 */
export default function LegalPagesSection({
  pages,
  setup,
}: LegalPagesSectionProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<LegalPages>(pages);
  const addressId = useId();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setup.save(draft);
  };

  return (
    <SettingsSection title={t("legalPages.title")} icon="library">
      <form className="space-y-4" onSubmit={submit}>
        <p className={CAPTION}>{t("legalPages.explain")}</p>
        {setup.error != null && (
          <ErrorState
            error={setup.refused ? t("legalPages.refused") : setup.error}
          />
        )}
        <div className="space-y-1">
          <label htmlFor={addressId} className="block text-sm">
            {t("legalPages.address")}
          </label>
          <textarea
            id={addressId}
            className={INPUT}
            rows={4}
            maxLength={ADDRESS_MAX}
            value={draft.address ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, address: event.target.value })
            }
          />
          <p className={CAPTION}>{t("legalPages.addressHint")}</p>
        </div>
        {LEGAL_KINDS.map((kind) => (
          <PageFields
            key={kind}
            kind={kind}
            page={draft[kind] ?? {}}
            onChange={(page) => setDraft({ ...draft, [kind]: page })}
          />
        ))}
        <Button type="submit" disabled={setup.isSaving}>
          {t("legalPages.save")}
        </Button>
      </form>
    </SettingsSection>
  );
}

/** One page's text and link, and for the statement its conformance status. */
function PageFields({
  kind,
  page,
  onChange,
}: {
  kind: LegalKind;
  page: AccessibilityStatement;
  onChange: (page: AccessibilityStatement) => void;
}) {
  const { t } = useTranslation();
  const textId = useId();
  const linkId = useId();
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">{t(LEGAL_TITLE[kind])}</legend>
      {kind === "accessibility" && (
        <ConformanceField
          value={page.conformance ?? null}
          onChange={(conformance) => onChange({ ...page, conformance })}
        />
      )}
      <label htmlFor={textId} className="block text-sm">
        {t("legalPages.text")}
      </label>
      <textarea
        id={textId}
        className={`${INPUT} font-mono`}
        rows={6}
        maxLength={TEXT_MAX}
        value={page.text ?? ""}
        onChange={(event) => onChange({ ...page, text: event.target.value })}
      />
      <p className={CAPTION}>{t("legalPages.textHint")}</p>
      <label htmlFor={linkId} className="block text-sm">
        {t("legalPages.link")}
      </label>
      <input
        id={linkId}
        type="url"
        inputMode="url"
        className={INPUT}
        maxLength={LINK_MAX}
        value={page.link ?? ""}
        onChange={(event) => onChange({ ...page, link: event.target.value })}
      />
      <p className={CAPTION}>{t("legalPages.linkHint")}</p>
    </fieldset>
  );
}

function ConformanceField({
  value,
  onChange,
}: {
  value: Conformance | null;
  onChange: (value: Conformance | null) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm">
        {t("legalPages.conformance")}
      </label>
      <select
        id={id}
        className={INPUT}
        value={value ?? ""}
        onChange={(event) => onChange(conformanceOf(event.target.value))}
      >
        {CONFORMANCE.map(({ value: option, label }) => (
          <option key={option} value={option}>
            {t(label)}
          </option>
        ))}
      </select>
      {value === null && (
        <p className={CAPTION}>{t("legalPages.conformanceMissing")}</p>
      )}
    </div>
  );
}

function conformanceOf(value: string): Conformance | null {
  return CONFORMANCE.find((each) => each.value === value)?.value || null;
}
