import { useState } from "react";
import { Link } from "react-router-dom";

import type { SettingsOut } from "../../../api/generated/model";
import { Button, Modal } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { SettingsSection } from "../../components";
import AdminSettings from "../components/AdminSettings";
import SettingsSubPage from "../components/SettingsSubPage";
import ToggleField from "../components/ToggleField";
import { useSettings, type UseSettingsResult } from "../hooks";
import NewsSection from "./components/NewsSection";

/**
 * Library mode, and whether the catalogue is published.
 *
 * **Its own screen rather than a card on another one**, and that is the same
 * argument the two switches themselves make: publishing a catalogue is the one
 * setting in this application that makes rows readable with no session at all,
 * and a control that important does not belong in a row of toggles somebody
 * scrolls past. It has an address, an explanation, and a confirmation that
 * names what becomes public.
 *
 * **Publishing takes a confirmation by whichever route it happens.** There are
 * two: the publish switch, and library mode turned back on while the publish
 * row is still stored true. The second is publishing just as much as the first
 * and was one unconfirmed click for a round.
 *
 * **The nesting is drawn, not enforced here.** The publish switch is disabled
 * while library mode is off, which is advice to this one client; the guarantee
 * is `settings_store.public_catalogue_is_published`, which reads both rows on
 * the server. That distinction matters: a stored publish row left on while
 * library mode is off is treated as off by every route, so turning library mode
 * back off cannot leave a catalogue public. This screen therefore shows the two
 * rows **as stored** and reads `public_catalogue_published` for what is
 * actually true.
 */
export default function PublicCatalogueSettingsPage() {
  const { t } = useTranslation();
  const state = useSettings();
  // Which switch the open confirmation is for, or null for none. **A field
  // rather than a boolean**, because there are two ways to publish and they
  // write different rows: the publish switch itself, and library mode turned
  // back on while the publish row is still true. The second is the one the
  // first version missed.
  const [confirming, setConfirming] = useState<Confirming>(null);

  return (
    <SettingsSubPage icon="globe" title={t("settings.public.title")}>
      <AdminSettings state={state}>
        {(settings: SettingsOut) => (
          <>
            <LibraryModeSection
              settings={settings}
              state={state}
              onConfirm={setConfirming}
            />

            <PublishSection
              settings={settings}
              state={state}
              onConfirm={setConfirming}
            />

            <ProtocolsSection settings={settings} state={state} />

            <NewsSection settings={settings} />

            {confirming !== null && (
              <PublishConfirmation
                confirming={confirming}
                showsAvailability={
                  settings.public_availability_enabled ?? false
                }
                showsNumbers={settings.public_numbers_enabled ?? false}
                state={state}
                onClose={() => setConfirming(null)}
              />
            )}
          </>
        )}
      </AdminSettings>
    </SettingsSubPage>
  );
}

/** The row a confirmation would write, or null while none is open. */
type Confirming = "public_catalogue_enabled" | "library_mode" | null;

interface SectionProps {
  settings: SettingsOut;
  state: UseSettingsResult;
  /** Opens the confirmation for the switch that would publish. */
  onConfirm: (row: Exclude<Confirming, null>) => void;
}

/** Library mode: the switch, and the hint that tells the truth about it. */
function LibraryModeSection({ settings, state, onConfirm }: SectionProps) {
  const { t } = useTranslation();

  return (
    <SettingsSection title={t("settings.public.modeTitle")} icon="book">
      <ToggleField
        label={t("settings.public.modeLabel")}
        // **The hint is false in one state and that is the state that
        // matters.** With the publish row stored true and library mode
        // off, turning library mode on publishes the catalogue, so
        // "It publishes nothing" would be the sentence a household read
        // immediately before publishing by accident.
        hint={
          settings.public_catalogue_enabled && !settings.library_mode
            ? t("settings.public.modeRepublishes")
            : t("settings.public.modeHint")
        }
        checked={settings.library_mode ?? false}
        disabled={state.isSaving}
        onChange={(checked) => {
          // Turning library mode on while the publish row is already
          // true **is** publishing, so it takes the same confirmation.
          // Without this, publish on, mode off, mode on republished the
          // catalogue in one click and #95's "publishing takes two
          // deliberate acts" held only on the first route into it.
          if (checked && settings.public_catalogue_enabled) {
            onConfirm("library_mode");
            return;
          }
          state.save({ library_mode: checked });
        }}
      />
      {/* Said before the switch, not after: the first switch on also turns
          on the overdue mail to patrons and to the household (#24), and an
          automatic default nobody was shown is how a library ends up mailing
          people it did not mean to. */}
      {!settings.library_mode && (
        <p className="text-xs text-paper-600 mt-1.5 ml-12 dark:text-paper-400">
          {t("settings.public.modeTurnsOnNotices")}
        </p>
      )}
    </SettingsSection>
  );
}

/** The publish switch, the live notice, and the indexing switch under it. */
function PublishSection({ settings, state, onConfirm }: SectionProps) {
  const { t } = useTranslation();

  return (
    <SettingsSection title={t("settings.public.publishTitle")} icon="globe">
      <ToggleField
        label={t("settings.public.publishLabel")}
        hint={
          settings.library_mode
            ? t("settings.public.publishHint")
            : t("settings.public.publishNeedsMode")
        }
        checked={settings.public_catalogue_enabled ?? false}
        // Off is always allowed and never confirmed: making something
        // less public is not a decision anybody needs protecting from.
        disabled={state.isSaving || !settings.library_mode}
        onChange={(checked) => {
          if (checked) {
            onConfirm("public_catalogue_enabled");
            return;
          }
          state.save({ public_catalogue_enabled: false });
        }}
      />

      {settings.public_catalogue_published && (
        <p
          role="status"
          className="mt-3 text-sm text-paper-700 dark:text-paper-300"
        >
          {t("settings.public.liveNotice")}{" "}
          <Link
            to="/catalogue"
            className="text-accent-700 dark:text-accent-300"
          >
            {t("settings.public.liveLink")}
          </Link>
        </p>
      )}

      <IndexingField settings={settings} state={state} />
      <AvailabilityField settings={settings} state={state} />
      <NewArrivalsField settings={settings} state={state} />
      <NumbersField settings={settings} state={state} />
    </SettingsSection>
  );
}

/** Whether search engines may index the catalogue: disabled until it is live. */
function IndexingField({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();

  return (
    <div className="mt-4">
      <ToggleField
        label={t("settings.public.indexingLabel")}
        hint={t("settings.public.indexingHint")}
        checked={settings.public_catalogue_indexing_enabled ?? false}
        disabled={state.isSaving || !settings.public_catalogue_published}
        onChange={(checked) =>
          state.save({ public_catalogue_indexing_enabled: checked })
        }
      />
    </div>
  );
}

/**
 * Whether a published record says on the shelf or on loan: disabled until the
 * catalogue is live, like indexing, because the server answers only then
 * (`settings_store.availability_is_shown`). No confirmation: it shows a
 * stranger that a loan is open and never who has the book or when it returns.
 */
function AvailabilityField({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();

  return (
    <div className="mt-4">
      <ToggleField
        label={t("settings.availability.label")}
        hint={t("settings.availability.hint")}
        checked={settings.public_availability_enabled ?? false}
        disabled={state.isSaving || !settings.public_catalogue_published}
        onChange={(checked) =>
          state.save({ public_availability_enabled: checked })
        }
      />
    </div>
  );
}

/**
 * Whether the catalogue serves "new on the shelf" (ticket 883): its latest
 * titles, undated. On until an admin turns it off (owner, Q385). Enabled from
 * library mode on, not from publishing as the default off switches are: it is
 * the one switch stored on, so an admin must be able to turn it off before the
 * first publish serves it. The server stores the row whatever the publish
 * state and answers only once live (`settings_store.new_arrivals_are_published`).
 * No line in the publish confirmation: it lists rows the catalogue already
 * shows, in the order their published ids already give.
 */
function NewArrivalsField({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();

  return (
    <div className="mt-4">
      <ToggleField
        label={t("settings.newArrivals.label")}
        hint={t("settings.newArrivals.hint")}
        checked={settings.public_new_arrivals_enabled ?? true}
        disabled={state.isSaving || !settings.library_mode}
        onChange={(checked) =>
          state.save({ public_new_arrivals_enabled: checked })
        }
      />
    </div>
  );
}

/**
 * Whether the catalogue serves "the library in numbers" (ticket 930): each
 * ended year's totals from its yearly return. Disabled until the catalogue is
 * live, like availability, because the server answers only then
 * (`settings_store.numbers_are_published`). No confirmation: the totals carry
 * no title, patron or money, and the publish confirmation names them.
 */
function NumbersField({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();

  return (
    <div className="mt-4">
      <ToggleField
        label={t("settings.numbers.label")}
        hint={t("settings.numbers.hint")}
        checked={settings.public_numbers_enabled ?? false}
        disabled={state.isSaving || !settings.public_catalogue_published}
        onChange={(checked) => state.save({ public_numbers_enabled: checked })}
      />
      {settings.public_numbers_enabled &&
        settings.public_catalogue_published && (
          <Link
            to="/catalogue/numbers"
            className="mt-2 inline-block text-sm text-accent-700 dark:text-accent-300"
          >
            {t("settings.numbers.link")}
          </Link>
        )}
    </div>
  );
}

/**
 * The protocols this catalogue is served over to other libraries' software.
 *
 * **Under publishing, and disabled until the catalogue is live**, like the
 * indexing switch: the server serves SRU only when the catalogue is published
 * as well (`settings_store.sru_is_served`, `oai_is_served`), so the control says so rather than
 * accepting a switch that does nothing yet. Each export protocol gets a toggle
 * of its own here, and no confirmation: a protocol serves the records the
 * published catalogue already shows, which is what the publish confirmation
 * named. OAI-PMH adds the day each record changed and which have left.
 *
 * **OAI-PMH also needs a contact address**, which every harvester is shown, so
 * its switch cannot be turned on while none is stored. The server refuses that
 * write (`routers/settings._refuse_oai_without_an_address`); the hint here says
 * why before anybody tries.
 */
function ProtocolsSection({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();

  return (
    <SettingsSection title={t("settings.protocols.title")} icon="library">
      <ToggleField
        label={t("settings.protocols.sruLabel")}
        hint={
          settings.public_catalogue_published
            ? t("settings.protocols.sruHint")
            : t("settings.protocols.sruNeedsPublishing")
        }
        checked={settings.sru_server_enabled ?? false}
        disabled={state.isSaving || !settings.public_catalogue_published}
        onChange={(checked) => state.save({ sru_server_enabled: checked })}
      />
      <OaiField settings={settings} state={state} />
    </SettingsSection>
  );
}

/** Why the OAI-PMH switch cannot be turned on yet, or its plain hint. */
function oaiHint(settings: SettingsOut, hasAddress: boolean): MessageKey {
  if (!settings.public_catalogue_published) {
    return "settings.protocols.oaiNeedsPublishing";
  }
  if (!hasAddress && !settings.oai_provider_enabled) {
    return "settings.protocols.oaiNeedsAddress";
  }
  return "settings.protocols.oaiHint";
}

/** The OAI-PMH switch, and the contact address it needs before it turns on. */
function OaiField({
  settings,
  state,
}: {
  settings: SettingsOut;
  state: UseSettingsResult;
}) {
  const { t } = useTranslation();
  // A draft rather than a mirror of `settings`, like the mail fields: the
  // address is saved by its own button, not on every keystroke.
  const stored = settings.oai_admin_email ?? "";
  const [address, setAddress] = useState(stored);
  const enabled = settings.oai_provider_enabled ?? false;
  const hasAddress = stored.trim() !== "";

  return (
    <>
      <ToggleField
        label={t("settings.protocols.oaiLabel")}
        hint={t(oaiHint(settings, hasAddress))}
        checked={enabled}
        // Off is always allowed. On needs the catalogue live and an address.
        disabled={
          state.isSaving ||
          !settings.public_catalogue_published ||
          (!enabled && !hasAddress)
        }
        onChange={(checked) => state.save({ oai_provider_enabled: checked })}
      />
      <div className="mt-4 space-y-1.5">
        <label
          htmlFor="oai-admin-email"
          className="block text-xs font-medium text-paper-600 dark:text-paper-300"
        >
          {t("settings.protocols.oaiAddressLabel")}
        </label>
        <input
          id="oai-admin-email"
          type="email"
          autoComplete="off"
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        />
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("settings.protocols.oaiAddressHint")}
        </p>
        {address.trim() !== stored && (
          <Button
            size="sm"
            // Clearing the address while the switch is on is refused by
            // the server, so it is not offered here.
            disabled={state.isSaving || (enabled && address.trim() === "")}
            onClick={() => state.save({ oai_admin_email: address.trim() })}
          >
            {t("settings.protocols.oaiAddressSave")}
          </Button>
        )}
      </div>
    </>
  );
}

/** The dialog either route into publishing opens. */
function PublishConfirmation({
  confirming,
  showsAvailability,
  showsNumbers,
  state,
  onClose,
}: {
  confirming: Exclude<Confirming, null>;
  /** The availability row is stored on, so publishing shows loans at once. */
  showsAvailability: boolean;
  /** The numbers row is stored on, so publishing shows each closed year's totals at once. */
  showsNumbers: boolean;
  state: UseSettingsResult;
  onClose: () => void;
}) {
  const { t } = useTranslation();

  return (
    <Modal title={t("settings.public.confirmTitle")} onClose={onClose}>
      {/* **The confirmation names what becomes public, and what does
          not.** A dialog that only asks "are you sure" moves the
          decision without informing it, which is the failure mode
          this control exists to avoid: a household enabling a
          privacy change by misreading a label. */}
      <p className="text-sm text-paper-700 dark:text-paper-300">
        {t("settings.public.confirmBody")}
      </p>
      <ul className="mt-3 space-y-1 text-sm text-paper-700 list-disc pl-5 dark:text-paper-300">
        <li>{t("settings.public.confirmShown")}</li>
        {showsAvailability && (
          <li>{t("settings.availability.confirmShown")}</li>
        )}
        {showsNumbers && <li>{t("settings.numbers.confirmShown")}</li>}
        <li>{t("settings.public.confirmWithheld")}</li>
        <li>{t("settings.public.confirmPrivate")}</li>
        <li>{t("settings.public.confirmIndexing")}</li>
      </ul>
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button
          onClick={() => {
            // The switch the reader actually touched, so cancelling
            // leaves both rows exactly as they were and accepting
            // writes only the one that was asked for.
            state.save({ [confirming]: true });
            onClose();
          }}
        >
          {t("settings.public.confirmAction")}
        </Button>
      </div>
    </Modal>
  );
}
