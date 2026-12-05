import { useTranslation } from "../../i18n";
import ErrorLayout from "./components/ErrorLayout";

/**
 * A screen whose code would not load: the connection dropped, or the app was
 * updated since the tab opened and the old build's files are gone.
 *
 * Not a route: the page boundary in `app/components/PageBoundary.tsx` draws it
 * in place of the screen. The button reloads the document rather than retrying
 * the render, because a failed `import()` is remembered for the life of the
 * page and a retry would fail the same way.
 */
export default function UnloadedPage() {
  const { t } = useTranslation();
  return (
    <ErrorLayout
      icon="alert"
      code={t("error.unloaded.code")}
      title={t("error.unloaded.title")}
      message={t("error.unloaded.message")}
      action={
        <button
          // It replaces the screen that held focus, a camera button pressed
          // inside it for one, so focus would otherwise fall to <body>.
          autoFocus
          onClick={() => window.location.reload()}
          className="inline-block px-5 py-2.5 bg-accent-fill hover:bg-accent-fill-hover text-on-accent text-sm font-semibold rounded-lg transition-colors"
        >
          {t("error.reload")}
        </button>
      }
    />
  );
}
