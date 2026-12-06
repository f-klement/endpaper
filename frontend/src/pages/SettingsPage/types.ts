/**
 * The eleven settings routes, as data.
 *
 * Settings is an index, not a page: each entry is a heading, one sentence
 * saying what the route holds, and a link to it. The table is here rather than
 * inlined in the JSX so the index, the route table in `app/routes.tsx` and any
 * test that walks the tree read the same list.
 *
 * **The summaries are the whole value of the index.** A household that has to
 * open three screens to find one setting is worse off than it was under a
 * single long page, so each sentence names what is actually behind the link
 * rather than restating its title.
 *
 * **Seven routes hold nothing for a member who is not an admin**, and the index
 * says so by leaving them out rather than by advertising a screen that answers
 * "only an admin can change these". The long page this replaced refused in
 * place, once, beside the cards it was refusing; eleven links with no such mark
 * would turn one refusal into seven, each of them a tap away and each announced
 * with a sentence promising content.
 *
 * The routes stay mounted regardless, so a deep link still lands and still
 * refuses. This flag decides what is offered, never what is allowed: the
 * endpoints behind these screens are `require_admin`, and `AdminSettings` is
 * what a member actually meets.
 *
 * Your account arrived later, with `users.email` (issue #80): a member's own
 * address belongs to none of the others, since Appearance is what the app
 * looks like and Data and accounts is admin only.
 *
 * The welcome screen is also marked for library mode, which only a library
 * has: it sets up a Lectern, and its routes answer 404 in a household.
 *
 * **The four numbers above are asserted, not remembered.** Two of them were
 * stale within one evening, because two changes each added a route and each
 * corrected a different sentence. `tests/pages/SettingsPage/types.test.ts`
 * reads this comment and counts the array, so a route added without touching
 * the prose is a failing test rather than a paragraph nobody rereads.
 *
 * The grouping is the owner's, settled 2026-08-27, and two of its placements
 * came from reading the strings rather than the section names: the default
 * language is *"Default language for new visitors"*, which is the interface
 * language rather than a cataloguing decision, so it sits with Appearance; and
 * the cover store's own text names the import as the thing that creates work
 * for it, so it sits with Your library. See `docs/decisions.md`.
 */

import type { IconName } from "../../components";
import type { MessageKey } from "../../i18n";

export interface SettingsRoute {
  /** Absolute, so a link needs no joining and a test can assert it verbatim. */
  path: string;
  icon: IconName;
  title: MessageKey;
  /** One sentence: what is behind the link. */
  summary: MessageKey;
  /** Left off the index for a member. Never a permission: see above. */
  adminOnly?: true;
  /** Left off the index outside library mode. Never a permission either. */
  libraryOnly?: true;
}

export const SETTINGS_ROUTES: SettingsRoute[] = [
  {
    path: "/settings/appearance",
    icon: "theme",
    title: "settings.appearance.title",
    summary: "settings.appearance.summary",
  },
  {
    path: "/settings/account",
    icon: "user",
    title: "settings.account.title",
    summary: "settings.account.summary",
  },
  {
    path: "/settings/catalogue",
    icon: "search",
    title: "settings.catalogue.title",
    summary: "settings.catalogue.summary",
    adminOnly: true,
  },
  {
    path: "/settings/library",
    icon: "book",
    title: "settings.library.title",
    summary: "settings.library.summary",
  },
  {
    // After Your library and before Lending: it is a decision about the
    // catalogue that already exists rather than about bringing books in, and
    // it is the one route here whose subject is people outside the household.
    path: "/settings/public",
    // `globe`, and About keeps `library`. The index is scanned by shape, so two
    // entries sharing an icon costs a reader the one cue that is faster than
    // reading; `types.test.ts` asserts the icons are distinct.
    icon: "globe",
    title: "settings.public.title",
    summary: "settings.public.summary",
    adminOnly: true,
  },
  {
    // Beside the public catalogue: both are about readers who are not members,
    // and this one is what the Lectern in the hall shows them.
    path: "/settings/welcome",
    icon: "lamp",
    title: "settings.welcome.title",
    summary: "settings.welcome.summary",
    adminOnly: true,
    libraryOnly: true,
  },
  {
    path: "/settings/lending",
    icon: "handshake",
    title: "settings.lending.title",
    summary: "settings.lending.summary",
    adminOnly: true,
  },
  {
    path: "/settings/data",
    icon: "inbox",
    title: "settings.data.title",
    summary: "settings.data.summary",
    adminOnly: true,
  },
  {
    // Beside Data and accounts, which held the stations list until the
    // register outgrew a card: both are an admin deciding who and what may
    // reach the library. Not library only, since a household joins a phone too.
    path: "/settings/devices",
    icon: "camera",
    title: "settings.devices.title",
    summary: "settings.devices.summary",
    adminOnly: true,
  },
  {
    // The words the server writes to people. Not library only: the staff
    // digest and the address check go out in a household too, and the
    // screen leaves out the patron messages there itself.
    path: "/settings/mail",
    icon: "mail",
    title: "settings.mail.title",
    summary: "settings.mail.summary",
    adminOnly: true,
  },
  {
    path: "/settings/about",
    icon: "library",
    title: "about.title",
    summary: "settings.about.summary",
  },
];
