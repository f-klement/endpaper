interface MeterBarProps {
  value: number;
  /** What a full bar stands for. A max of 0 or less draws an empty bar rather than NaN. */
  max: number;
  /** A text colour class: the bar fills with `currentColor`, so a palette switch recolours it. */
  colorClass?: string;
}

/**
 * One proportional bar, drawn by hand in SVG (Q223): no chart library, and
 * every colour a palette token. Hidden from a screen reader, so the caller
 * writes the figure beside it.
 */
export default function MeterBar({
  value,
  max,
  colorClass = "text-accent-400",
}: MeterBarProps) {
  const width = max > 0 ? (Math.min(value, max) / max) * 100 : 0;
  return (
    <svg
      aria-hidden="true"
      className={`h-2 flex-1 ${colorClass}`}
      viewBox="0 0 100 2"
      preserveAspectRatio="none"
    >
      <rect
        width="100"
        height="2"
        rx="1"
        className="fill-paper-200 dark:fill-paper-800"
      />
      <rect width={width} height="2" rx="1" fill="currentColor" />
    </svg>
  );
}
