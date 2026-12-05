import type {
  AddedCatalogueOut,
  Transport,
} from "../../../../../api/generated/model";
import { Button } from "../../../../../components";
import { useTranslation } from "../../../../../i18n";
import { numericDate } from "../../../../../lib/date";
import ToggleField from "../../../components/ToggleField";

/**
 * Each protocol by its own name, which no language translates. A typed row is
 * never `bespoke`; the type holds it because the column's enum does.
 */
const PROTOCOL: Record<Transport, string> = {
  sru: "SRU",
  z3950: "Z39.50",
  bespoke: "HTTP",
};

interface AddedCatalogueRowProps {
  catalogue: AddedCatalogueOut;
  isWorking: boolean;
  onSwitch: (key: string, enabled: boolean) => void;
  onRemove: (key: string) => void;
}

/**
 * One typed catalogue: its switch, where it is, and a way to remove it.
 *
 * **Switching one on can be refused**, since the server reruns every address
 * check then; the switch is drawn from the row, so a refusal leaves it off.
 * Removing asks first: there is no undo, only the change history.
 */
export default function AddedCatalogueRow({
  catalogue,
  isWorking,
  onSwitch,
  onRemove,
}: AddedCatalogueRowProps) {
  const { t, locale } = useTranslation();
  const name = catalogue.label;
  const confirmRemove = () => {
    if (window.confirm(t("catalogues.added.removeConfirm", { name }))) {
      onRemove(catalogue.key);
    }
  };

  return (
    <li className="flex items-start gap-3 border-t border-paper-200 pt-3 first:border-0 first:pt-0 dark:border-paper-800">
      <div className="min-w-0 flex-1">
        <ToggleField
          label={name}
          hint={t("catalogues.added.summary", {
            protocol: PROTOCOL[catalogue.transport],
            address: catalogue.base_url,
            date: numericDate(catalogue.added_at, locale),
          })}
          checked={catalogue.enabled}
          disabled={isWorking}
          onChange={(checked) => onSwitch(catalogue.key, checked)}
        />
      </div>
      <Button
        size="sm"
        variant="danger"
        disabled={isWorking}
        aria-label={t("catalogues.added.removeLabel", { name })}
        onClick={confirmRemove}
      >
        {t("catalogues.added.remove")}
      </Button>
    </li>
  );
}
