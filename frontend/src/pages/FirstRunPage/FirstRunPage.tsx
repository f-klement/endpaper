import { useState } from "react";
import { useNavigate } from "react-router-dom";

import type { SettingsOut, SettingsUpdate } from "../../api/generated/model";
import { ErrorState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import {
  householdUpdate,
  type LibraryOptions,
  libraryUpdate,
  publishes,
  storedOptions,
} from "../../lib/libraryKinds";
import { Page, PageHeader } from "../components";
import ChoiceCard from "./components/ChoiceCard";
import Confirmation from "./components/Confirmation";
import LibraryForm from "./components/LibraryForm";
import { useFirstRun } from "./hooks";
import type { FirstRunChoice, FirstRunConfirming } from "./types";

/**
 * Household or library, chosen once for the whole installation (ticket 828,
 * Q30), and for a library its kind and the switches the kind presets.
 *
 * Drawn two ways: by the shell in place of the app while an admin is signed in
 * and `setup_pending` is true, and at `/setup` from Settings, "Run the setup
 * again", filled with the switches as stored. **It writes nothing until
 * Done**, and then one `PUT /api/settings` carrying `library_mode` either way,
 * which is what clears `setup_pending`.
 */
export default function FirstRunPage() {
  const { t } = useTranslation();
  const state = useFirstRun();

  return (
    <Page width="narrow">
      <PageHeader icon="settings" title={t("firstRun.title")} />
      {state.isLoading ? (
        <Spinner label={t("common.loading")} />
      ) : state.settings === undefined ? (
        <ErrorState error={state.error} />
      ) : (
        <FirstRunForm settings={state.settings} state={state} />
      )}
    </Page>
  );
}

interface FirstRunFormProps {
  settings: SettingsOut;
  state: ReturnType<typeof useFirstRun>;
}

/** The library step with nothing picked, over the options as stored. */
function initialLibrary(settings: SettingsOut): FirstRunChoice {
  return { step: "library", kind: null, options: storedOptions(settings) };
}

/** The first choice while nothing is stored; the current one on a run again. */
function initialChoice(settings: SettingsOut): FirstRunChoice {
  if (settings.setup_pending || !settings.library_mode) {
    return { step: "unchosen" };
  }
  return initialLibrary(settings);
}

/** Publishing takes a second deliberate act, as on Settings, Public catalogue;
 * a catalogue already online is not published again. */
function needsPublishConfirm(
  settings: SettingsOut,
  options: LibraryOptions,
): boolean {
  return (
    publishes(libraryUpdate(options)) && !settings.public_catalogue_published
  );
}

interface ChoiceCardsProps {
  settings: SettingsOut;
  choice: FirstRunChoice;
  disabled: boolean;
  onHousehold: () => void;
  onLibrary: () => void;
}

function ChoiceCards({
  settings,
  choice,
  disabled,
  onHousehold,
  onLibrary,
}: ChoiceCardsProps) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <ChoiceCard
        title={t("firstRun.household")}
        hint={t("firstRun.householdHint")}
        pressed={!settings.setup_pending && !settings.library_mode}
        disabled={disabled}
        onChoose={onHousehold}
      />
      <ChoiceCard
        title={t("firstRun.library")}
        hint={t("firstRun.libraryHint")}
        pressed={choice.step === "library"}
        disabled={disabled}
        onChoose={onLibrary}
      />
    </div>
  );
}

function SaveFailure({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (error == null) return null;
  return (
    <p role="alert" className="text-sm text-danger-600 dark:text-danger-300">
      {t("firstRun.failed")}
    </p>
  );
}

function FirstRunForm({ settings, state }: FirstRunFormProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [choice, setChoice] = useState<FirstRunChoice>(() =>
    initialChoice(settings),
  );
  const [confirming, setConfirming] = useState<FirstRunConfirming>(null);

  const write = (update: SettingsUpdate) => {
    setConfirming(null);
    state.save(update, () => navigate("/"));
  };

  // A library becoming a household stops what it served, so it is said first.
  // A first run has nothing to stop.
  const chooseHousehold = () =>
    settings.library_mode
      ? setConfirming("household")
      : write(householdUpdate());

  const writeLibrary = () => {
    if (choice.step === "library") write(libraryUpdate(choice.options));
  };

  const finishLibrary = () => {
    if (choice.step !== "library") return;
    if (needsPublishConfirm(settings, choice.options)) {
      setConfirming("publish");
      return;
    }
    write(libraryUpdate(choice.options));
  };

  const chooseLibrary = () => {
    if (choice.step === "library") return;
    setChoice(initialLibrary(settings));
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {t("firstRun.intro")}
      </p>
      <ChoiceCards
        settings={settings}
        choice={choice}
        disabled={state.isSaving}
        onHousehold={chooseHousehold}
        onLibrary={chooseLibrary}
      />

      {choice.step === "library" && (
        <LibraryForm
          kind={choice.kind}
          options={choice.options}
          disabled={state.isSaving}
          onChange={(kind, options) =>
            setChoice({ step: "library", kind, options })
          }
          onDone={finishLibrary}
        />
      )}

      <SaveFailure error={state.saveError} />

      {confirming !== null && (
        <Confirmation
          confirming={confirming}
          onConfirm={() =>
            confirming === "household"
              ? write(householdUpdate())
              : writeLibrary()
          }
          onClose={() => setConfirming(null)}
        />
      )}
    </div>
  );
}
