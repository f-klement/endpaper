import { useState, type ChangeEvent } from "react";

import type {
  WelcomeImageOut,
  WelcomeScreen,
  WelcomeSettings,
} from "../../../api/generated/model";
import { useFeatureFlagsState, useLibraryMode } from "../../../app/hooks";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import {
  cropOf,
  DEFAULT_CROP,
  DEFAULT_PATTERN,
} from "../../../lib/welcomeFrame";
import {
  ImageTooLarge,
  shrinkImage,
  type ShrunkImage,
} from "../../../lib/welcomeImage";
import {
  SettingsSection,
  WelcomeFrame,
  type WelcomeOverlay,
} from "../../components";
import { NotFoundPage } from "../../errors";
import SettingsSubPage from "../components/SettingsSubPage";
import CropEditor from "./components/CropEditor";
import ImageList from "./components/ImageList";
import ScreenSettings from "./components/ScreenSettings";
import { useWelcome, type UseWelcomeResult } from "./hooks";

/** Pictures on the screen at once (owner, Q39); the server refuses a sixth. */
const IMAGES_MAX = 5;

const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

/** A picture in the editor: one not yet sent, or a saved one being reframed. */
type Editing =
  | { kind: "new"; image: ShrunkImage }
  | { kind: "saved"; image: WelcomeImageOut };

interface WelcomeSettingsPageProps {
  isAdmin: boolean;
}

/** The settings as the server defaults them, for fields an answer left out. */
function settingsOf(screen: WelcomeScreen): Required<WelcomeSettings> {
  return {
    show_name: screen.show_name ?? true,
    show_hours: screen.show_hours ?? true,
    show_prompt: screen.show_prompt ?? true,
    interval_seconds: screen.interval_seconds ?? 60,
    pattern: screen.pattern ?? DEFAULT_PATTERN,
  };
}

/**
 * Settings, Welcome screen: the pictures a Lectern shows while idle, how each
 * is framed, and what is laid over them.
 *
 * **Drawn only for an admin in library mode.** A member or a household meets
 * the 404 page and nothing is asked of the server: the routes behind it are
 * admin only and answer 404 outside library mode, so a page drawn there would
 * be a screen of refusals.
 */
export default function WelcomeSettingsPage({
  isAdmin,
}: WelcomeSettingsPageProps) {
  const { isResolved } = useFeatureFlagsState();
  const libraryMode = useLibraryMode();
  const shown = isAdmin && libraryMode;
  const welcome = useWelcome(shown);
  const { t } = useTranslation();

  if (isAdmin && !isResolved) return <Spinner label={t("common.loading")} />;
  if (!shown) return <NotFoundPage />;

  return (
    <SettingsSubPage icon="lamp" title={t("settings.welcome.title")}>
      {welcome.loadError != null && (
        <ErrorState
          error={welcome.loadError}
          fallback={t("settings.couldNotLoad")}
        />
      )}
      {welcome.screen === undefined ? (
        welcome.loadError == null && <Spinner label={t("common.loading")} />
      ) : (
        <WelcomeEditor screen={welcome.screen} welcome={welcome} />
      )}
    </SettingsSubPage>
  );
}

function WelcomeEditor({
  screen,
  welcome,
}: {
  screen: WelcomeScreen;
  welcome: UseWelcomeResult;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<Editing | null>(null);
  const picking = usePick((image) => setEditing({ kind: "new", image }));
  const [now] = useState(() => new Date());
  const settings = settingsOf(screen);
  const overlay = overlayOf(welcome, settings);
  const busy = welcome.isWriting || picking.reading || editing !== null;

  return (
    <>
      <p className="text-sm">{t("welcomeSettings.public")}</p>
      {welcome.writeError != null && (
        <ErrorState
          error={welcome.writeError}
          fallback={t("common.somethingWentWrong")}
        />
      )}
      <SettingsSection title={t("welcomeSettings.imagesTitle")} icon="lamp">
        <div className="space-y-3">
          <p className={CAPTION}>{t("welcomeSettings.imagesExplain")}</p>
          <ImageList
            images={screen.images}
            disabled={busy}
            onFrame={(image) => setEditing({ kind: "saved", image })}
            onRemove={welcome.remove}
            onReorder={welcome.reorder}
          />
          {editing && (
            <Framing
              editing={editing}
              overlay={overlay}
              pattern={settings.pattern}
              now={now}
              welcome={welcome}
              onClose={() => setEditing(null)}
            />
          )}
          <AddPicture
            full={screen.images.length >= IMAGES_MAX}
            disabled={busy}
            picking={picking}
          />
        </div>
      </SettingsSection>
      <SettingsSection title={t("welcomeSettings.screenTitle")} icon="settings">
        <div className="space-y-4">
          <ScreenSettings
            settings={settings}
            disabled={welcome.isWriting}
            onChange={welcome.saveSettings}
          />
          {screen.images.length === 0 && (
            <TemplatePreview
              pattern={settings.pattern}
              overlay={overlay}
              now={now}
            />
          )}
        </div>
      </SettingsSection>
    </>
  );
}

/** What the preview lays over a picture: the profile's, behind the switches. */
function overlayOf(
  welcome: UseWelcomeResult,
  settings: Required<WelcomeSettings>,
): WelcomeOverlay {
  return {
    name: welcome.profile?.name ?? "",
    hours: welcome.profile?.opening_hours ?? null,
    showName: settings.show_name,
    showHours: settings.show_hours,
    showPrompt: settings.show_prompt,
  };
}

interface Picking {
  reading: boolean;
  refusal: "unreadable" | "tooLarge" | null;
  pick: (event: ChangeEvent<HTMLInputElement>) => void;
}

/** A picked file, shrunk, then handed to `onRead`; or why it could not be. */
function usePick(onRead: (image: ShrunkImage) => void): Picking {
  const [reading, setReading] = useState(false);
  const [refusal, setRefusal] = useState<Picking["refusal"]>(null);
  const pick = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // Cleared so picking the same file again is a change.
    event.target.value = "";
    if (!file) return;
    setRefusal(null);
    setReading(true);
    shrinkImage(file)
      .then(onRead)
      .catch((error: unknown) =>
        setRefusal(error instanceof ImageTooLarge ? "tooLarge" : "unreadable"),
      )
      .finally(() => setReading(false));
  };
  return { reading, refusal, pick };
}

/** The file input, or why there is none, and what became of the last pick. */
function AddPicture({
  full,
  disabled,
  picking,
}: {
  full: boolean;
  disabled: boolean;
  picking: Picking;
}) {
  const { t } = useTranslation();
  return (
    <>
      {full ? (
        <p className={CAPTION}>{t("welcomeSettings.full")}</p>
      ) : (
        <label className="block space-y-1 text-sm">
          <span>{t("welcomeSettings.add")}</span>
          <input
            type="file"
            accept="image/*"
            disabled={disabled}
            onChange={picking.pick}
            className="block text-sm"
          />
        </label>
      )}
      {picking.reading && <Spinner label={t("welcomeSettings.reading")} />}
      {picking.refusal !== null && (
        <p
          role="alert"
          className="text-sm text-danger-600 dark:text-danger-300"
        >
          {t(`welcomeSettings.${picking.refusal}`)}
        </p>
      )}
    </>
  );
}

/**
 * The editor on the picture in hand. A new one starts from the default crop
 * and is sent with its bytes; a saved one starts from its own crop and is
 * sent as a crop alone.
 */
function Framing({
  editing,
  overlay,
  pattern,
  now,
  welcome,
  onClose,
}: {
  editing: Editing;
  overlay: WelcomeOverlay;
  pattern: string;
  now: Date;
  welcome: UseWelcomeResult;
  onClose: () => void;
}) {
  const shared = {
    overlay,
    pattern,
    now,
    isSaving: welcome.isWriting,
    onCancel: onClose,
  };
  if (editing.kind === "new") {
    const picked = editing.image;
    return (
      <CropEditor
        key="new"
        src={picked.dataUrl}
        aspect={picked.width / picked.height}
        initial={DEFAULT_CROP}
        onSave={(crop) => welcome.add(picked.jpeg, crop, onClose)}
        {...shared}
      />
    );
  }
  const saved = editing.image;
  return (
    <CropEditor
      key={saved.token}
      src={saved.url}
      aspect={null}
      initial={cropOf(saved)}
      onSave={(crop) => welcome.recrop(saved.token, crop, onClose)}
      {...shared}
    />
  );
}

/** The template on both shapes, which is what the screen shows with no picture. */
function TemplatePreview({
  pattern,
  overlay,
  now,
}: {
  pattern: string;
  overlay: WelcomeOverlay;
  now: Date;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-1">
      <p className="text-sm font-medium">{t("welcomeSettings.preview")}</p>
      <div className="grid grid-cols-[256fr_81fr] items-start gap-3">
        <WelcomeFrame
          aspect={16 / 9}
          image={null}
          pattern={pattern}
          overlay={overlay}
          now={now}
          label={t("welcomeSettings.wide")}
        />
        <WelcomeFrame
          aspect={9 / 16}
          image={null}
          pattern={pattern}
          overlay={overlay}
          now={now}
          label={t("welcomeSettings.tall")}
        />
      </div>
    </div>
  );
}
