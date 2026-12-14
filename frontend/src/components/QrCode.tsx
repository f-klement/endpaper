import qrcode from "qrcode-generator";
import { useMemo } from "react";

interface QrCodeProps {
  /** What the code encodes. */
  value: string;
  /** Read by a screen reader in place of the picture. */
  label: string;
}

/** The quiet zone a reader needs around the modules, in modules, as the standard asks. */
const QUIET_ZONE = 4;

/**
 * A QR code drawn as SVG rectangles, one per dark module.
 *
 * Built from the module matrix rather than the library's own markup, so no
 * string becomes HTML. Black on white whatever the theme: a camera reads dark
 * on light, and an inverted code is one many phone readers refuse.
 */
export default function QrCode({ value, label }: QrCodeProps) {
  const modules = useMemo(() => {
    const code = qrcode(0, "M");
    code.addData(value);
    code.make();
    const count = code.getModuleCount();
    const dark: { row: number; col: number }[] = [];
    for (let row = 0; row < count; row++) {
      for (let col = 0; col < count; col++) {
        if (code.isDark(row, col)) dark.push({ row, col });
      }
    }
    return { count, dark };
  }, [value]);

  const size = modules.count + QUIET_ZONE * 2;
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${size} ${size}`}
      shapeRendering="crispEdges"
      className="h-56 w-56"
    >
      <rect width={size} height={size} fill="#ffffff" />
      {modules.dark.map(({ row, col }) => (
        <rect
          key={`${row}:${col}`}
          x={col + QUIET_ZONE}
          y={row + QUIET_ZONE}
          width={1}
          height={1}
          fill="#000000"
        />
      ))}
    </svg>
  );
}
