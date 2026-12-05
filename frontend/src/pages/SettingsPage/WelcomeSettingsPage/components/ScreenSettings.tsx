import { useState } from "react";

import type { WelcomeSettings } from "../../../../api/generated/model";
import { useTranslation } from "../../../../i18n";
import { PATTERNS } from "../../../../theme/patterns";
import ToggleField from "../../components/ToggleField";

const INTERVAL_MIN = 15;
const INTERVAL_MAX = 600;

const INPUT =
  "px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";

interface ScreenSettingsProps {
  settings: Required<WelcomeSettings>;
  disabled: boolean;
  onChange: (settings: Required<WelcomeSettings>) => void;
}

/**
 * The switches, the interval and the pattern. A switch or a pattern is saved
 * as it changes; the interval when the field is left, and only inside the
 * range the server takes, so a half typed number is never sent.
 */
export default function ScreenSettings({
  settings,
  disabled,
  onChange,
}: ScreenSettingsProps) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState(String(settings.interval_seconds));
  const set = (change: Partial<WelcomeSettings>) =>
    onChange({ ...settings, ...change });
  const commitInterval = () => {
    const seconds = Number(typed);
    const valid =
      Number.isInteger(seconds) &&
      seconds >= INTERVAL_MIN &&
      seconds <= INTERVAL_MAX;
    if (!valid) setTyped(String(settings.interval_seconds));
    else if (seconds !== settings.interval_seconds)
      set({ interval_seconds: seconds });
  };

  return (
    <div className="space-y-3">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("welcomeSettings.profileHint")}
      </p>
      <ToggleField
        label={t("welcomeSettings.showName")}
        checked={settings.show_name}
        disabled={disabled}
        onChange={(show_name) => set({ show_name })}
      />
      <ToggleField
        label={t("welcomeSettings.showHours")}
        checked={settings.show_hours}
        disabled={disabled}
        onChange={(show_hours) => set({ show_hours })}
      />
      <ToggleField
        label={t("welcomeSettings.showPrompt")}
        checked={settings.show_prompt}
        disabled={disabled}
        onChange={(show_prompt) => set({ show_prompt })}
      />
      <label className="block space-y-1 text-sm">
        <span>{t("welcomeSettings.interval")}</span>
        <input
          type="number"
          className={`w-28 ${INPUT}`}
          min={INTERVAL_MIN}
          max={INTERVAL_MAX}
          value={typed}
          disabled={disabled}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={commitInterval}
        />
        <span className="block text-xs text-paper-600 dark:text-paper-400">
          {t("welcomeSettings.intervalHint")}
        </span>
      </label>
      <label className="block space-y-1 text-sm">
        <span>{t("welcomeSettings.pattern")}</span>
        <select
          className={`w-full ${INPUT}`}
          value={settings.pattern}
          disabled={disabled}
          onChange={(event) => set({ pattern: event.target.value })}
        >
          {PATTERNS.map((pattern) => (
            <option key={pattern.id} value={pattern.id}>
              {pattern.name}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
