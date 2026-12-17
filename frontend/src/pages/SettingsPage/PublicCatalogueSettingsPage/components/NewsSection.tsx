import { useId, useState, type FormEvent } from "react";

import type {
  NewsItemIn,
  NewsItemOut,
  SettingsOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { longMonthDate } from "../../../../lib/date";
import { SettingsSection } from "../../../components";
import { useNews, type UseNewsResult } from "../hooks";

/** The schema's ceilings in the backend's models.py. Courtesies, not checks. */
const TITLE_MAX = 120;
const BODY_MAX = 2_000;

const INPUT =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

const EMPTY: NewsItemIn = { title: "", body: "", on_lectern: false };

/**
 * Library news (ticket 884): what an admin writes for the public catalogue,
 * each item shown on the Lectern too only where its box is ticked, which it
 * is not by default (owner, Q402 amended). Library mode alone, since a
 * household publishes nothing and has no Lectern.
 */
export default function NewsSection({ settings }: { settings: SettingsOut }) {
  const { t } = useTranslation();
  const shown = settings.library_mode ?? false;
  const news = useNews(shown);
  // The item being edited, `null` for a new one.
  const [editing, setEditing] = useState<NewsItemOut | null>(null);

  if (!shown) return null;

  return (
    <SettingsSection title={t("news.title")} icon="list">
      <p className={CAPTION}>{t("news.explain")}</p>
      <NewsErrors news={news} />
      <NewsForm
        key={editing?.id ?? "new"}
        editing={editing}
        news={news}
        onDone={() => setEditing(null)}
      />
      <NewsList
        items={news.items ?? []}
        news={news}
        editingId={editing?.id}
        onEdit={setEditing}
      />
    </SettingsSection>
  );
}

/** Why the list did not load, and why the latest write was refused. */
function NewsErrors({ news }: { news: UseNewsResult }) {
  const { t } = useTranslation();
  return (
    <>
      {news.loadError != null && (
        <ErrorState
          error={news.loadError}
          fallback={t("settings.couldNotLoad")}
        />
      )}
      {news.writeError != null && (
        <ErrorState
          error={news.writeError}
          fallback={t("common.somethingWentWrong")}
        />
      )}
    </>
  );
}

function NewsForm({
  editing,
  news,
  onDone,
}: {
  editing: NewsItemOut | null;
  news: UseNewsResult;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<NewsItemIn>(() => draftOf(editing));
  const titleId = useId();
  const bodyId = useId();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    news.save(editing?.id ?? null, draft, () => {
      setDraft(EMPTY);
      onDone();
    });
  };

  return (
    <form className="space-y-3" onSubmit={submit}>
      <div className="space-y-1">
        <label htmlFor={titleId} className="text-sm font-medium">
          {t("news.titleLabel")}
        </label>
        <input
          id={titleId}
          className={INPUT}
          required
          maxLength={TITLE_MAX}
          value={draft.title}
          onChange={(event) =>
            setDraft({ ...draft, title: event.target.value })
          }
        />
      </div>
      <div className="space-y-1">
        <label htmlFor={bodyId} className="text-sm font-medium">
          {t("news.bodyLabel")}
        </label>
        <textarea
          id={bodyId}
          className={INPUT}
          required
          rows={4}
          maxLength={BODY_MAX}
          value={draft.body}
          onChange={(event) => setDraft({ ...draft, body: event.target.value })}
        />
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.on_lectern ?? false}
          onChange={(event) =>
            setDraft({ ...draft, on_lectern: event.target.checked })
          }
        />
        {t("news.onLectern")}
      </label>
      <div className="flex gap-2">
        <Button type="submit" size="sm" isLoading={news.isWriting}>
          {t(editing === null ? "news.publish" : "common.save")}
        </Button>
        {editing !== null && (
          <Button type="button" size="sm" variant="ghost" onClick={onDone}>
            {t("common.cancel")}
          </Button>
        )}
      </div>
    </form>
  );
}

function NewsList({
  items,
  news,
  editingId,
  onEdit,
}: {
  items: NewsItemOut[];
  news: UseNewsResult;
  /** The item in the form, which cannot be deleted: the form's save would answer 404. */
  editingId: number | undefined;
  onEdit: (item: NewsItemOut) => void;
}) {
  const { t, locale } = useTranslation();
  if (items.length === 0) return <p className={CAPTION}>{t("news.none")}</p>;
  return (
    <ul className="divide-y divide-paper-200 dark:divide-paper-700">
      {items.map((item) => (
        <li key={item.id} className="flex items-start gap-3 py-2">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium">{item.title}</p>
            <p className={CAPTION}>
              {longMonthDate(item.published_at, locale)}
              {item.on_lectern && ` · ${t("news.alsoOnLectern")}`}
            </p>
          </div>
          <Button
            size="sm"
            variant="ghost"
            disabled={news.isWriting}
            onClick={() => onEdit(item)}
          >
            {t("common.edit")}
          </Button>
          <Button
            size="sm"
            variant="danger"
            disabled={news.isWriting || item.id === editingId}
            onClick={() => news.remove(item.id)}
          >
            {t("common.delete")}
          </Button>
        </li>
      ))}
    </ul>
  );
}

/** What the form starts from: the item's three written fields, or a blank one. */
function draftOf(editing: NewsItemOut | null): NewsItemIn {
  if (editing === null) return EMPTY;
  return {
    title: editing.title,
    body: editing.body,
    on_lectern: editing.on_lectern,
  };
}
