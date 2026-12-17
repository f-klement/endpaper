import type { PublicNewsItemOut } from "../../api/generated/model";
import { useTranslation } from "../../i18n";
import { longMonthDate } from "../../lib/date";

interface LibraryNewsProps {
  /** The items to show, newest first, as the server answers them. */
  items: PublicNewsItemOut[];
}

/**
 * The library's news (ticket 884), as the public catalogue and the Lectern
 * both draw it. Dumb: the page reads the items from its own route, the public
 * one or the Lectern's, which decides which items it is given.
 *
 * **Nothing at all while there are none**, not a heading over an empty list:
 * a library with no news has nothing to say here. The text keeps the line
 * breaks the admin typed.
 */
export default function LibraryNews({ items }: LibraryNewsProps) {
  const { t, locale } = useTranslation();
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="library-news" className="mb-6 space-y-3">
      <h2
        id="library-news"
        className="text-sm font-semibold text-paper-900 dark:text-paper-100"
      >
        {t("news.heading")}
      </h2>
      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.id} className="card p-4">
            <article>
              <h3 className="font-medium text-paper-900 dark:text-paper-100">
                {item.title}
              </h3>
              <p className="text-xs text-paper-600 dark:text-paper-400">
                {longMonthDate(item.published_at, locale)}
              </p>
              <p className="mt-2 whitespace-pre-line text-sm text-paper-700 dark:text-paper-200">
                {item.body}
              </p>
            </article>
          </li>
        ))}
      </ul>
    </section>
  );
}
