/**
 * What the mail texts screen draws, as data and pure rules over the listing.
 *
 * The server owns every rule a text meets: the screen keeps no copy, and a
 * refusal arrives from the preview or the save. What is here is how the
 * listing is laid out: which group a message sits in, what a card's badge
 * says, and which of the admin's edits differ from what is saved.
 */

import type {
  Locale,
  MailMessageOut,
  MailTextKeyOut,
  MailTextsOut,
} from "../../../api/generated/model";
import type { MessageKey } from "../../../i18n";

/** The card holding the words more than one message reads; the server's name for it. */
export const SHARED_CARD = "shared";

export type Group = "patrons" | "security" | "staff";

/** The order the groups are drawn in; the shared words follow them. */
export const GROUPS: readonly Group[] = ["patrons", "security", "staff"];

interface Placement {
  group: Group;
  /** Sent only in library mode, so left off the list in a household. */
  libraryOnly?: true;
}

/**
 * Where each message the server names is drawn. A message missing here is
 * drawn under Staff in every mode: the filter may only leave a message out
 * where it cannot be sent, never hide one a release added.
 */
const PLACEMENTS: Readonly<Record<string, Placement>> = {
  patronOverdue: { group: "patrons", libraryOnly: true },
  ready: { group: "patrons", libraryOnly: true },
  lapsing: { group: "patrons", libraryOnly: true },
  dueSoon: { group: "patrons", libraryOnly: true },
  autoRenewal: { group: "patrons", libraryOnly: true },
  expiry: { group: "patrons", libraryOnly: true },
  fileLoan: { group: "patrons", libraryOnly: true },
  paidForYou: { group: "patrons", libraryOnly: true },
  verify: { group: "security" },
  invite: { group: "security", libraryOnly: true },
  reset: { group: "security", libraryOnly: true },
  passwordChanged: { group: "security", libraryOnly: true },
  overdueDigest: { group: "staff" },
  deskCounts: { group: "staff", libraryOnly: true },
  patronSignIn: { group: "staff", libraryOnly: true },
  patronResets: { group: "staff", libraryOnly: true },
  printOutage: { group: "staff", libraryOnly: true },
};

const STAFF: Placement = { group: "staff" };

/** The messages to draw in each group, in the server's order. */
export function grouped(
  messages: readonly MailMessageOut[],
  libraryMode: boolean,
): { group: Group; messages: MailMessageOut[] }[] {
  const drawn = messages.filter(
    (message) => libraryMode || !placementOf(message.name).libraryOnly,
  );
  return GROUPS.map((group) => ({
    group,
    messages: drawn.filter(
      (message) => placementOf(message.name).group === group,
    ),
  })).filter((entry) => entry.messages.length > 0);
}

function placementOf(name: string): Placement {
  return PLACEMENTS[name] ?? STAFF;
}

/** What a card says of its texts in one language. */
export type Badge = "shipped" | "library" | "changed" | "notInUse";

/**
 * The badge of a card's `keys` in `locale`, the most pressing first: a saved
 * text that does not go out, then one whose shipped sentence moved, then the
 * library's own wording, else the shipped text.
 */
export function badgeOf(
  keys: readonly MailTextKeyOut[],
  locale: Locale,
): Badge {
  const texts = keys.map((key) => key.texts[locale]);
  const saved = texts.filter((text) => text?.override != null);
  if (saved.some((text) => text?.in_use === false)) return "notInUse";
  if (saved.some((text) => text?.changed)) return "changed";
  return saved.length > 0 ? "library" : "shipped";
}

/** The text that goes out for `key` in `locale` today: the library's, else the shipped one. */
export function savedText(key: MailTextKeyOut, locale: Locale): string {
  const text = key.texts[locale];
  return text?.override ?? text?.shipped ?? "";
}

/** The admin's edits that differ from what is saved, by key. */
export function changedEdits(
  keys: readonly MailTextKeyOut[],
  locale: Locale,
  edits: Readonly<Record<string, string>>,
): Record<string, string> {
  return Object.fromEntries(
    keys
      .filter(
        (key) =>
          edits[key.key] !== undefined &&
          edits[key.key] !== savedText(key, locale),
      )
      .map((key) => [key.key, edits[key.key] as string]),
  );
}

/** The keys of the shared card a message reads, in the listing's order. */
export function sharedRead(
  listing: MailTextsOut,
  message: MailMessageOut,
): MailTextKeyOut[] {
  const read = new Set(message.shared);
  return listing.shared.filter((key) => read.has(key.key));
}

/** Which form of a plural pair a key is, if it is one. */
export type Form = "one" | "other";

/**
 * What a key's field is labelled by: its role in the message (subject,
 * greeting, line per book) and, for a plural pair, its form. A month's key
 * carries its number.
 */
export function roleOf(key: string): {
  role: string;
  form?: Form;
  month?: number;
} {
  const parts = key.split(".");
  const last = parts.at(-1) ?? key;
  const form = last === "one" || last === "other" ? last : undefined;
  const named = form === undefined ? parts : parts.slice(0, -1);
  if (named[0] === "month") return { role: "month", month: Number(named[1]) };
  return { role: named.at(-1) ?? key, form };
}

/** The label of each role a key can have. A role missing here shows its key. */
export const ROLE_LABELS: Readonly<Record<string, MessageKey>> = {
  subject: "mailTexts.role.subject",
  greeting: "mailTexts.role.greeting",
  greetingUnnamed: "mailTexts.role.greetingUnnamed",
  intro: "mailTexts.role.intro",
  entry: "mailTexts.role.entry",
  entryReadingRoom: "mailTexts.role.entryReadingRoom",
  ask: "mailTexts.role.ask",
  fee: "mailTexts.role.fee",
  closing: "mailTexts.role.closing",
  body: "mailTexts.role.body",
  bodyNamed: "mailTexts.role.bodyNamed",
  record: "mailTexts.role.record",
  text: "mailTexts.role.text",
  whereLink: "mailTexts.role.whereLink",
  whereNoLink: "mailTexts.role.whereNoLink",
  ends: "mailTexts.role.ends",
  endsInAnHour: "mailTexts.role.endsInAnHour",
  endsOn: "mailTexts.role.endsOn",
  more: "mailTexts.role.more",
  noName: "mailTexts.role.noName",
  untitled: "mailTexts.role.untitled",
  days: "mailTexts.role.days",
  inbox: "mailTexts.role.inbox",
  long: "mailTexts.role.long",
  short: "mailTexts.role.short",
};

/** The title of each message the server names. A message missing here shows its name. */
export const MESSAGE_TITLES: Readonly<Record<string, MessageKey>> = {
  patronOverdue: "mailTexts.message.patronOverdue",
  ready: "mailTexts.message.ready",
  lapsing: "mailTexts.message.lapsing",
  dueSoon: "mailTexts.message.dueSoon",
  autoRenewal: "mailTexts.message.autoRenewal",
  expiry: "mailTexts.message.expiry",
  fileLoan: "mailTexts.message.fileLoan",
  paidForYou: "mailTexts.message.paidForYou",
  verify: "mailTexts.message.verify",
  invite: "mailTexts.message.invite",
  reset: "mailTexts.message.reset",
  passwordChanged: "mailTexts.message.passwordChanged",
  overdueDigest: "mailTexts.message.overdueDigest",
  deskCounts: "mailTexts.message.deskCounts",
  patronSignIn: "mailTexts.message.patronSignIn",
  patronResets: "mailTexts.message.patronResets",
  printOutage: "mailTexts.message.printOutage",
};

/** The sentence each refusal code the server sends is worded as. */
export const REFUSALS: Readonly<Record<string, MessageKey>> = {
  brace: "mailTexts.refusal.brace",
  unknown_placeholder: "mailTexts.refusal.unknownPlaceholder",
  missing_placeholder: "mailTexts.refusal.missingPlaceholder",
  repeated_placeholder: "mailTexts.refusal.repeatedPlaceholder",
  field_access: "mailTexts.refusal.fieldAccess",
  format_spec: "mailTexts.refusal.formatSpec",
  empty: "mailTexts.refusal.empty",
  control: "mailTexts.refusal.control",
  too_long: "mailTexts.refusal.tooLong",
};
