import { useState } from "react";

import type { RecordSetCreate } from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import { ImportError } from "../../LibrarySettingsPage/components/ImportChrome";
import { RECORD_SET_CAPS } from "../types";

const INPUT =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";

interface CreateRecordSetProps {
  isCreating: boolean;
  error: unknown;
  onCreate: (body: RecordSetCreate, onDone: () => void) => void;
}

/**
 * A new, empty set: its name and the vendor's. Every switch starts off, so a
 * set is private until its records are loaded and an admin publishes it.
 */
export default function CreateRecordSet({
  isCreating,
  error,
  onCreate,
}: CreateRecordSetProps) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [vendor, setVendor] = useState("");

  return (
    <SettingsSection title={t("recordSets.createTitle")} icon="library">
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          // Cleared once the set is made, so a refused name stays to be fixed.
          onCreate({ name: name.trim(), vendor: vendor.trim() || null }, () => {
            setName("");
            setVendor("");
          });
        }}
      >
        <input
          aria-label={t("recordSets.name")}
          placeholder={t("recordSets.name")}
          value={name}
          maxLength={RECORD_SET_CAPS.name}
          onChange={(event) => setName(event.target.value)}
          className={INPUT}
        />
        <input
          aria-label={t("recordSets.vendor")}
          placeholder={t("recordSets.vendor")}
          value={vendor}
          maxLength={RECORD_SET_CAPS.vendor}
          onChange={(event) => setVendor(event.target.value)}
          className={INPUT}
        />
        <Button
          type="submit"
          fullWidth
          isLoading={isCreating}
          disabled={name.trim() === ""}
        >
          {t("recordSets.create")}
        </Button>
        <ImportError error={error} />
      </form>
    </SettingsSection>
  );
}
