import { useState } from "react";

import { WelcomeFit } from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { focusAt, type Crop } from "../../../../lib/welcomeFrame";
import { WelcomeFrame, type WelcomeOverlay } from "../../../components";

/**
 * The two shapes the preview draws: the extremes `visibleWindow` argues from.
 * The columns share a height at 256 to 81, which is 16:9 over 9:16.
 */
const WIDE = 16 / 9;
const TALL = 9 / 16;

const ZOOM_MAX = 4;
const ZOOM_STEP = 0.05;
/** How far one arrow key moves the focus, as a fraction of the image. */
const NUDGE_STEP = 0.02;

interface CropEditorProps {
  /** A `data:` URL for a picture not yet sent, or a saved picture's address. */
  src: string;
  /** Width over height, where it is known before the picture loads. */
  aspect: number | null;
  initial: Crop;
  overlay: WelcomeOverlay;
  pattern: string;
  now: Date;
  isSaving: boolean;
  onSave: (crop: Crop) => void;
  onCancel: () => void;
}

function clamp(fraction: number): number {
  return Math.min(1, Math.max(0, fraction));
}

/**
 * One picture on both shapes at once, with the overlay as a Lectern draws it.
 *
 * **Nothing is sent until Save**, and Cancel sends nothing: the bytes of a new
 * picture stay in this browser as a `data:` URL until then.
 */
export default function CropEditor({
  src,
  aspect,
  initial,
  overlay,
  pattern,
  now,
  isSaving,
  onSave,
  onCancel,
}: CropEditorProps) {
  const { t } = useTranslation();
  const [crop, setCrop] = useState(initial);
  const [imageAspect, setImageAspect] = useState(aspect);
  const fill = crop.fit === WelcomeFit.fill;

  const frame = (frameAspect: number, label: string) => (
    <figure className="min-w-0 space-y-1">
      <WelcomeFrame
        aspect={frameAspect}
        image={{ src, crop }}
        pattern={pattern}
        overlay={overlay}
        now={now}
        label={label}
        showFocus
        onImageSize={(width, height) => {
          if (height > 0) setImageAspect(width / height);
        }}
        onPoint={(x, y) => {
          if (imageAspect !== null)
            setCrop((current) =>
              focusAt(current, imageAspect, frameAspect, x, y),
            );
        }}
        onNudge={(dx, dy) =>
          setCrop((current) =>
            current.fit === WelcomeFit.fill
              ? {
                  ...current,
                  focus_x: clamp(current.focus_x + dx * NUDGE_STEP),
                  focus_y: clamp(current.focus_y + dy * NUDGE_STEP),
                }
              : current,
          )
        }
      />
      <figcaption className="text-xs text-paper-600 dark:text-paper-400">
        {label}
      </figcaption>
    </figure>
  );

  return (
    <section
      aria-label={t("welcomeSettings.editorTitle")}
      className="space-y-4 rounded-lg border border-paper-200 p-3 dark:border-paper-700"
    >
      <div className="grid grid-cols-[256fr_81fr] items-start gap-3">
        {frame(WIDE, t("welcomeSettings.wide"))}
        {frame(TALL, t("welcomeSettings.tall"))}
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">
          {t("welcomeSettings.fitLabel")}
        </legend>
        <div className="flex flex-wrap gap-4 text-sm">
          {Object.values(WelcomeFit).map((fit) => (
            <label key={fit} className="flex items-center gap-2">
              <input
                type="radio"
                name="welcome-fit"
                value={fit}
                checked={crop.fit === fit}
                onChange={() => setCrop((current) => ({ ...current, fit }))}
              />
              {t(`welcomeSettings.fit.${fit}`)}
            </label>
          ))}
        </div>
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t(`welcomeSettings.fitHint.${crop.fit}`)}
        </p>
      </fieldset>
      <label className="block space-y-1 text-sm">
        <span>{t("welcomeSettings.zoom")}</span>
        <input
          type="range"
          className="w-full"
          min={1}
          max={ZOOM_MAX}
          step={ZOOM_STEP}
          value={crop.zoom}
          disabled={!fill}
          onChange={(event) =>
            setCrop((current) => ({
              ...current,
              zoom: Number(event.target.value),
            }))
          }
        />
      </label>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={isSaving}>
          {t("common.cancel")}
        </Button>
        <Button onClick={() => onSave(crop)} isLoading={isSaving}>
          {t("common.save")}
        </Button>
      </div>
    </section>
  );
}
