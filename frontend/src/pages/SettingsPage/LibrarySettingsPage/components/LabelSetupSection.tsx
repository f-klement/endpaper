import { useState, type FormEvent } from "react";

import type {
  LabelStockIn,
  LabelStockOut,
  PrinterProfileOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import type { UseLabelSetupResult } from "../hooks";

/** `STOCK_NAME_MAX` in the backend's schemas/labels.py. A courtesy, not a check. */
const NAME_MAX = 80;

/**
 * The schema's ceilings, so the browser refuses a value before the server's
 * 422 does. Courtesies, not checks: `MAX_PAGE_MM` on every length,
 * `MAX_PER_SHEET` on a count and `MAX_OFFSET_MM` either way on an offset, all
 * in the backend's labels.py.
 */
const LENGTH_MAX = 5080;
const COUNT_MAX = 1000;
const OFFSET_MAX = 5;

/** A stock's numeric fields, in the order a manufacturer's template sheet gives them, each with its ceiling. */
const STOCK_FIELDS = [
  ["page_width_mm", "labelSetup.pageWidth", LENGTH_MAX],
  ["page_height_mm", "labelSetup.pageHeight", LENGTH_MAX],
  ["columns", "labelSetup.columns", COUNT_MAX],
  ["rows", "labelSetup.rows", COUNT_MAX],
  ["label_width_mm", "labelSetup.labelWidth", LENGTH_MAX],
  ["label_height_mm", "labelSetup.labelHeight", LENGTH_MAX],
  ["left_mm", "labelSetup.left", LENGTH_MAX],
  ["top_mm", "labelSetup.top", LENGTH_MAX],
  ["pitch_across_mm", "labelSetup.pitchAcross", LENGTH_MAX],
  ["pitch_down_mm", "labelSetup.pitchDown", LENGTH_MAX],
  ["corner_radius_mm", "labelSetup.cornerRadius", LENGTH_MAX],
] as const satisfies readonly (readonly [
  keyof LabelStockIn,
  MessageKey,
  number,
])[];

type StockField = (typeof STOCK_FIELDS)[number][0];

const INPUT =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

interface LabelSetupSectionProps {
  setup: UseLabelSetupResult;
}

/**
 * The library's own label sheets, its printer profiles, and the calibration
 * page that measures a profile.
 *
 * **A built in sheet is listed but offers no control**: code holds it. Each
 * save sends the whole list, which is what the server replaces, and the
 * server judges a sheet by the check every built in one passes, so its 400
 * says what was wrong.
 */
export default function LabelSetupSection({ setup }: LabelSetupSectionProps) {
  const { t } = useTranslation();
  const own = setup.stocks.filter((stock) => !stock.built_in);
  return (
    <SettingsSection title={t("labelSetup.title")} icon="book">
      <p className={CAPTION}>{t("labelSetup.explain")}</p>
      {setup.error != null && <ErrorState error={setup.error} />}
      <h3 className="text-sm font-medium">{t("labelSetup.stocksTitle")}</h3>
      <ul className="space-y-1.5">
        {setup.stocks.map((stock) => (
          <StockRow
            key={stock.name}
            stock={stock}
            isBusy={setup.isSaving}
            onRemove={() =>
              setup.saveStocks(
                own.filter((one) => one.name !== stock.name).map(stockIn),
              )
            }
          />
        ))}
      </ul>
      <StockForm
        symbologies={[...new Set(setup.stocks.map((one) => one.symbology))]}
        isBusy={setup.isSaving}
        onAdd={(stock, onDone) =>
          setup.saveStocks([...own.map(stockIn), stock], onDone)
        }
      />
      <h3 className="text-sm font-medium">{t("labelSetup.profilesTitle")}</h3>
      <p className={CAPTION}>{t("labelSetup.profilesExplain")}</p>
      <ProfileList setup={setup} />
      <ProfileForm setup={setup} />
      <CalibrationForm setup={setup} />
    </SettingsSection>
  );
}

/** What the server takes back for a sheet it answered. */
function stockIn(stock: LabelStockOut): LabelStockIn {
  const { per_sheet: _perSheet, built_in: _builtIn, ...geometry } = stock;
  return geometry;
}

/** `code128` as a reader writes it: Code 128. */
function symbologyName(symbology: string): string {
  return symbology.replace(/^code(\d+)$/, "Code $1");
}

function StockRow({
  stock,
  isBusy,
  onRemove,
}: {
  stock: LabelStockOut;
  isBusy: boolean;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex items-center gap-2 text-sm">
      <span className="flex-1 text-paper-700 dark:text-paper-200">
        {stock.name}{" "}
        <span className={CAPTION}>
          {t("labelSetup.stockSummary", {
            count: stock.per_sheet,
            width: stock.label_width_mm,
            height: stock.label_height_mm,
            symbology: symbologyName(stock.symbology),
          })}
        </span>
      </span>
      {stock.built_in ? (
        <span className={CAPTION}>{t("labelSetup.builtIn")}</span>
      ) : (
        <Button size="sm" variant="danger" disabled={isBusy} onClick={onRemove}>
          {t("common.delete")}
        </Button>
      )}
    </li>
  );
}

const NO_FIELDS = Object.fromEntries(
  STOCK_FIELDS.map(([field]) => [field, ""]),
) as Record<StockField, string>;

/** A new sheet's fields, cleared only once the server took it. */
function StockForm({
  symbologies,
  isBusy,
  onAdd,
}: {
  symbologies: string[];
  isBusy: boolean;
  onAdd: (stock: LabelStockIn, onDone: () => void) => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [fields, setFields] = useState(NO_FIELDS);
  const [symbology, setSymbology] = useState("");
  const chosen = symbology || symbologies[0] || "";
  const whole =
    name.trim() !== "" &&
    chosen !== "" &&
    STOCK_FIELDS.every(([field]) => fields[field].trim() !== "");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const numbers = Object.fromEntries(
      STOCK_FIELDS.map(([field]) => [field, Number(fields[field])]),
    ) as Record<StockField, number>;
    onAdd({ ...numbers, name: name.trim(), symbology: chosen }, () => {
      setName("");
      setFields(NO_FIELDS);
    });
  };

  return (
    <form onSubmit={submit} className="grid gap-2 sm:grid-cols-3 items-end">
      <label className="sm:col-span-2">
        <span className={CAPTION}>{t("labelSetup.name")}</span>
        <input
          type="text"
          value={name}
          maxLength={NAME_MAX}
          onChange={(event) => setName(event.target.value)}
          className={INPUT}
        />
      </label>
      <label>
        <span className={CAPTION}>{t("labelSetup.symbology")}</span>
        <select
          value={chosen}
          onChange={(event) => setSymbology(event.target.value)}
          className={INPUT}
        >
          {symbologies.map((one) => (
            <option key={one} value={one}>
              {symbologyName(one)}
            </option>
          ))}
        </select>
      </label>
      {STOCK_FIELDS.map(([field, label, max]) => (
        <label key={field}>
          <span className={CAPTION}>{t(label)}</span>
          <input
            type="number"
            step="any"
            max={max}
            value={fields[field]}
            onChange={(event) =>
              setFields((now) => ({ ...now, [field]: event.target.value }))
            }
            className={INPUT}
          />
        </label>
      ))}
      <Button type="submit" size="sm" disabled={isBusy || !whole}>
        {t("labelSetup.addStock")}
      </Button>
    </form>
  );
}

function ProfileList({ setup }: LabelSetupSectionProps) {
  const { t } = useTranslation();
  if (setup.profiles.length === 0)
    return <p className={CAPTION}>{t("labelSetup.noProfiles")}</p>;
  return (
    <ul className="space-y-1.5">
      {setup.profiles.map((profile) => (
        <li key={profile.name} className="flex items-center gap-2 text-sm">
          <span className="flex-1 text-paper-700 dark:text-paper-200">
            {profile.name}{" "}
            <span className={CAPTION}>
              {t("labelSetup.profileSummary", {
                right: profile.right_mm ?? 0,
                down: profile.down_mm ?? 0,
              })}
            </span>
          </span>
          <Button
            size="sm"
            variant="danger"
            disabled={setup.isSaving}
            onClick={() => setup.saveProfiles(without(setup.profiles, profile))}
          >
            {t("common.delete")}
          </Button>
        </li>
      ))}
    </ul>
  );
}

function without(
  profiles: PrinterProfileOut[],
  gone: PrinterProfileOut,
): PrinterProfileOut[] {
  return profiles.filter((one) => one.name !== gone.name);
}

/** A new profile: a name and the two offsets measured on a calibration page. */
function ProfileForm({ setup }: LabelSetupSectionProps) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [right, setRight] = useState("0");
  const [down, setDown] = useState("0");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const added = {
      name: name.trim(),
      right_mm: Number(right),
      down_mm: Number(down),
    };
    setup.saveProfiles([...setup.profiles, added], () => setName(""));
  };

  return (
    <form onSubmit={submit} className="grid gap-2 sm:grid-cols-4 items-end">
      <label className="sm:col-span-2">
        <span className={CAPTION}>{t("labelSetup.name")}</span>
        <input
          type="text"
          value={name}
          maxLength={NAME_MAX}
          onChange={(event) => setName(event.target.value)}
          className={INPUT}
        />
      </label>
      <label>
        <span className={CAPTION}>{t("labelSetup.right")}</span>
        <input
          type="number"
          step="0.1"
          min={-OFFSET_MAX}
          max={OFFSET_MAX}
          value={right}
          onChange={(event) => setRight(event.target.value)}
          className={INPUT}
        />
      </label>
      <label>
        <span className={CAPTION}>{t("labelSetup.down")}</span>
        <input
          type="number"
          step="0.1"
          min={-OFFSET_MAX}
          max={OFFSET_MAX}
          value={down}
          onChange={(event) => setDown(event.target.value)}
          className={INPUT}
        />
      </label>
      <Button
        type="submit"
        size="sm"
        disabled={setup.isSaving || name.trim() === ""}
      >
        {t("labelSetup.addProfile")}
      </Button>
    </form>
  );
}

/** One sheet of outlines on a chosen stock, as a chosen printer prints it. */
function CalibrationForm({ setup }: LabelSetupSectionProps) {
  const { t } = useTranslation();
  const [stock, setStock] = useState("");
  const [profile, setProfile] = useState("");
  const chosen = stock || setup.stocks[0]?.name || "";

  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">
        {t("labelSetup.calibrationTitle")}
      </h3>
      <p className={CAPTION}>{t("labelSetup.calibrationExplain")}</p>
      <div className="grid gap-2 sm:grid-cols-3 items-end">
        <label>
          <span className={CAPTION}>{t("labels.stock")}</span>
          <select
            value={chosen}
            onChange={(event) => setStock(event.target.value)}
            className={INPUT}
          >
            {setup.stocks.map((one) => (
              <option key={one.name} value={one.name}>
                {one.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className={CAPTION}>{t("labels.profile")}</span>
          <select
            value={profile}
            onChange={(event) => setProfile(event.target.value)}
            className={INPUT}
          >
            <option value="">{t("labels.noProfile")}</option>
            {setup.profiles.map((one) => (
              <option key={one.name} value={one.name}>
                {one.name}
              </option>
            ))}
          </select>
        </label>
        <Button
          size="sm"
          variant="secondary"
          disabled={chosen === ""}
          isLoading={setup.isCalibrating}
          onClick={() => setup.calibrate(chosen, profile || null)}
        >
          {t("labelSetup.calibrate")}
        </Button>
      </div>
      {setup.calibrationError != null && (
        <ErrorState error={setup.calibrationError} />
      )}
    </div>
  );
}
