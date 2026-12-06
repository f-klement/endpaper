import type {
  Locale,
  MailMessageOut,
  MailTextKeyOut,
  MailTextsOut,
} from "../../../../api/generated/model";
import { Button } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import {
  badgeOf,
  grouped,
  SHARED_CARD,
  type Badge,
  type Group,
} from "../types";
import { cardTitle } from "./MessageEditor";

const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

const GROUP_TITLES: Record<Group, MessageKey> = {
  patrons: "mailTexts.group.patrons",
  security: "mailTexts.group.security",
  staff: "mailTexts.group.staff",
};

const BADGES: Record<Badge, MessageKey> = {
  shipped: "mailTexts.badge.shipped",
  library: "mailTexts.badge.library",
  changed: "mailTexts.badge.changed",
  notInUse: "mailTexts.badge.notInUse",
};

const CHANNELS: Record<string, MessageKey> = {
  mail: "mailTexts.channel.mail",
  telegram: "mailTexts.channel.telegram",
  webhook: "mailTexts.channel.webhook",
};

interface MessageListProps {
  listing: MailTextsOut;
  locale: Locale;
  libraryMode: boolean;
  onOpen: (card: string) => void;
}

/** Every message the server sends, grouped, each a card naming its state. */
export default function MessageList({
  listing,
  locale,
  libraryMode,
  onOpen,
}: MessageListProps) {
  const { t } = useTranslation();

  return (
    <>
      {grouped(listing.messages, libraryMode).map(({ group, messages }) => (
        <SettingsSection key={group} title={t(GROUP_TITLES[group])} icon="mail">
          <ul className="space-y-2">
            {messages.map((message) => (
              <MessageRow
                key={message.name}
                card={message.name}
                keys={message.keys}
                channels={message}
                locale={locale}
                onOpen={onOpen}
              />
            ))}
          </ul>
          {group === "staff" && (
            <p className={`${CAPTION} mt-3`}>{t("mailTexts.webhookDigest")}</p>
          )}
        </SettingsSection>
      ))}
      <SettingsSection title={t("mailTexts.group.shared")} icon="list">
        <ul>
          <MessageRow
            card={SHARED_CARD}
            keys={listing.shared}
            channels={null}
            locale={locale}
            onOpen={onOpen}
          />
        </ul>
      </SettingsSection>
    </>
  );
}

interface MessageRowProps {
  card: string;
  keys: readonly MailTextKeyOut[];
  channels: MailMessageOut | null;
  locale: Locale;
  onOpen: (card: string) => void;
}

function MessageRow({ card, keys, channels, locale, onOpen }: MessageRowProps) {
  const { t } = useTranslation();
  const title = cardTitle(t, card);
  const badge = badgeOf(keys, locale);

  return (
    <li className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <p className="text-sm font-medium">{title}</p>
        <p className={CAPTION}>
          {channels === null
            ? t("mailTexts.sharedSummary")
            : channels.channels
                .map((channel) => {
                  const label = CHANNELS[channel];
                  return label === undefined ? channel : t(label);
                })
                .join(", ")}
        </p>
      </div>
      <div className="flex items-center gap-2">
        <span
          className={`rounded-full px-2 py-0.5 text-xs ${badge === "shipped" || badge === "library" ? "bg-paper-100 dark:bg-paper-800" : "bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100"}`}
        >
          {t(BADGES[badge])}
        </span>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => onOpen(card)}
          aria-label={t("mailTexts.editFor", { message: title })}
        >
          {t("mailTexts.edit")}
        </Button>
      </div>
    </li>
  );
}
