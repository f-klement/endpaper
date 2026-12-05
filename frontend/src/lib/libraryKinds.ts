/**
 * The kinds of library the first run offers, and what each one presets.
 *
 * **The kind is never stored.** Only the switches it fills in are, so an admin
 * who later flips one switch on its own screen leaves no stored kind saying
 * something else. A "public library" is therefore whatever
 * `public_catalogue_published` says on the server, not a row.
 *
 * Four kinds, the owner's (ticket 828, Q34). An archive is a reading room that
 * lends nothing; a private collection lends to a few trusted borrowers, which
 * is why it keeps the patron's own reminder and the archive does not.
 */

import type { SettingsOut, SettingsUpdate } from "../api/generated/model";

/** The switches a kind presets, in the order the first run draws them. */
export const LIBRARY_OPTIONS = [
  "public_catalogue_enabled",
  "public_availability_enabled",
  "public_catalogue_indexing_enabled",
  "overdue_patron_mail_enabled",
] as const satisfies readonly (keyof SettingsUpdate & keyof SettingsOut)[];

export type LibraryOption = (typeof LIBRARY_OPTIONS)[number];

/** One value for every switch a kind presets. */
export type LibraryOptions = Record<LibraryOption, boolean>;

/** In the order the first run offers them. */
export const LIBRARY_KINDS = [
  "public",
  "school",
  "archive",
  "private",
] as const;

export type LibraryKind = (typeof LIBRARY_KINDS)[number];

/**
 * Search engines stay off for every kind: inviting a crawler is asked, never
 * assumed, because it cannot be taken back once a page is indexed.
 */
const PRESETS: Record<LibraryKind, LibraryOptions> = {
  public: {
    public_catalogue_enabled: true,
    public_availability_enabled: true,
    public_catalogue_indexing_enabled: false,
    overdue_patron_mail_enabled: true,
  },
  school: {
    public_catalogue_enabled: false,
    public_availability_enabled: false,
    public_catalogue_indexing_enabled: false,
    overdue_patron_mail_enabled: true,
  },
  archive: {
    public_catalogue_enabled: false,
    public_availability_enabled: false,
    public_catalogue_indexing_enabled: false,
    overdue_patron_mail_enabled: false,
  },
  private: {
    public_catalogue_enabled: false,
    public_availability_enabled: false,
    public_catalogue_indexing_enabled: false,
    overdue_patron_mail_enabled: true,
  },
};

/** What `kind` fills in, as a copy the screen may change before Done. */
export function presetOf(kind: LibraryKind): LibraryOptions {
  return { ...PRESETS[kind] };
}

/** The switches as stored now, for running the setup again. */
export function storedOptions(settings: SettingsOut): LibraryOptions {
  return {
    public_catalogue_enabled: settings.public_catalogue_enabled ?? false,
    public_availability_enabled: settings.public_availability_enabled ?? false,
    public_catalogue_indexing_enabled:
      settings.public_catalogue_indexing_enabled ?? false,
    overdue_patron_mail_enabled: settings.overdue_patron_mail_enabled ?? false,
  };
}

/**
 * The one write a household's Done sends: library mode off and nothing else,
 * so no switch an admin set on another screen is touched.
 */
export function householdUpdate(): SettingsUpdate {
  return { library_mode: false };
}

/** The one write a library's Done sends: library mode on, and every switch. */
export function libraryUpdate(options: LibraryOptions): SettingsUpdate {
  return { library_mode: true, ...options };
}

/**
 * Whether the write puts the catalogue on the internet, which takes a
 * confirmation here as it does on Settings, Public catalogue.
 */
export function publishes(update: SettingsUpdate): boolean {
  return (
    update.library_mode === true && update.public_catalogue_enabled === true
  );
}
