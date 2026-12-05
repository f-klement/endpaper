import { useState } from "react";

import type { WelcomeImageOut } from "../../../../api/generated/model";
import { Button, Icon } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { cropOf } from "../../../../lib/welcomeFrame";

interface ImageListProps {
  images: WelcomeImageOut[];
  disabled: boolean;
  onFrame: (image: WelcomeImageOut) => void;
  onRemove: (token: string) => void;
  /** Every token once, in the new order. */
  onReorder: (tokens: string[]) => void;
}

/** `tokens` with the entry at `from` moved to `to`. */
function moved(tokens: string[], from: number, to: number): string[] {
  const next = [...tokens];
  const [token] = next.splice(from, 1);
  if (token !== undefined) next.splice(to, 0, token);
  return next;
}

/**
 * The saved pictures in the order the screen shows them.
 *
 * Dragging a row reorders the list; the arrow buttons do the same for a
 * keyboard or a screen reader, which cannot drag. Deleting asks first: the
 * picture leaves the screen at once and there is no undo.
 */
export default function ImageList({
  images,
  disabled,
  onFrame,
  onRemove,
  onReorder,
}: ImageListProps) {
  const { t } = useTranslation();
  const [dragged, setDragged] = useState<number | null>(null);
  const tokens = images.map((image) => image.token);
  const move = (from: number, to: number) => {
    if (from !== to) onReorder(moved(tokens, from, to));
  };
  const confirmRemove = (token: string, number: number) => {
    if (window.confirm(t("welcomeSettings.deleteConfirm", { number }))) {
      onRemove(token);
    }
  };

  return (
    <ol className="space-y-2">
      {images.map((image, index) => {
        const number = index + 1;
        return (
          <li
            key={image.token}
            draggable={!disabled}
            onDragStart={() => setDragged(index)}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              if (dragged !== null) move(dragged, index);
              setDragged(null);
            }}
            onDragEnd={() => setDragged(null)}
            className="flex items-center gap-3 rounded-lg border border-paper-200 p-2 dark:border-paper-700"
          >
            <img
              src={image.url}
              alt={t("welcomeSettings.picture", { number })}
              className="h-12 w-20 shrink-0 rounded object-cover"
            />
            <span className="min-w-0 flex-1 text-sm">
              {t(`welcomeSettings.fit.${cropOf(image).fit}`)}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={disabled || index === 0}
              aria-label={t("welcomeSettings.moveUp", { number })}
              onClick={() => move(index, index - 1)}
            >
              <Icon name="chevron" className="h-4 w-4 -rotate-90" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={disabled || index === images.length - 1}
              aria-label={t("welcomeSettings.moveDown", { number })}
              onClick={() => move(index, index + 1)}
            >
              <Icon name="chevron" className="h-4 w-4 rotate-90" />
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={disabled}
              onClick={() => onFrame(image)}
            >
              {t("welcomeSettings.editFraming", { number })}
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={disabled}
              aria-label={t("welcomeSettings.delete", { number })}
              onClick={() => confirmRemove(image.token, number)}
            >
              <Icon name="trash" className="h-4 w-4" />
            </Button>
          </li>
        );
      })}
    </ol>
  );
}
