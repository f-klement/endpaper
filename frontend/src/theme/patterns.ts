/**
 * Wallpaper: William Morris repeats, decorated papers, and ornament from other
 * traditions.
 *
 * The papers are the ones a book is actually bound with: marbled sheets,
 * Japanese repeats, a Greek fret, an Insular plait, a Persian marquetry field
 * and a Secession endpaper. They are here for the same reason the Morris
 * repeats are, and they pull the engine in the other direction: a Morris tile
 * is grown along curves and a decorated paper is set out on a lattice, so
 * between them they need both halves of what is below. The other traditions,
 * an Ottoman velvet, a Gothic diaper and a porcelain ground, are drawn from
 * the same two halves.
 *
 * Drawn here rather than shipped as images, for three reasons. Morris designs
 * themselves are public domain (he died in 1896), but the high-resolution scans
 * that circulate are mostly museum photographs published under their own terms,
 * so "it is a Morris" is not on its own a licence. A tileable SVG is a few
 * kilobytes against a few hundred for a repeating raster, and it takes its
 * colour from the theme instead of needing a second file for dark mode.
 *
 * The papers raise the same question and answer it more easily: every one of
 * them is a geometric construction from a living tradition, with no author to
 * have held a copyright in a rule for setting out circles on a lattice. What
 * each pattern reproduces, and on what basis, is tabulated in
 * `docs/theming.md`. Nothing here is traced from an image; each pattern is
 * written as a rule, and the rule is what follows.
 *
 * ## The foliage is grown along the stems, not placed beside them
 *
 * The first attempt at this hand-placed each leaf at a chosen coordinate. Two
 * things went wrong and both are visible immediately: the leaves float free of
 * the branches they are supposed to be growing from, and hand-placing enough of
 * them to reach the density of a real repeat is not something anybody sustains,
 * so the pattern comes out sparse and reads as a lattice with stamps on it.
 *
 * So a stem here is *data*, a list of cubic segments, and both the drawn path
 * and the placement of every leaf on it come from that same list. Leaves are
 * sampled along the curve and rotated to its tangent, which is why they sit on
 * the branch and lie along it. Density is then a number rather than an hour of
 * placing shapes.
 *
 * ## Planes, because one weight reads as clip art
 *
 * A repeat is never a single plane of motifs. There is a **ground**: the slow
 * meandering structure that carries the eye around the tile. There is an
 * **under** plane of foliage behind the foliage, which is depth rather than
 * more leaves. There is the **foliage** itself, drawn stronger. And there is
 * the **bloom**: the few flowers or berries that anchor the design, stronger
 * again and rare. A pattern declares only the planes it has, so a design with
 * no flower in it has two or three. Flattening the weights into one is what
 * turns an arabesque into a scatter of shapes.
 *
 * ## A motif is written once
 *
 * Willow places three shapes 166 times, Asanoha places two 112 times, and the
 * plait places its lozenge 32 times. Written out at every placement that is
 * kilobytes of repeated `d` attributes, and it is what makes detail
 * unaffordable, because a detail costs its own bytes times every instance. Each
 * shape goes into `<defs>` once and every placement is a `<use>`, so detail is
 * paid for once and the tile gets smaller as it gets more intricate.
 *
 * ## How strongly a layer is drawn is solved, not written down
 *
 * A layer states a **weight**, which is how far one of its marks should move
 * the page, in OKLab lightness. The opacity that reaches it is solved against
 * the palette's own ink and page. It has to be that way round: the ink follows
 * the palette, and one opacity over many inks is as many weights, measured
 * 1.27x apart in light and 1.32x in dark across the seven palettes that shipped
 * when that was measured, which is the width of the whole budget the tile is
 * supposed to sit inside.
 *
 * ## Motifs are spaced along the curve, not along the parameter
 *
 * `grow` places one motif every `spacing` px of arc. It used to place a count
 * per cubic, which made density and segment count one variable: refining a stem
 * silently multiplied its foliage, so no judgement about intricacy could be made
 * without changing two things at once.
 *
 * ## Seamlessness is structural, not hand-placed
 *
 * Each layer is defined once and `<use>`d at nine offsets, so the tile is drawn
 * surrounded by its own neighbours and the viewBox clips the overhang. Motifs
 * can then run off any edge and reappear correctly on the opposite one, which
 * is what lets the stems be drawn as continuous growth rather than as shapes
 * carefully kept clear of the boundary.
 *
 * ## Anything that varies with position must be periodic in the tile
 *
 * The nine offsets handle a *shape* that crosses an edge. They do nothing for a
 * *quantity* that varies across the tile, and there are three of those here
 * already: the marbling's sine frequencies, the pitch of a lattice, and the
 * density a stem carries its foliage at. For any of them, seamlessness is one
 * condition:
 *
 * > `f(x + size, y) = f(x, y)` and `f(x, y + size) = f(x, y)`.
 *
 * A function built from harmonics of `2 pi / size` satisfies it, which is why
 * `flow` refuses a non-integer cycle count. A pitch satisfies it when it
 * divides `size`, which is why `lattice` throws when it does not. A monotonic
 * gradient across the tile satisfies it for no value at all, and produces a
 * visible band at every repeat.
 *
 * **A function of the branch parameter is seamless for free**, because all nine
 * copies draw the same branch. Only a function of absolute position needs the
 * condition. That is what makes density along a stem, which is deferred rather
 * than impossible, cost nothing to make correct when somebody wants it.
 *
 * It is written here once because it was discovered twice, in two
 * pattern-specific comments, and it is a property of the tiling rather than of
 * either pattern.
 *
 * They are still wallpaper: faint enough to give the page a texture at arm's
 * length, not enough to compete with a book cover.
 */

import type { ResolvedTheme } from "./index";
import { parseHex, solveAlpha } from "./oklab";
import { PAGE_TOKEN } from "./palettes";

/**
 * The weights a layer can be drawn at, faintest first.
 *
 * `under` is foliage drawn behind the foliage: the mass of small leaves a
 * Morris repeat has between its stems, which reads as depth rather than as more
 * leaves. It is a separate weight and not a fainter foliage because the order
 * matters, and the order is what this list is.
 */
export type LayerWeight = "ground" | "under" | "foliage" | "bloom";

export interface Layer {
  /** Which weight it is drawn at. `TARGETS` holds what that weight means. */
  weight: LayerWeight;
  /**
   * The layer body. `{ink}` and `{bloom}` are substituted for its colours, so a
   * pattern names no colour of its own.
   */
  body: string;
}

/**
 * Which group a pattern belongs to.
 *
 * The split is editorial rather than technical: a Morris repeat is a wallpaper,
 * a decorated paper is what is pasted inside the board of a book, and an
 * ornament is a repeat from another tradition that is neither, such as a
 * velvet or a porcelain ground. The picker shows one heading per family. The
 * split also scopes the one rule that cannot apply to all of them, in
 * `patterns.test.ts`: a Morris repeat is admitted partly on how densely it is
 * grown, and a plait grown densely is not a plait.
 */
export type PatternFamily = "morris" | "papers" | "ornament";

export interface Pattern {
  /** Stable id, used as the storage key and in tests. */
  id: string;
  /** The historical title of the design, or the tradition it is drawn from. */
  name: string;
  /** Which heading it sits under. */
  family: PatternFamily;
  /** Tile size in px. Larger reads as wallpaper, smaller as noise. */
  size: number;
  /** One `<path id>` per distinct motif, however many times it is placed. */
  defs: string;
  /** Faintest first: `patternDataUri` draws them in this order. */
  layers: Layer[];
}

/**
 * Interns the motifs a pattern draws.
 *
 * A shape is defined by being placed, so nothing can reach `<defs>` that no
 * layer references and no `<use>` can point at a definition that is not there.
 */
interface MotifSet {
  /** The id for a shape, defining it on first use. */
  id(shape: string): string;
  /** The `<defs>` body: every shape once, in first-use order. */
  defs(): string;
}

function motifSet(): MotifSet {
  const ids = new Map<string, string>();
  return {
    id(shape) {
      const existing = ids.get(shape);
      if (existing !== undefined) return existing;
      const next = `m${ids.size}`;
      ids.set(shape, next);
      return next;
    },
    defs() {
      return [...ids]
        .map(([shape, id]) => `<path id="${id}" d="${shape}"/>`)
        .join("");
    },
  };
}

// ── Curves ────────────────────────────────────────────────────────────────────

export type Point = [number, number];

/** One cubic Bezier: start, two control points, end. */
type Cubic = [Point, Point, Point, Point];

/** A branch is a run of cubics sharing endpoints. */
export type Branch = Cubic[];

function pointAt([p0, p1, p2, p3]: Cubic, t: number): Point {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return [
    a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
  ];
}

/** The curve's direction at `t`, in degrees, for rotating a motif onto it. */
function angleAt([p0, p1, p2, p3]: Cubic, t: number): number {
  const u = 1 - t;
  const a = 3 * u * u;
  const b = 6 * u * t;
  const c = 3 * t * t;
  const dx = a * (p1[0] - p0[0]) + b * (p2[0] - p1[0]) + c * (p3[0] - p2[0]);
  const dy = a * (p1[1] - p0[1]) + b * (p2[1] - p1[1]) + c * (p3[1] - p2[1]);
  return (Math.atan2(dy, dx) * 180) / Math.PI;
}

function round(value: number): number {
  return Math.round(value * 10) / 10;
}

/** The `d` attribute for a branch. */
function branchPath(branch: Branch): string {
  const [first] = branch;
  if (!first) return "";
  const start = `M${round(first[0][0])} ${round(first[0][1])}`;
  const curves = branch
    .map(
      ([, c1, c2, end]) =>
        `C${round(c1[0])} ${round(c1[1])} ${round(c2[0])} ${round(c2[1])} ` +
        `${round(end[0])} ${round(end[1])}`,
    )
    .join("");
  return start + curves;
}

function stems(branches: Branch[], width: number): string {
  const paths = branches
    .map((branch) => `<path d="${branchPath(branch)}"/>`)
    .join("");
  return stroked(paths, width);
}

/**
 * A branch measured by arc length.
 *
 * Sampling uniformly in the Bezier parameter is not sampling uniformly along the
 * curve: motifs bunch where the curve is slow. On the stems as they stand that
 * is worth 1.14x on Pimpernel's ogee and nothing on the other three, which is
 * why nobody has needed it. It stops being true the moment a branch gains
 * segments: refining Willow's serpentine from two cubics to four takes its
 * spacing spread from 1.01x to 2.83x. Remove this and the next person to add a
 * cubic gets a bunched stem and twice the leaves.
 */
interface Arc {
  /** Total length in px. */
  length: number;
  /** Position and tangent at a distance along the whole branch. */
  at(distance: number): { x: number; y: number; angle: number };
}

/** Samples per cubic. 16 measures these curves to well under a pixel. */
const ARC_SAMPLES = 16;

interface Mark {
  distance: number;
  segment: Cubic;
  t: number;
}

export function measure(branch: Branch): Arc {
  const marks: Mark[] = [];
  let total = 0;

  for (const segment of branch) {
    if (marks.length === 0) marks.push({ distance: 0, segment, t: 0 });
    let previous = pointAt(segment, 0);
    for (let step = 1; step <= ARC_SAMPLES; step += 1) {
      const t = step / ARC_SAMPLES;
      const point = pointAt(segment, t);
      total += Math.hypot(point[0] - previous[0], point[1] - previous[1]);
      marks.push({ distance: total, segment, t });
      previous = point;
    }
  }

  return {
    length: total,
    at: (distance) => positionAt(marks, distance),
  };
}

/** Position and tangent `distance` along the branch `marks` sampled. */
function positionAt(
  marks: readonly Mark[],
  distance: number,
): { x: number; y: number; angle: number } {
  let index = 1;
  while (index < marks.length - 1 && marks[index]!.distance < distance) {
    index += 1;
  }
  const before = marks[index - 1]!;
  const after = marks[index]!;
  const span = after.distance - before.distance;
  const fraction = span > 0 ? (distance - before.distance) / span : 0;
  // Across a segment boundary the two marks are in different cubics, and
  // the earlier one is the later one's t=0: the endpoints are shared, so
  // interpolating from zero is exact rather than approximate.
  const from = before.segment === after.segment ? before.t : 0;
  const t = from + (after.t - from) * fraction;
  const [x, y] = pointAt(after.segment, t);
  return { x, y, angle: angleAt(after.segment, t) };
}

interface GrowOptions {
  /** The motif, drawn around the origin pointing along +x. */
  shape: string;
  /** Px between motifs, measured along the branch rather than per cubic. */
  spacing: number;
  /** Degrees off the tangent. Positive leans one way, negative the other. */
  lean?: number;
  /** Alternate the lean side down the branch, as a real stem does. */
  alternate?: boolean;
  /** Motif scale, or a pair cycled through for a less mechanical run. */
  scale?: number | number[];
  /** Skip the first and last fraction of the branch, where branches meet. */
  inset?: number;
  /**
   * What the scale is multiplied by at the far end of the branch.
   *
   * A stem thins as it grows and its leaves get smaller with it. Below 1 the
   * run tapers toward the tip, which is what a real branch does and what the
   * scale cycle alone cannot express: a cycle repeats, and growth does not.
   */
  taper?: number;
  /**
   * How far a placement may wander, as a fraction of the spacing.
   *
   * Seeded from the placement's own position, never from a counter and never
   * from `Math.random`. Two things depend on that: the tile has to render
   * identically on every call or the browser re-rasterises the background
   * continuously, and a placement's wander must not change when a placement
   * before it is added or removed.
   */
  jitter?: number;
}

/**
 * A deterministic number in [0, 1) from a position.
 *
 * FNV-1a over the coordinates, quantised to a sixteenth of a pixel. It is here
 * for two jobs. It seeds the jitter, and it phases the lean and scale cycles,
 * where it replaced `Math.round(x + y)`.
 *
 * That replacement fixes half of a defect the old comment recorded. A linear
 * phase collapses whenever two congruent branches are a multiple of the cycle
 * length apart, which is why Strawberry's two climbing stems came out
 * pixel-identical; a hash is not linear in the position, so a translation is
 * not a translation of the phase, and the two now differ from their first leaf.
 *
 * It does not fix the other half and cannot. A two-value scale cycle matches on
 * half its phases whatever function chooses them, so two congruent branches
 * still coincide half the time. What fixes that is the jitter, which is a
 * function of the position rather than of a phase, and it is why every run with
 * a two-value cycle asks for some.
 */
function seed(...values: number[]): number {
  let hash = 2166136261;
  for (const value of values) {
    hash ^= Math.round(value * 16) | 0;
    hash = Math.imul(hash, 16777619);
  }
  return ((hash >>> 8) & 0xffff) / 0x10000;
}

/** One placement of a defined motif. */
function place(
  href: string,
  x: number,
  y: number,
  rotation: number,
  size: number,
): string {
  const turn = round(rotation);
  return (
    `<use href="#${href}" transform="translate(${round(x)} ${round(y)})` +
    (turn === 0 ? "" : ` rotate(${turn})`) +
    (size === 1 ? "" : ` scale(${size})`) +
    `"/>`
  );
}

/**
 * Place motifs along a branch, rotated onto its tangent.
 *
 * This is the whole reason the patterns look like plants: a leaf inherits the
 * direction of the stem it grows from, so a run of them follows the curve
 * instead of pointing wherever it was typed.
 */
function grow(
  motifs: MotifSet,
  branches: Branch[],
  options: GrowOptions,
): string {
  const {
    shape,
    spacing,
    lean = 55,
    alternate = true,
    scale = 1,
    inset = 0.08,
    taper = 1,
    jitter = 0,
  } = options;
  const href = motifs.id(shape);
  const scales = Array.isArray(scale) ? scale : [scale];
  const run = { spacing, lean, alternate, inset, taper, jitter };
  return branches
    .map((branch) => growBranch(href, scales, branch, run))
    .join("");
}

/** A run's options once `grow` has filled in every default. */
type Run = Required<Omit<GrowOptions, "shape" | "scale">>;

/** Every placement along one branch, which is where the cycles restart. */
function growBranch(
  href: string,
  scales: number[],
  branch: Branch,
  run: Run,
): string {
  const { spacing, lean, alternate, inset, taper, jitter } = run;
  const arc = measure(branch);
  const usable = arc.length * (1 - 2 * inset);
  const count = Math.max(1, Math.round(usable / spacing) + 1);
  const { origin, phase } = cycleStart(branch);

  const parts: string[] = [];
  for (let step = 0; step < count; step += 1) {
    const even =
      arc.length * inset +
      (count === 1 ? usable / 2 : (usable * step) / (count - 1));
    const { wander, wobble } = jitterAt(origin, step, jitter, spacing);
    const along = Math.max(0, Math.min(arc.length, even + wander));
    const { x, y, angle } = arc.at(along);
    const cycle = step + phase;
    const side = alternate && cycle % 2 === 1 ? -1 : 1;
    const shrink = taperAt(step, count, taper);
    parts.push(
      place(
        href,
        x,
        y,
        angle + lean * side,
        Math.round(scales[cycle % scales.length]! * shrink * wobble * 100) /
          100,
      ),
    );
  }
  return parts.join("");
}

/**
 * Where the lean and scale cycles start, taken from where the branch does.
 *
 * The cycles used to run off a counter shared by every branch in the call,
 * so which side a leaf leaned to depended on how many motifs happened to be
 * emitted before it and adding one twig flipped every leaf downstream.
 * Restarting them at zero per branch fixes that and introduces the opposite
 * fault: congruent branches come out pixel-identical, and Willow has two
 * serpentines that are the same curve 130px apart. Phasing from the start
 * point separates them without making either depend on the others.
 */
function cycleStart(branch: Branch): { origin: Point; phase: number } {
  const origin = branch[0]?.[0] ?? [0, 0];
  return { origin, phase: Math.floor(seed(origin[0], origin[1]) * 1024) };
}

/**
 * What a run's scale is multiplied by at placement `step` of `count`: 1 at the
 * first, `taper` at the last.
 *
 * The taper runs on the even position rather than the jittered one, so moving
 * a leaf does not also resize it.
 */
function taperAt(step: number, count: number, taper: number): number {
  const grown = count === 1 ? 1 : step / (count - 1);
  return 1 + (taper - 1) * grown;
}

/**
 * How far one placement wanders from the even spacing, and how much its size
 * wobbles, both seeded from the branch origin and the step.
 *
 * Wander is never past half the spacing: two motifs that swapped places would
 * cross their own stem.
 */
function jitterAt(
  origin: Point,
  step: number,
  jitter: number,
  spacing: number,
): { wander: number; wobble: number } {
  if (!jitter) return { wander: 0, wobble: 1 };
  return {
    wander: (seed(origin[0], origin[1], step) - 0.5) * jitter * spacing,
    wobble: 1 + (seed(step, origin[1], origin[0]) - 0.5) * jitter,
  };
}

/** A placement of one motif, for the few that are positioned deliberately. */
interface At {
  x: number;
  y: number;
  r?: number;
  s?: number;
}

/** Stamp a shape at chosen points, for blooms that anchor a repeat. */
function scatter(motifs: MotifSet, shape: string, placements: At[]): string {
  const href = motifs.id(shape);
  return placements
    .map(({ x, y, r = 0, s = 1 }) => place(href, x, y, r, s))
    .join("");
}

/**
 * Wrap motifs in the bloom colour.
 *
 * Every filled motif takes `{bloom}`, so the leaves are rose and only the stems
 * are ink. That is deliberate and long-standing rather than an oversight, and it
 * is the reason `bloom` names two things in this file: a layer weight, and the
 * colour every motif is painted in whatever weight it is drawn at.
 *
 * Splitting the flowers into their own layer is what makes the leaf colour
 * changeable at all, since the two can now be painted separately. Which colour
 * a leaf should be is deferred on purpose: at the tile mean the difference
 * measures 0.0026 to 0.0058 in OKLab, which is below anything worth arguing
 * about, so it is a decision to be taken by looking at it once.
 *
 * No veins. A midrib is buildable here for about fifty bytes, as a closed
 * sliver inside the leaf's own outline knocked out by `fill-rule="evenodd"`,
 * and it was built and measured before being taken out again: on Pimpernel it
 * removes 4.4% of the foliage's ink and moves the tile's tint contrast by
 * 0.35%, from 1.696 to 1.690, against an admission floor of 0.196. It is real
 * ink that changes nothing anybody can see, which is the definition of detail
 * that does not survive the scale it is drawn at. See `docs/decisions.md`.
 */
function filled(body: string): string {
  return `<g fill="{bloom}">${body}</g>`;
}

/**
 * Wrap marks in a stroke.
 *
 * The papers are drawn almost entirely in line rather than in mass, so this is
 * to them what `filled` is to the Morris repeats. `stems` is the same wrapper
 * with the branch drawing built in.
 */
function stroked(body: string, width: number, colour = "{ink}"): string {
  return (
    `<g fill="none" stroke="${colour}" stroke-width="${width}" ` +
    `stroke-linecap="round">${body}</g>`
  );
}

// ── Primitives for the decorated papers ─────────────────────────────────

/** How a lattice is laid out. See `lattice`. */
interface LatticeOptions {
  /**
   * Offset every other row by half a column.
   *
   * What interlocks Seigaiha's fans into scales and what makes Asanoha's
   * hexagons a honeycomb rather than a grid of them. It is an option here and
   * not two lines at the call site because of what it costs to get wrong: the
   * offset repeats every two rows, so a tile with an **odd** number of rows
   * puts two unstaggered rows next to each other across the seam and the
   * lattice breaks in a band on every repeat.
   *
   * Asanoha shipped like that. Seven rows on a 420px tile, `row % 2` applied by
   * hand, and a 60px band of broken honeycomb at every tile boundary: 14% of
   * the page, visible in a render, and invisible to every test.
   */
  stagger?: boolean;
}

/**
 * Place a unit at every cell of a grid.
 *
 * Two invariants, both exceptions rather than tests, because both produce a
 * seam that is invisible in a diff, obvious on a page, and reachable only
 * through this one function.
 *
 * **The pitch must divide the extent**, or the cells do not meet across the
 * seam. Said honestly, this check is weaker than it looks: a caller that
 * derives its extent from its own pitch, as Asanoha does, satisfies it by
 * construction and learns nothing. It catches a typed pitch, not a wrong
 * layout.
 *
 * **A staggered lattice needs an even number of rows**, which is the one that
 * actually caught something. The pitch check could never have: it was cited as
 * the guard on Asanoha's seamlessness and it was vacuous for exactly that
 * pattern.
 */
export function lattice(
  size: number | { x: number; y: number },
  pitch: { x: number; y: number },
  unit: (cell: { x: number; y: number; column: number; row: number }) => string,
  options: LatticeOptions = {},
): string {
  const { columns, rows } = cellCounts(size, pitch, options);
  const parts: string[] = [];
  for (let column = 0; column < columns; column += 1) {
    for (let row = 0; row < rows; row += 1) {
      const shift = options.stagger && row % 2 === 1 ? pitch.x / 2 : 0;
      parts.push(
        unit({ x: column * pitch.x + shift, y: row * pitch.y, column, row }),
      );
    }
  }
  return parts.join("");
}

/**
 * How many columns and rows a lattice has, once both invariants on `lattice`
 * hold. Throws where either does not.
 */
function cellCounts(
  size: number | { x: number; y: number },
  pitch: { x: number; y: number },
  options: LatticeOptions,
): { columns: number; rows: number } {
  // A pair rather than one number, because Asanoha's lattice is laid out in a
  // taller space than the tile and squashed into it afterwards. See the note on
  // the squash: the repeat has to be exact in the space the cells are counted
  // in, which for that pattern is not the tile.
  const extent = typeof size === "number" ? { x: size, y: size } : size;
  const columns = extent.x / pitch.x;
  const rows = extent.y / pitch.y;
  for (const [axis, count] of [
    ["x", columns],
    ["y", rows],
  ] as const) {
    if (Math.abs(count - Math.round(count)) > 1e-9) {
      throw new Error(
        `lattice pitch ${axis}=${pitch[axis]} does not divide ${extent[axis]}`,
      );
    }
  }
  if (options.stagger && Math.round(rows) % 2 !== 0) {
    throw new Error(
      `lattice: a staggered lattice needs an even row count, not ${Math.round(rows)}`,
    );
  }
  return { columns: Math.round(columns), rows: Math.round(rows) };
}

interface RadialOptions {
  /** How many copies. */
  count: number;
  /** Degrees between them. 360 / count closes the ring; less makes a fan. */
  spread: number;
  /** One scale, or a cycle through several. */
  scale?: number | number[];
}

/**
 * A ring or a fan of one motif about a point.
 *
 * Written for Golden Lily, whose flowers were twenty four hand placed petals in
 * eight groups of three: the same three rotations and scales retyped with a new
 * origin, so a change to the flower meant twenty four edits and a recount. Eight
 * calls say the same thing, and the fact that a lily has three petals is then
 * stated once.
 */
function radial(
  motifs: MotifSet,
  shape: string,
  at: At,
  options: RadialOptions,
): string {
  const { count, spread, scale = 1 } = options;
  const scales = Array.isArray(scale) ? scale : [scale];
  const href = motifs.id(shape);
  const centre = at.r ?? 0;
  // Centred on the placement's own rotation, so a fan of three points where the
  // flower points and a ring of eight is unaffected by where it starts.
  const first = centre - (spread * (count - 1)) / 2;
  const parts: string[] = [];
  for (let step = 0; step < count; step += 1) {
    const angle = first + spread * step;
    parts.push(
      place(
        href,
        at.x,
        at.y,
        angle,
        (at.s ?? 1) * scales[step % scales.length]!,
      ),
    );
  }
  return parts.join("");
}

/** One harmonic of a wave. See the note on periodicity in the header. */
interface Harmonic {
  /** Cycles across the tile. An integer, or the wave does not meet itself. */
  cycles: number;
  amplitude: number;
  /** Degrees. */
  phase: number;
}

/**
 * A wave across the tile, as cubics.
 *
 * Emitted from the analytic slope at each sample rather than from the points
 * alone, so a dozen samples describe the curve as well as fifty points would:
 * the tangent is known everywhere, so each span is a Hermite segment and the
 * only error is in the curvature between samples.
 */
export function flow(
  size: number,
  harmonics: Harmonic[],
  samples = 24,
): string {
  for (const { cycles } of harmonics) {
    if (!Number.isInteger(cycles)) {
      throw new Error(`flow cycles ${cycles} is not periodic in the tile`);
    }
  }
  const at = (x: number): [number, number] => {
    let y = 0;
    let slope = 0;
    for (const { cycles, amplitude, phase } of harmonics) {
      const w = (2 * Math.PI * cycles) / size;
      const angle = w * x + (phase * Math.PI) / 180;
      y += amplitude * Math.sin(angle);
      slope += amplitude * w * Math.cos(angle);
    }
    return [y, slope];
  };

  const step = size / samples;
  const [y0] = at(0);
  let path = `M0 ${round(y0)}`;
  for (let index = 0; index < samples; index += 1) {
    const x0 = index * step;
    const x1 = x0 + step;
    const [ya, ma] = at(x0);
    const [yb, mb] = at(x1);
    path +=
      `C${round(x0 + step / 3)} ${round(ya + (ma * step) / 3)} ` +
      `${round(x1 - step / 3)} ${round(yb - (mb * step) / 3)} ` +
      `${round(x1)} ${round(yb)}`;
  }
  return path;
}

/**
 * Branches and their reflection in the tile's centre line.
 *
 * Branches rather than a body, because a stem is used twice: once to be drawn
 * and once to grow foliage along. Reflecting the drawn output would give a
 * mirrored stem carrying unmirrored leaves.
 *
 * The reflection reverses the winding, which matters to nothing here: `grow`
 * takes the tangent from the reflected curve, so the leaves lie along it either
 * way, and a leaf is not chiral.
 */
export function mirror(
  branches: Branch[],
  size: number,
  axis: "x" | "y",
): Branch[] {
  const flip = ([x, y]: Point): Point =>
    axis === "x" ? [size - x, y] : [x, size - y];
  return branches.map(
    (branch) => branch.map((cubic) => cubic.map(flip) as Cubic) as Branch,
  );
}

/**
 * The two edges of a band following a branch, broken where it passes under.
 *
 * This is how the plait draws over and under, and it is the whole reason that
 * pattern is possible at all: a transparent wallpaper has no ground colour to
 * hide behind, so the strand that goes under cannot be occluded by the one that
 * goes over. It is interrupted instead, which is what a scribe does with a pen.
 *
 * `spans` are the fractions of the branch's length where the band is visible,
 * so the gaps between them are the crossings it passes under.
 *
 * The width is one number and not a function of the arc. A width that varies
 * along the branch is what a tapering Morris stem needs, and the Morris stems
 * stayed stroked: measured, the taper moves nothing that the underfoliage plane
 * does not, and it changes every Morris silhouette at once. Generality nothing
 * calls is generality nobody has checked.
 */
export function ribbon(
  branch: Branch,
  width: number,
  spans: [number, number][] = [[0, 1]],
): string {
  const arc = measure(branch);
  const parts: string[] = [];

  for (const [from, to] of spans) {
    if (to - from < 1e-6) continue;
    const length = arc.length * (to - from);
    // A sample every 12px of arc. The only caller draws straight bands, where
    // one span would do; the rate is set for a curved strand rather than for
    // the one that ships, because getting it wrong there is a faceted edge and
    // there is nothing to warn whoever writes the next one.
    const steps = Math.max(1, Math.ceil(length / 12));
    const edges: [Point[], Point[]] = [[], []];
    for (let step = 0; step <= steps; step += 1) {
      const t = from + ((to - from) * step) / steps;
      const { x, y, angle } = arc.at(arc.length * t);
      const radians = (angle * Math.PI) / 180;
      const half = width / 2;
      const nx = -Math.sin(radians) * half;
      const ny = Math.cos(radians) * half;
      edges[0].push([x + nx, y + ny]);
      edges[1].push([x - nx, y - ny]);
    }
    for (const edge of edges) {
      parts.push(
        `M${round(edge[0]![0])} ${round(edge[0]![1])}` +
          edge
            .slice(1)
            .map(([x, y]) => `L${round(x)} ${round(y)}`)
            .join(""),
      );
    }
  }
  return parts.join("");
}

/**
 * A rotation about each of a set of centres, dying to nothing at `reach`.
 *
 * What a marbler's stylus does to a combed bath: the pigment is carried round
 * the point the stylus is drawn at, further round the closer it is, and not at
 * all beyond the stylus's pull. A rotation about a point maps every circle
 * about that point to itself, so the displaced lines shear but can never cross
 * each other; what varies is how close together they are pulled, which is the
 * ring of compression a real curl has around its eye.
 *
 * This is the first thing in this file that is a function of absolute position
 * rather than of a branch parameter, so the header's periodicity condition
 * binds it directly, and it is the reason for the guard. The field is a sum of
 * terms that are zero outside `reach`, and such a sum repeats with the tile
 * exactly when no two of those terms overlap. **Two centres closer than twice
 * the reach make it periodic nowhere**, and the failure is a discontinuity along
 * a line inside the tile rather than at its seam, so it is not the sort of thing
 * the nine offsets rescue.
 *
 * Both the guard and the displacement measure the offset between two points
 * **reduced into the tile**, rather than comparing against the eight
 * neighbouring copies. The two agree for a centre written inside the tile and
 * they do not for one written outside it: at nine offsets, centres at `[0, 0]`
 * and `[2 * size, 4]` measure a whole tile apart and are 4px apart, which is
 * the same lattice written differently and an accepted overlap. There is no
 * further arm that fixes that, because there is no bound on how far out a
 * centre may be written.
 */
export function swirl(
  centres: Point[],
  reach: number,
  turn: number,
  size: number,
): (point: Point) => Point {
  // The coordinates, not the caller's array and not its tuples. A guard that
  // checks an argument and then closes over it checks a snapshot and displaces
  // whatever the caller holds afterwards: pushing a centre past the returned
  // function moves the field with nothing verified, and so does writing to a
  // tuple already in the list. Copying the array alone fixes only the first,
  // which is why this copies the numbers out.
  const fixed: Point[] = centres.map(([x, y]) => [x, y]);
  refuseOverlap(fixed, reach, size);

  return ([x, y]) => {
    for (const centre of fixed) {
      const ox = nearest(x - centre[0], size);
      const oy = nearest(y - centre[1], size);
      const radius = Math.hypot(ox, oy);
      // At most one centre can reach a point, because the guard above made the
      // pulls disjoint. So the first one found is the only one.
      if (radius >= reach) continue;
      // Quadratic rather than linear, so the field's slope reaches zero at the
      // reach as well as its value. A linear falloff leaves a crease on the
      // circle where the pull stops.
      const fade = 1 - radius / reach;
      const angle = turn * fade * fade;
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);
      return [x + (ox * cos - oy * sin - ox), y + (ox * sin + oy * cos - oy)];
    }
    return [x, y];
  };
}

/** The offset to the nearest image, in one axis. Never more than half a tile. */
function nearest(value: number, size: number): number {
  const inside = ((value % size) + size) % size;
  return inside > size / 2 ? inside - size : inside;
}

/** Throws where two of `swirl`'s pulls, or one and its own image, overlap. */
function refuseOverlap(fixed: Point[], reach: number, size: number): void {
  for (const [index, centre] of fixed.entries()) {
    for (const [other, against] of fixed.entries()) {
      // A centre's own nearest image is one tile away, which is the check that
      // a single centre with too long a reach has to fail.
      const apart =
        index === other
          ? size
          : Math.hypot(
              nearest(centre[0] - against[0], size),
              nearest(centre[1] - against[1], size),
            );
      if (apart < 2 * reach) {
        throw new Error(
          `swirl centres ${round(apart)}px apart overlap at reach ${reach}`,
        );
      }
    }
  }
}

/**
 * A circular arc, as cubics.
 *
 * Not an `A` command. Everything downstream that reads these paths, the
 * coverage measure and the rasteriser the admission rule uses, understands
 * `M`, `L`, `C`, `Q` and `Z`, and a command none of them handles would be
 * measured as nothing at all and quietly report a lighter tile than ships.
 */
function arcPath(
  radius: number,
  fromDegrees: number,
  toDegrees: number,
): string {
  const total = ((toDegrees - fromDegrees) * Math.PI) / 180;
  const segments = Math.max(1, Math.ceil(Math.abs(total) / (Math.PI / 2)));
  const step = total / segments;
  // The control point offset that makes a cubic match a circular arc, exact at
  // the endpoints and within 0.02% of the radius in between for a quadrant.
  const k = (4 / 3) * Math.tan(step / 4) * radius;
  const start = (fromDegrees * Math.PI) / 180;
  const point = (angle: number): Point => [
    radius * Math.cos(angle),
    radius * Math.sin(angle),
  ];
  const [x0, y0] = point(start);
  let path = `M${round(x0)} ${round(y0)}`;
  for (let index = 0; index < segments; index += 1) {
    const a = start + step * index;
    const b = a + step;
    const [ax, ay] = point(a);
    const [bx, by] = point(b);
    path +=
      `C${round(ax - k * Math.sin(a))} ${round(ay + k * Math.cos(a))} ` +
      `${round(bx + k * Math.sin(b))} ${round(by - k * Math.cos(b))} ` +
      `${round(bx)} ${round(by)}`;
  }
  return path;
}

/** A star polygon outline: `points` outer vertices alternating with inner ones. */
function starPath(points: number, outer: number, inner: number): string {
  const vertices: Point[] = [];
  for (let index = 0; index < points * 2; index += 1) {
    const angle = (Math.PI * index) / points - Math.PI / 2;
    const radius = index % 2 === 0 ? outer : inner;
    vertices.push([radius * Math.cos(angle), radius * Math.sin(angle)]);
  }
  return (
    `M${round(vertices[0]![0])} ${round(vertices[0]![1])}` +
    vertices
      .slice(1)
      .map(([x, y]) => `L${round(x)} ${round(y)}`)
      .join("") +
    "Z"
  );
}

// ── Motifs ────────────────────────────────────────────────────────────────────
//
// Each is drawn around the origin and points along +x, so `grow` can rotate one
// onto any tangent without the shape's own geometry mattering.

/** The long pointed leaf of a willow: a lens, slightly recurved. */
const WILLOW_LEAF = "M0 0Q12 -6 25 -2Q12 5 0 0Z";

/** A broad leaf with a rounded tip, for the heavier designs. */
const ROUND_LEAF = "M0 0C6 -11 20 -11 27 0C20 11 6 11 0 0Z";

/** A serrated leaf: the same broad shape with the edge cut, as Morris drew it. */
const CUT_LEAF =
  "M0 0C5 -8 11 -12 17 -11C15 -7 16 -5 20 -5C18 -1 19 1 23 2C18 6 12 9 6 8C6 5 4 2 0 0Z";

/** An acanthus lobe: the curled, deeply cut leaf the whole style is built on. */
const ACANTHUS =
  "M0 0C10 -13 25 -16 37 -9C28 -5 21 3 15 13C11 21 5 24 0 21C5 13 5 7 0 0Z";

/** A tulip-shaped bloom, seen side on, as in Pimpernel. */
const BLOOM =
  "M0 0C1 -11 8 -19 18 -20C15 -14 14 -8 15 -2C19 -6 24 -7 28 -5C24 1 18 6 11 8C5 9 1 6 0 0Z";

/** A lily petal, longer and more recurved than the bloom. */
const PETAL = "M0 0C3 -14 14 -23 25 -20C17 -10 13 -1 11 10C6 8 2 4 0 0Z";

/** A strawberry, with its shoulders where the calyx sits. */
const BERRY = "M0 0C9 -8 18 -3 16 7C14 16 5 20 -2 16C-8 11 -7 5 0 0Z";

/** A small bud or seed head, for filling the gaps a repeat leaves. */
const BUD = "M0 0C3 -6 10 -6 14 0C10 6 3 6 0 0Z";

/** A broad rounded petal, for the five petalled wild rose Trellis is grown with. */
const ROSE_PETAL = "M0 0C4 -10 14 -14 22 -9C24 -5 24 5 22 9C14 14 4 10 0 0Z";

/**
 * A ray floret: the narrow petal a marigold has dozens of, and a jasmine five.
 *
 * One shape for both because it is one shape in the plants: what separates a
 * marigold's head from a jasmine's flower is how many are set round the centre
 * and how large, which is what `radial` states, not the outline of a petal.
 */
const RAY = "M0 0C7 -4 18 -4 26 0C18 4 7 4 0 0Z";

/**
 * The paired "tiger stripe" under Çintemani's three balls: two waves of a
 * wavy line, 44px across. Open, because it is stroked.
 */
const STRIPE =
  "M-22 0C-18.3 -5.3 -14.7 -5.3 -11 0C-7.3 5.3 -3.7 5.3 0 0" +
  "C3.7 -5.3 7.3 -5.3 11 0C14.7 5.3 18.3 5.3 22 0";

/**
 * A heraldic fleur de lys: a lanceolate centre petal, two side petals curling
 * out and back, a band across them and a three lobed foot.
 *
 * One outline rather than a subpath per part, because the measures read a
 * motif's subpaths even and odd: two parts that overlap would be drawn as a
 * hole where they meet. It is symmetric about the x axis, so nothing that
 * places it needs a mirror.
 */
const FLEUR =
  "M20 0C13 3 5 5 0 5C4 9 9 15 7 19C5 22 0 22 -3 18C-1 16 0 13 -1 10" +
  "L-2 9L-6 9C-9 11 -14 13 -16 11C-13 8 -10 6 -8 4C-12 4 -16 2 -18 0" +
  "C-16 -2 -12 -4 -8 -4C-10 -6 -13 -8 -16 -11C-14 -13 -9 -11 -6 -9" +
  "L-2 -9L-1 -10C0 -13 -1 -16 -3 -18C0 -22 5 -22 7 -19C9 -15 4 -9 0 -5" +
  "C5 -5 13 -3 20 0Z";

/**
 * Moser's heart, point along +x, faceted: straight edges where a drawn heart
 * would curve, which is the Secession's hand rather than a simplification.
 * 48px across and 43 long, about 1,290px2.
 */
const HEART =
  "M22 0L-4 24L-14 22L-21 15L-21 7L-13 0L-21 -7L-21 -15L-14 -22L-4 -24Z";

/**
 * The two arms that hold the heart, as one band: up from below its point and
 * out round both sides to a tip beside each lobe.
 *
 * One band and not two arms, for the same reason `FLEUR` is one outline, and
 * because `place` rotates and scales but cannot reflect: a symmetric motif
 * needs no mirror at all.
 */
const ARMS =
  "M-24 -28C-16 -34 -6 -35 6 -33C22 -30 32 -14 32 0C32 14 22 30 6 33" +
  "C-6 35 -16 34 -24 28C-14 29 -4 27 4 26C18 23 26 12 26 0" +
  "C26 -12 18 -23 4 -26C-4 -27 -14 -29 -24 -28Z";

/**
 * A plum petal: a round lobe on a short claw, so a plum and not a rose.
 *
 * Narrow enough that five at 72 degrees leave paper between neighbours and
 * round the centre: a prunus on cracked ice is read by its five separate
 * petals, and petals that overlap fill in to a disc at the tile's own scale.
 */
const PLUM_PETAL =
  "M3 0C4.5 -2.5 6 -4.5 9.5 -4.5C13 -4.5 15.5 -2.5 15.5 0" +
  "C15.5 2.5 13 4.5 9.5 4.5C6 4.5 4.5 2.5 3 0Z";
/** The stamens, as one dot in the paper ring the petals leave. */
const PLUM_HEART =
  "M-1.8 0C-1.8 -1 -1 -1.8 0 -1.8C1 -1.8 1.8 -1 1.8 0" +
  "C1.8 1 1 1.8 0 1.8C-1 1.8 -1.8 1 -1.8 0Z";

// ── The designs ───────────────────────────────────────────────────────────────

/** A serpentine climbing the full height of a tile, returning to its own x. */
function serpentine(x: number, size: number, sway: number): Branch {
  const quarter = size / 4;
  return [
    [
      [x, 0],
      [x + sway, quarter * 0.6],
      [x + sway, quarter * 1.4],
      [x, size / 2],
    ],
    [
      [x, size / 2],
      [x - sway, size / 2 + quarter * 0.6],
      [x - sway, size / 2 + quarter * 1.4],
      [x, size],
    ],
  ];
}

/** A twig leaving a stem, which is where most of the foliage actually hangs. */
function twig(from: Point, to: Point, bow: number): Branch {
  const [x0, y0] = from;
  const [x1, y1] = to;
  const midX = (x0 + x1) / 2;
  const midY = (y0 + y1) / 2;
  const dx = x1 - x0;
  const dy = y1 - y0;
  const length = Math.hypot(dx, dy) || 1;
  const normal: Point = [(-dy / length) * bow, (dx / length) * bow];
  return [
    [
      from,
      [x0 + dx * 0.25 + normal[0], y0 + dy * 0.25 + normal[1]],
      [midX + normal[0], midY + normal[1]],
      to,
    ],
  ];
}

const WILLOW_SIZE = 260;
const WILLOW_STEMS: Branch[] = [
  serpentine(30, WILLOW_SIZE, 22),
  serpentine(95, WILLOW_SIZE, -22),
  serpentine(160, WILLOW_SIZE, 22),
  serpentine(225, WILLOW_SIZE, -22),
];
const WILLOW_TWIGS: Branch[] = [
  twig([30, 40], [96, 12], 16),
  twig([95, 100], [30, 128], -16),
  twig([160, 40], [96, 68], 16),
  twig([225, 100], [162, 128], -16),
  twig([30, 170], [96, 142], 16),
  twig([95, 230], [30, 258], -16),
  twig([160, 170], [96, 198], 16),
  twig([225, 230], [162, 258], -16),
  twig([160, 220], [226, 192], 14),
  twig([95, 90], [160, 62], -14),
];

const ACANTHUS_SIZE = 300;
/** Two counter-scrolling waves crossing at the centre, the classic ogee. */
const ACANTHUS_STEMS: Branch[] = [
  [
    [
      [0, 150],
      [50, 90],
      [100, 90],
      [150, 150],
    ],
    [
      [150, 150],
      [200, 210],
      [250, 210],
      [300, 150],
    ],
  ],
  [
    [
      [150, 0],
      [90, 50],
      [90, 100],
      [150, 150],
    ],
    [
      [150, 150],
      [210, 200],
      [210, 250],
      [150, 300],
    ],
  ],
  [
    [
      [0, 0],
      [46, 34],
      [74, 22],
      [104, -18],
    ],
  ],
  [
    [
      [300, 300],
      [254, 266],
      [226, 278],
      [196, 318],
    ],
  ],
];
const ACANTHUS_TWIGS: Branch[] = [
  twig([150, 150], [232, 118], 26),
  twig([150, 150], [68, 182], 26),
  twig([0, 150], [46, 236], -22),
  twig([300, 150], [254, 64], -22),
  twig([150, 0], [232, 34], 20),
  twig([150, 300], [68, 266], 20),
];

const PIMPERNEL_SIZE = 280;
/** Half an ogee: one wave from corner to corner, bulging to the centre line. */
const PIMPERNEL_WAVE: Branch = [
  [
    [0, 0],
    [4, 78],
    [140, 62],
    [140, 140],
  ],
  [
    [140, 140],
    [140, 218],
    [4, 202],
    [0, 280],
  ],
];
/**
 * An ogee: two mirrored waves enclosing a pointed oval around each bloom.
 *
 * The second was the first retyped with every x subtracted from 280, which is
 * the same twelve control points written twice and a licence for the two halves
 * to drift apart under any edit. `mirror` states the symmetry instead, which is
 * the fact the design has.
 */
const PIMPERNEL_STEMS: Branch[] = [
  PIMPERNEL_WAVE,
  ...mirror([PIMPERNEL_WAVE], PIMPERNEL_SIZE, "x"),
];
const PIMPERNEL_TWIGS: Branch[] = [
  twig([140, 140], [88, 66], 22),
  twig([140, 140], [192, 214], 22),
  twig([0, 140], [62, 96], -20),
  twig([280, 140], [218, 184], -20),
  twig([70, 30], [140, 22], 18),
  twig([210, 250], [140, 258], 18),
];

const STRAWBERRY_SIZE = 300;
const STRAWBERRY_STEMS: Branch[] = [
  [
    [
      [0, 70],
      [54, 34],
      [96, 98],
      [150, 76],
    ],
    [
      [150, 76],
      [204, 54],
      [246, 118],
      [300, 82],
    ],
  ],
  [
    [
      [0, 220],
      [54, 184],
      [96, 248],
      [150, 226],
    ],
    [
      [150, 226],
      [204, 204],
      [246, 268],
      [300, 232],
    ],
  ],
  [
    [
      [75, 0],
      [64, 44],
      [106, 66],
      [102, 112],
    ],
    [
      [102, 112],
      [98, 158],
      [54, 180],
      [64, 224],
    ],
    [
      [64, 224],
      [74, 268],
      [44, 288],
      [38, 300],
    ],
  ],
];
/** The second climbing stem is the first one mirrored, so it is said once. */
STRAWBERRY_STEMS.push(...mirror([STRAWBERRY_STEMS[2]!], STRAWBERRY_SIZE, "x"));
const STRAWBERRY_TWIGS: Branch[] = [
  twig([102, 112], [164, 140], 18),
  twig([198, 112], [136, 140], -18),
  twig([64, 224], [22, 172], -18),
  twig([236, 224], [278, 172], 18),
  twig([150, 76], [150, 12], 20),
  twig([150, 226], [150, 290], 20),
];

const LILY_SIZE = 280;
const LILY_STEMS: Branch[] = [
  serpentine(70, LILY_SIZE, 32),
  serpentine(210, LILY_SIZE, -32),
];
/** Where a lily sits, and which way it faces. Three petals fan about that. */
const LILY_FLOWERS: At[] = [
  { x: 144, y: 18, r: 6 },
  { x: 136, y: 18, r: 174 },
  { x: -4, y: 86, r: 186 },
  { x: 284, y: 86, r: 6 },
  { x: 144, y: 158, r: 6 },
  { x: 136, y: 158, r: 174 },
  { x: -4, y: 226, r: 186 },
  { x: 284, y: 226, r: 6 },
];
const LILY_TWIGS: Branch[] = [
  twig([70, 36], [144, 18], 18),
  twig([70, 104], [-4, 86], -18),
  twig([70, 176], [144, 158], 18),
  twig([70, 244], [-4, 226], -18),
  twig([210, 36], [136, 18], -18),
  twig([210, 104], [284, 86], 18),
  twig([210, 176], [136, 158], -18),
  twig([210, 244], [284, 226], 18),
];

const TRELLIS_SIZE = 280;
/** Px between battens, and the width of the wood itself. */
const TRELLIS_BAY = 140;
const TRELLIS_BATTEN = 10;
/**
 * The two edges of a batten, stopped where another batten crosses in front.
 *
 * A trellis is half lapped, so at every crossing one piece of wood is in front
 * and the other stops at its edge. That break is the whole reason this is not
 * `stems`: a grid of strokes is a grid, and a grid of interrupted pairs is
 * joinery.
 *
 * The wood is drawn as its two edges rather than as one thick stroke because
 * the original draws it that way, and because a stroke wide enough to read as a
 * batten is a stroke wide enough to swallow the rose growing over it.
 */
function battenEdges(
  across: number,
  breaks: number[],
  vertical: boolean,
): string {
  const half = TRELLIS_BATTEN / 2;
  // Two px of daylight past the crossing batten's own edge, so the break reads
  // as a stop rather than as a butt joint. `PLAIT_MARGIN` is the same number
  // for the same reason.
  const gap = half + 2;
  const spans: [number, number][] = [];
  let cursor = 0;
  for (const at of breaks) {
    spans.push([cursor, at - gap]);
    cursor = at + gap;
  }
  spans.push([cursor, TRELLIS_SIZE]);
  return [across - half, across + half]
    .flatMap((edge) =>
      spans
        .filter(([from, to]) => to - from > 1e-6)
        .map(([from, to]) =>
          vertical
            ? `<path d="M${edge} ${from}L${edge} ${to}"/>`
            : `<path d="M${from} ${edge}L${to} ${edge}"/>`,
        ),
    )
    .join("");
}

/** Where the battens run. Two each way on the tile, so the bays are square. */
const TRELLIS_LINES = [TRELLIS_BAY / 2, TRELLIS_BAY + TRELLIS_BAY / 2];
const TRELLIS_FRAME =
  TRELLIS_LINES.map((at) => battenEdges(at, [], true)).join("") +
  TRELLIS_LINES.map((at) => battenEdges(at, TRELLIS_LINES, false)).join("");

/** The rose, climbing one bay and crossing into the next. */
const TRELLIS_ROSE: Branch[] = [
  [
    [
      [35, 0],
      [12, 46],
      [92, 92],
      [96, 140],
    ],
    [
      [96, 140],
      [100, 188],
      [16, 232],
      [35, 280],
    ],
  ],
];
/** The second rose is the first mirrored, so the design is written once. */
TRELLIS_ROSE.push(...mirror(TRELLIS_ROSE, TRELLIS_SIZE, "x"));
const TRELLIS_TWIGS: Branch[] = [
  twig([96, 140], [158, 112], 18),
  twig([184, 140], [122, 168], 18),
  twig([35, 0], [96, 32], -16),
  twig([245, 280], [184, 248], -16),
  twig([70, 62], [24, 96], 14),
  twig([210, 218], [256, 184], 14),
];
/** Where a rose sits. The one at the origin is drawn at all four corners. */
const TRELLIS_ROSES: At[] = [
  { x: 140, y: 140, r: 12, s: 0.76 },
  { x: 0, y: 0, r: 200, s: 0.68 },
  { x: 96, y: 140, r: 118, s: 0.55 },
  { x: 184, y: 140, r: 298, s: 0.55 },
  { x: 140, y: 0, r: 84, s: 0.6 },
];

const MARIGOLD_SIZE = 300;
/**
 * Half the turnover: one scroll from the foot of the tile to its head.
 *
 * A turnover is symmetric about a vertical line, and the whole point of stating
 * it as a mirror rather than as two scrolls is that a Marigold's two halves
 * cannot drift apart under an edit. Both ends sit on the centre line, so the
 * scroll continues into the copy above rather than stopping at the seam.
 *
 * **A turnover has two mirror axes and this had one.** The scroll used to bow
 * out only to x = 52, so with its mirror at x = 248 the tile carried one ogee
 * about the centre line and nothing at all at the edges: **68 columns of the
 * 300px tile were empty**, one contiguous run on the torus, and 77 columns sat
 * under a quarter of the tile mean. Every other tile of the sixteen then had no
 * empty column or row at all, bar Meander's and Curl's own 11px mark gaps, and
 * the next thinnest column anywhere is Strawberry's at 0.086 of mean.
 *
 * The repeat's second axis is the seam, so the waist belongs on it. The knot is
 * at x = 0 with both of its control points at x = -14, which makes the tangent
 * there vertical, so the scroll meets its own mirror at x = 300 smoothly rather
 * than in a corner, and the curve reaches x = -1.33, which is real ink across
 * the seam rather than ink that stops at it.
 *
 * **Neither admission number could see this, and one of them rewarded it.** The
 * blur is 3.46px against a 68px void, so the tint measure never resolves it, and
 * Marigold scored the highest tint contrast of the sixteen then shipped, 1.749,
 * partly *because* a large empty region raises the variance the measure is
 * built on; it reads 1.526 now. Peak coverage asks only that a mark somewhere
 * reaches full weight.
 *
 * There is a third measure now, `widestEmptyRun` in `rasterise.ts`, asserted at
 * zero for this family. What took a round to get right is that it has **no
 * derivable threshold in pixels**, the tempting one being wrong rather than
 * merely unproven: see that function. What is derivable is the scope.
 */
const MARIGOLD_SCROLL: Branch = [
  [
    [150, 300],
    [86, 276],
    [-14, 224],
    [0, 154],
  ],
  [
    [0, 154],
    [-14, 84],
    [86, 24],
    [150, 0],
  ],
];
/**
 * The link from each waist to the bloom at the centre of the ogee.
 *
 * **Mirroring it does not break it, it completes it.** This said the opposite
 * for a round: the two halves meet at the bloom and again at the seam waist, so
 * what is drawn is one continuous path right across the tile, exactly like
 * Strawberry's stems. There is nothing wrong with that, and there was something
 * wrong with the shape it had, which sagged 2px over 150px: measured on the
 * ground layer alone, the widest 8px row band it inked ran to **1.000 of the
 * tile's width**, the only layer of the sixteen then shipped to do that,
 * against 0.268 to 0.547 for every other Morris ground. A stroke that crosses
 * the tile at one height is a rule ruled across the paper, which is the one
 * thing a scrolling turnover is not.
 *
 * What fixes it is arching rather than breaking, because the link is what closes
 * the ogee and a scrolling stem is what the design is made of. At this arch,
 * about 66px deep, the widest band is **0.527**, inside the range the other
 * seven already occupy.
 *
 * The measure is worth knowing for the next repeat: not "is the path
 * continuous", which is normal and which Strawberry passes at 0.547, but "does
 * one layer ink a whole row band across". Trellis reads 0.986 and is the
 * deliberate exception, its battens being joinery that the half-lap breaks.
 */
const MARIGOLD_BAR: Branch = [
  [
    [0, 154],
    [40, 84],
    [114, 92],
    [150, 152],
  ],
];
const MARIGOLD_STEMS: Branch[] = [
  MARIGOLD_SCROLL,
  ...mirror([MARIGOLD_SCROLL], MARIGOLD_SIZE, "x"),
  MARIGOLD_BAR,
  ...mirror([MARIGOLD_BAR], MARIGOLD_SIZE, "x"),
];
/** Twigs off the scroll, at points taken from the curve rather than guessed. */
const MARIGOLD_TWIGS: Branch[] = [
  twig([32, 232], [104, 258], 18),
  twig([34, 71], [106, 45], 18),
  twig([0, 154], [70, 186], -20),
  twig([88, 272], [150, 246], -16),
];
MARIGOLD_TWIGS.push(...mirror(MARIGOLD_TWIGS, MARIGOLD_SIZE, "x"));
/**
 * Where the heads sit. Each is a ring of rays about one of these.
 *
 * The one at the waist is written once and drawn at both edges by the tiling,
 * which is the same thing the seam is: one point, not two.
 */
const MARIGOLD_HEADS: At[] = [
  { x: 150, y: 0, r: 0, s: 1.05 },
  { x: 150, y: 152, r: 18, s: 0.95 },
  { x: 0, y: 154, r: 96, s: 0.85 },
];

const JASMINE_SIZE = 280;
/**
 * The hawthorn behind, which is the ground of the original and not more leaves.
 *
 * Morris's Jasmine is two plants: a mass of small hawthorn foliage filling the
 * tile, and the jasmine trailing across it. That is what the underfoliage
 * weight exists for, and it is the reason this pattern carries four layers
 * where Pimpernel carries three.
 */
const JASMINE_HAWTHORN: Branch[] = [
  [
    [
      [36, 0],
      [8, 62],
      [70, 108],
      [44, 168],
    ],
    [
      [44, 168],
      [20, 224],
      [56, 250],
      [36, 280],
    ],
  ],
];
JASMINE_HAWTHORN.push(...mirror(JASMINE_HAWTHORN, JASMINE_SIZE, "x"));
/** One jasmine trail, crossing the tile and meeting its own copy at the seam. */
const JASMINE_TRAIL: Branch = [
  [
    [0, 56],
    [66, 106],
    [128, -6],
    [196, 44],
  ],
  [
    [196, 44],
    [238, 75],
    [258, 84],
    [280, 56],
  ],
];
/**
 * The second trail is the first turned over in y, not translated down it.
 *
 * A translation would put two identical trails on the tile, and `grow` phases
 * its lean and scale cycles from the branch's start point, so identical curves
 * a whole number of cycles apart come out close to identical. A reflection is a
 * different curve, and it is also what the design does.
 */
const JASMINE_TRAILS: Branch[] = [
  JASMINE_TRAIL,
  ...mirror([JASMINE_TRAIL], JASMINE_SIZE, "y"),
];
const JASMINE_TWIGS: Branch[] = [
  twig([66, 78], [116, 40], 14),
  twig([196, 44], [244, 84], 14),
  twig([66, 202], [116, 240], -14),
  twig([196, 236], [244, 196], -14),
  twig([44, 168], [96, 148], 12),
  twig([236, 112], [184, 132], 12),
];
/** Where a jasmine flower opens. Five rays about each. */
const JASMINE_FLOWERS: At[] = [
  { x: 30, y: 78, r: 30, s: 0.62 },
  { x: 128, y: 22, r: 128, s: 0.7 },
  { x: 232, y: 66, r: 250, s: 0.62 },
  { x: 30, y: 202, r: 330, s: 0.62 },
  { x: 128, y: 258, r: 232, s: 0.7 },
  { x: 232, y: 214, r: 110, s: 0.62 },
  { x: 116, y: 40, r: 20, s: 0.5 },
  { x: 116, y: 240, r: 340, s: 0.5 },
];

// ── The decorated papers ──────────────────────────────────────────────────────
//
// Everything below is set out on a lattice rather than grown along a curve, and
// every one of them is periodic in the tile by construction rather than by
// being kept clear of the edges. See the header on what that condition is.

const NONPAREIL_SIZE = 240;
/** Px between combed lines. The admission rule's floor is 12. */
const NONPAREIL_PITCH = 15;
/**
 * One combed line, drawn once and placed sixteen times.
 *
 * Every line in a nonpareil is the same waveform: the comb is drawn through the
 * whole bath in one pass, so what separates one line from the next is where it
 * starts, not what shape it is. Placing one motif at sixteen offsets says that,
 * and it is also what keeps the tile at a few hundred bytes instead of ten
 * thousand.
 *
 * Three harmonics, every one of them a whole number of cycles across the tile,
 * so the wave meets itself at the seam. One slow sway, one ripple and one
 * tremor, and 6 against 13 is deliberately not a multiple of anything: a single
 * frequency reads as corrugated iron and two in ratio read as a braid.
 */
const NONPAREIL_WAVE = flow(NONPAREIL_SIZE, [
  { cycles: 1, amplitude: 4.4, phase: 0 },
  { cycles: 6, amplitude: 3.1, phase: 90 },
  { cycles: 13, amplitude: 1.1, phase: 200 },
]);

/**
 * The comb line at `index`.
 *
 * Every line is the same wave at the same phase, which is not a simplification:
 * a comb is drawn through the bath in one pass, so the lines are parallel
 * because they were made by teeth on one bar.
 *
 * Shifting each line a little along its own length was tried and is wrong twice
 * over. Seamlessness forces the shift to be a multiple of the pitch, which
 * makes every line's crest land on a 45 degree line through its neighbour's,
 * and the eye reads that alignment as a hard diagonal ruled across the paper.
 * And any phase difference between neighbours makes the gap between them vary:
 * at this amplitude a quarter period offset takes two lines 15px apart to 2.3px
 * apart at the worst crossing, which is under the admission rule's floor and
 * looks like a printing fault.
 */
function nonpareilLine(motifs: MotifSet, index: number): string {
  return place(motifs.id(NONPAREIL_WAVE), 0, index * NONPAREIL_PITCH, 0, 1);
}

const SEIGAIHA_SIZE = 240;
/**
 * A fan of three arcs, split across two weights.
 *
 * Three rather than four, and 14px apart rather than 8. A fan of fine
 * concentric arcs is the exact shape the admission rule exists to refuse: it
 * has a strong motif and no resolvable structure, so it reads as a grey tint
 * with a texture you can only see by leaning in.
 *
 * The outer arc carries the wave and is drawn stronger; the two inside it are
 * the ground. That is the same three-weight reasoning the Morris repeats use,
 * and it is what stops eighteen identical fans reading as corrugation.
 */
const SEIGAIHA_CREST = arcPath(48, 180, 360);
const SEIGAIHA_INNER = [34, 20].map((r) => arcPath(r, 180, 360)).join("");
/**
 * Where the fans sit.
 *
 * A crest is 96px across on an 80px pitch, so each fan overlaps the one beside
 * it by 16px. That overlap is the pattern: without it the crests are a row of
 * arches, and with it they are scales.
 */
const SEIGAIHA_PITCH = { x: 80, y: 40 };

const ASANOHA_SIZE = 420;
/** Hexagons across the tile. Seven puts the hemp leaf's triangles at 34.6px. */
const ASANOHA_COLUMNS = 7;
const ASANOHA_RADIUS = ASANOHA_SIZE / (ASANOHA_COLUMNS * Math.sqrt(3));
/**
 * Rows of hexagons per tile.
 *
 * Two conditions, and the second was learned the hard way. The count that would
 * make the hexagons regular is 8.083 at seven columns, and it is irrational for
 * every column count, so it is rounded and the difference is taken out in the
 * squash below. And it **must be even**, because the honeycomb offsets every
 * other row: at seven rows the last row and the first are both unstaggered, and
 * they meet across the seam in a band of broken lattice on every repeat.
 *
 * That shipped, briefly, at six columns and seven rows: a 60px band on a 420px
 * tile, 14% of the page. `lattice` now refuses a staggered odd count rather
 * than leaving the condition to be remembered here.
 */
const ASANOHA_ROWS = 8;
/**
 * The squash that makes a hexagonal lattice fit a square tile.
 *
 * A honeycomb of regular hexagons repeats at `R * sqrt(3)` across and `1.5 * R`
 * down, and the ratio of those two is `2 / sqrt(3)`, which is irrational: no
 * whole number of rows ever lands exactly on a whole number of columns, so a
 * hexagonal pattern in a square tile is seamless at no size at all.
 *
 * So the lattice is built regular and then stretched by the amount it misses
 * by. At seven columns and eight rows that is 1.04%, which is one part in a
 * hundred of a hexagon's height and is not a thing anybody can see, while the
 * seam it removes is a thing anybody can see. Thirteen columns to fifteen rows
 * would miss by 0.073%, fourteen times less, and puts the triangles at 18.7px
 * on this tile, close enough to the admission rule's floor that the pattern
 * stops being a hemp leaf and becomes a mesh. Fifteen is also odd, which the
 * row count may not be.
 */
const ASANOHA_SQUASH = ASANOHA_SIZE / ASANOHA_ROWS / (1.5 * ASANOHA_RADIUS);

/** A hexagon's six vertices, pointy top, at the given radius. */
function hexagon(radius: number): Point[] {
  return [0, 1, 2, 3, 4, 5].map((index): Point => {
    const angle = ((-90 + 60 * index) * Math.PI) / 180;
    return [radius * Math.cos(angle), radius * Math.sin(angle)];
  });
}

/**
 * The honeycomb, and the hemp leaf inside it.
 *
 * `ASANOHA_CELL` is half a hexagon's edges. Half, because every edge of a
 * honeycomb belongs to two hexagons, and drawing all six would lay every edge
 * down twice: invisible in the tile, and double the bytes and double the
 * measured ink, so the pattern would be tuned to a weight it does not have.
 * Three consecutive edges per hexagon covers each edge exactly once.
 *
 * `ASANOHA_LEAF` is the six spokes from the centre to the vertices, which is
 * what makes this asanoha rather than a honeycomb: where three hexagons meet,
 * their spokes and edges form the six pointed star the pattern is named for.
 */
const ASANOHA_VERTICES = hexagon(ASANOHA_RADIUS);

function segment(a: Point, b: Point): string {
  return `M${round(a[0])} ${round(a[1])}L${round(b[0])} ${round(b[1])}`;
}

const ASANOHA_CELL = [0, 1, 2]
  .map((index) =>
    segment(ASANOHA_VERTICES[index]!, ASANOHA_VERTICES[index + 1]!),
  )
  .join("");

const ASANOHA_LEAF = ASANOHA_VERTICES.map((vertex) =>
  segment([0, 0], vertex),
).join("");

const PLAIT_SIZE = 240;
/** Perpendicular distance between the centrelines of two neighbouring bands. */
const PLAIT_PITCH = 60;
/** The band's own width. The break at a crossing is this plus two margins. */
const PLAIT_WIDTH = 14;
const PLAIT_MARGIN = 3;

/**
 * One strand of the plait: a straight band across the tile at 45 degrees.
 *
 * `rise` is +1 for the family running down to the right and -1 for the other.
 * `offset` picks which of the family it is, and only its value modulo the tile
 * matters: the seven offsets a family contributes are four distinct lines, and
 * three of those enter the tile twice, once at each end of a diagonal. The nine
 * offsets rejoin the halves, which is why nothing here has to know that a
 * strand runs off one corner and back in at the other.
 */
function plaitBand(rise: 1 | -1, offset: number): Branch {
  const size = PLAIT_SIZE;
  // Where the line y = rise * x + offset enters and leaves the tile. Two
  // candidates always survive, because a straight line crosses a square's
  // boundary exactly twice unless it misses it, and no offset here misses.
  const at = (x: number): Point => [x, rise * x + offset];
  const inside = (y: number) => y >= -1e-9 && y <= size + 1e-9;
  const candidates: Point[] = [];
  for (const x of [0, size]) if (inside(at(x)[1])) candidates.push(at(x));
  for (const y of [0, size]) {
    const x = (y - offset) / rise;
    if (x > 1e-9 && x < size - 1e-9) candidates.push([x, y]);
  }
  const [start, end] = candidates.sort((a, b) => a[0] - b[0]) as [Point, Point];
  const lerp = (t: number): Point => [
    start[0] + (end[0] - start[0]) * t,
    start[1] + (end[1] - start[1]) * t,
  ];
  return [[start, lerp(1 / 3), lerp(2 / 3), end]];
}

/**
 * The stretches of a band that are drawn, which is everywhere it is not under.
 *
 * Over and under alternate along every strand, which is what makes this a plait
 * rather than a grid: the parity of the two band indices decides, and because
 * both indices step by one per neighbour, following either strand flips it at
 * every crossing.
 *
 * The parity survives the tile edge. A strand leaving the top right is the same
 * strand entering the bottom left, and its index there differs by four, so the
 * two halves agree about which one goes over.
 */
function plaitSpans(rise: 1 | -1, offset: number): [number, number][] {
  const branch = plaitBand(rise, offset);
  const length = measure(branch).length;
  const [[start, , , end]] = branch as [Cubic];
  const index = Math.round(offset / PLAIT_PITCH);
  const gaps: [number, number][] = [];
  // Crossings are where the other family's lines are, which is every PITCH / 2
  // in x, so the parity to compare against is that line's own index.
  for (
    let other = Math.ceil((-2 * PLAIT_SIZE) / PLAIT_PITCH);
    other <= (3 * PLAIT_SIZE) / PLAIT_PITCH;
    other += 1
  ) {
    const crossing = (other * PLAIT_PITCH - offset) / (2 * rise);
    const t = (crossing - start[0]) / (end[0] - start[0]);
    if (t < -0.2 || t > 1.2) continue;
    // One of the two strands at a crossing goes under and the other over, so
    // the two families read the same parity and take opposite answers from it.
    if ((index + other) % 2 === (rise === 1 ? 0 : 1)) continue;
    const half = (PLAIT_WIDTH / 2 + PLAIT_MARGIN) / length;
    gaps.push([t - half, t + half]);
  }

  return spansBetween(gaps);
}

/**
 * What is left of the band's 0 to 1 once `gaps` are taken out, overlapping
 * gaps merged and slivers dropped.
 */
function spansBetween(gaps: [number, number][]): [number, number][] {
  gaps.sort((a, b) => a[0] - b[0]);
  const spans: [number, number][] = [];
  let cursor = 0;
  for (const [from, to] of gaps) {
    if (from > cursor) spans.push([cursor, Math.min(from, 1)]);
    cursor = Math.max(cursor, to);
  }
  if (cursor < 1) spans.push([cursor, 1]);
  return spans.filter(([from, to]) => to - from > 1e-6);
}

/**
 * Where each family's strands sit.
 *
 * The two families are the same set of lines reflected, so one list serves
 * both: reflecting `y = x + c` in the tile's vertical centre gives
 * `y = -x + (size + c)`, which is why the second family reads the same offsets
 * a tile further along.
 */
const PLAIT_OFFSETS = [-180, -120, -60, 0, 60, 120, 180];

function plaitOffset(rise: 1 | -1, offset: number): number {
  return rise === 1 ? offset : offset + PLAIT_SIZE;
}

/** A lozenge, the filler an Insular scribe puts in the openings of a plait. */
const PLAIT_LOZENGE = "M0 -6L9 0L0 6L-9 0Z";

const KHATAM_SIZE = 240;
/** Star centres, and the setting-out grid, are on this pitch. */
const KHATAM_PITCH = 80;
/**
 * The eight point star, flat and not woven.
 *
 * Flat is a decision and not a deferral. Weaving it would mean breaking the
 * outline at every crossing, which is the plait's trick done twice in one set
 * of ten, and it would put the pattern's defining feature back at the scale
 * that the admission rule refuses.
 *
 * Not girih either, which names the five tile quasi-periodic system and has no
 * square repeat at all. This is periodic, so calling it girih would be wrong in
 * the one way a reader who knows the field notices immediately.
 *
 * The inner radius is 0.5 of the outer rather than the 0.414 a strict {8/3}
 * star polygon has: at 0.414 the points are needles, and a needle is the shape
 * the admission rule is least kind to. The outer radius is 34 against a pitch of
 * 80, so neighbouring stars stop 12px short of each other. At 40 they touched,
 * and eight point stars that touch read as one lobed rosette rather than as a
 * field of stars, which is the first thing a rendering showed.
 */
const KHATAM_STAR = starPath(8, 34, 17);
/** The cross between four stars, filling the opening their points leave. */
const KHATAM_CROSS = starPath(4, 20, 8);

const SHIPPO_SIZE = 240;
/**
 * The one radius that makes circles link rather than merely overlap.
 *
 * Shippo is a single circle repeated on a square lattice, and the radius is the
 * half diagonal of that lattice, `pitch / sqrt(2)`. Every circle then passes
 * through the four **cell centres** around its own, which is where four circles
 * meet: the two edge neighbours cross there at a right angle, their radii to
 * that point being perpendicular, and the two diagonal neighbours are exactly
 * tangent to each other there, being `2 * radius` apart. That single point,
 * carrying two crossings and a tangency, is what makes the field read as linked
 * rather than as a heap of rings, and at any other radius it does not exist.
 *
 * **Not through the neighbours' own centres**, which this said at first and
 * which is a different construction: an edge neighbour's centre is `pitch` away
 * and the circle passes 17.6px clear of it. The `SHIPPO_EYE` note below is that
 * same clearance seen from the other side, and the two contradicted each other
 * for a round.
 */
const SHIPPO_PITCH = 60;
const SHIPPO_RADIUS = SHIPPO_PITCH / Math.SQRT2;
const SHIPPO_RING = arcPath(SHIPPO_RADIUS, 0, 360);
/**
 * The small ring at each circle's own centre.
 *
 * It sits inside the four petal opening the neighbouring arcs cut there, which
 * is where chiyogami puts a dot or a floret. It is also what gives the pattern
 * a second plane: sixteen identical circles are one weight, and one weight
 * reads as a wire fence rather than as a paper.
 *
 * 9px because the nearest arc to a centre is the edge neighbour's, which passes
 * `pitch - radius` away, or 17.6px. That leaves 8.6px of ground between the two
 * and the eye stays an eye rather than joining the field.
 */
const SHIPPO_EYE = arcPath(9, 0, 360);

/**
 * A Greek fret, laid as a field rather than as a border.
 *
 * `MEANDER_STEP` is the whole design: every parallel run in it is one step
 * apart, so the step is the pattern's mark pitch and the admission rule's 12px
 * floor is what sets it. At 15 the fret measures well clear; at 12 it would sit
 * on the floor itself, which is the value a grating measures 0.196 at.
 *
 * The cell is four steps wide and five tall, and the fifth step is not spare
 * space. The spiral occupies four and the rail closes it, so without the fifth
 * a rail would land exactly on the next row's top run and the two would be
 * drawn one on top of the other: invisible in a diff, and a row of doubled ink
 * on every repeat.
 */
const MEANDER_SIZE = 300;
const MEANDER_STEP = 15;
const MEANDER_CELL = { x: 4 * MEANDER_STEP, y: 5 * MEANDER_STEP };
/**
 * The key itself: a rectangular spiral hanging off the rail below it.
 *
 * Its corners are in **steps**, not pixels, because every one of them is on the
 * step grid and stating them any other way invites one that is not. A run of
 * this shape is one step from its neighbour everywhere, which is the whole
 * reason the step is the admission rule's business.
 *
 * Drawn as one polyline rather than as a closed shape, because a fret is a line
 * that turns rather than an outline that is filled. It runs up from the rail,
 * along the top, and inward through three turns, which is the single meander;
 * the double meander interlocks two of these and would halve the step to reach
 * the same ink, which the floor forbids at this size.
 */
const MEANDER_TURNS: Point[] = [
  [0, 4],
  [0, 0],
  [3, 0],
  [3, 3],
  [1, 3],
  [1, 1],
  [2, 1],
];
const MEANDER_KEY =
  `M0 ${4 * MEANDER_STEP}` +
  MEANDER_TURNS.slice(1)
    .map(([x, y]) => `L${x * MEANDER_STEP} ${y * MEANDER_STEP}`)
    .join("");

const CURL_SIZE = 240;
/** Px between combed lines, as in Nonpareil: the comb comes first. */
const CURL_LINE_PITCH = 15;
/**
 * Where the stylus was drawn, and how far each turn of it reached.
 *
 * A curl marble is a nonpareil that has been worked a second time: the marbler
 * draws a stylus in a small circle through the combed bath and the lines are
 * carried round with it. So the pattern here is the comb, displaced, rather
 * than a set of spirals drawn on top of one.
 *
 * `CURL_REACH` is half the closest distance between two centres and no more,
 * which is the periodicity condition of the header applied to a displacement
 * field: the field is a sum of terms that vanish outside `reach`, so it repeats
 * with the lattice exactly when no two of those terms overlap. `swirl` refuses
 * centres that are closer, rather than leaving it to be remembered here.
 */
const CURL_REACH = 38;
/** Radians of rotation at a centre, falling to nothing at the reach. */
const CURL_TURN = 5;
/**
 * The glide the curl lattice is built on, and what makes eight shapes serve
 * sixteen lines.
 *
 * The second row of curls is the first translated by this, and the second row
 * translated by it again lands back on the first a tile down. So the whole set
 * of centres is invariant under it, and so is the field they displace: a comb
 * line `CURL_ROW` down the tile is the line above it translated by the same
 * amount, rather than a new shape.
 *
 * The alternative was an unstaggered lattice, which has the same saving as a
 * plain translation and reads as a grid of curls rather than as a sheet
 * somebody worked across. It was the first arrangement here, and it was drawn
 * with the stagger and the plain translation both, which is neither: the lines
 * in the lower half showed curls where the field has none. The glide is what
 * makes the stagger and the saving the same fact.
 */
const CURL_GLIDE: Point = [40, 120];
const CURL_ROW = CURL_GLIDE[1];
const CURL_CENTRES: Point[] = [0, 80, 160].flatMap((x): Point[] => [
  [x, 0],
  [x + CURL_GLIDE[0], CURL_GLIDE[1]],
]);
/**
 * A combed line, carried round every curl it passes.
 *
 * Sampled every 4px rather than emitted as cubics, because the displacement has
 * no closed form tangent and a Hermite fit to it would be guessing at the
 * curvature exactly where the curvature is the pattern. 4px is what the
 * rasteriser's own sampling resolves and it costs about 60 points a line.
 *
 * Periodic for free in both axes. In x because the field is, so the point at
 * `size` is the point at 0 displaced by the same rotation and translated one
 * tile; in y because a line whose y is a multiple of the lattice's own y pitch
 * away from another sees an identical field, which is why eight shapes serve
 * sixteen lines.
 */
function curlLine(warp: (point: Point) => Point, y: number): string {
  const points: string[] = [];
  for (let x = 0; x <= CURL_SIZE; x += 4) {
    const [px, py] = warp([x, y]);
    points.push(`${round(px)} ${round(py)}`);
  }
  return (
    `M${points[0]}` +
    points
      .slice(1)
      .map((p) => `L${p}`)
      .join("")
  );
}

const CINTEMANI_SIZE = 240;
/**
 * Powdered rather than grown: one unit on open ground, staggered so the rows
 * interlock. Every other tile in the set is an all over field, and this is the
 * one whose ground is meant to show.
 */
const CINTEMANI_PITCH = { x: 80, y: 60 };
/**
 * The three balls, at the corners of an equilateral triangle of side 24,
 * apex up, lifted 8px so the stripes beneath them fit the cell.
 */
const CINTEMANI_BALLS: Point[] = [0, 1, 2].map((index): Point => {
  const angle = ((-90 + 120 * index) * Math.PI) / 180;
  const radius = 24 / Math.sqrt(3);
  return [radius * Math.cos(angle), radius * Math.sin(angle) - 8];
});
/** How far below the unit's centre each of the two stripes runs. */
const CINTEMANI_STRIPES = [18, 27];
/**
 * A ring and a smaller disc set off centre inside it, which is the crescent
 * and pearl the velvets draw. The radii must differ: at one radius the two
 * would intern as one shape drawn at two weights, legal and misleading.
 */
const CINTEMANI_RING = arcPath(9.5, 0, 360);
const CINTEMANI_PEARL = arcPath(5, 0, 360) + "Z";
const CINTEMANI_PEARL_SHIFT = 2;

/** One unit drawn at every staggered Çintemani cell. */
function cintemaniField(unit: (x: number, y: number) => string): string {
  return lattice(CINTEMANI_SIZE, CINTEMANI_PITCH, ({ x, y }) => unit(x, y), {
    stagger: true,
  });
}

const FLEUR_SIZE = 240;
const FLEUR_PITCH = 60;
/**
 * Pugin's lattice: where the stems cross, and the lozenges between them.
 *
 * A crossing is every point of the 60px grid whose two indices sum even, and a
 * lozenge centre every one that sums odd, which on a 240 tile is eight of each.
 */
const FLEUR_GRID = [0, 1, 2, 3].flatMap((i) =>
  [0, 1, 2, 3].map((j): [Point, boolean] => [
    [i * FLEUR_PITCH, j * FLEUR_PITCH],
    (i + j) % 2 === 0,
  ]),
);
const FLEUR_CROSSINGS = FLEUR_GRID.filter(([, even]) => even).map(([at]) => at);
const FLEUR_LOZENGES = FLEUR_GRID.filter(([, even]) => !even).map(([at]) => at);

/**
 * A stem from one crossing to the next, bowed one way and then the other so it
 * is a shallow ogee rather than a ruled line: Pugin's 1848 Westminster paper
 * carries its fleurs between ogee stems.
 */
function ogee(from: Point, to: Point, bow: number): Branch {
  const [x0, y0] = from;
  const dx = to[0] - x0;
  const dy = to[1] - y0;
  const length = Math.hypot(dx, dy);
  const nx = (-dy / length) * bow;
  const ny = (dx / length) * bow;
  return [
    [
      from,
      [x0 + dx / 3 + nx, y0 + dy / 3 + ny],
      [x0 + (2 * dx) / 3 - nx, y0 + (2 * dy) / 3 - ny],
      to,
    ],
  ];
}

/**
 * Two stems out of every crossing, down right and up right. Each crossing's
 * other two are its neighbours' first two, so the sixteen edges are each
 * written once. Every stem runs at 45 degrees, so none can lie under a line
 * of text as a rule.
 */
const FLEUR_STEMS: Branch[] = FLEUR_CROSSINGS.flatMap(([x, y]) => [
  ogee([x, y], [x + FLEUR_PITCH, y + FLEUR_PITCH], 7),
  ogee([x, y], [x + FLEUR_PITCH, y - FLEUR_PITCH], 7),
]);

const STERNBLUME_SIZE = 240;
/** The hearts, in a half drop: two to a row, the second row shifted half. */
const STERNBLUME_PITCH = { x: 120, y: 120 };

/** One unit drawn at every Sternblume cell, in the half drop. */
function sternblumeField(unit: (x: number, y: number) => string): string {
  return lattice(STERNBLUME_SIZE, STERNBLUME_PITCH, ({ x, y }) => unit(x, y), {
    stagger: true,
  });
}

/**
 * The six pointed star of the name, in the gap beside each heart.
 *
 * Isolated rather than joined into the plate's triangle lattice, which would
 * be Asanoha's mesh a second time.
 */
const STERNBLUME_STAR = starPath(6, 18, 10.4);
/** A hexagon ring in the gap below each heart. */
const STERNBLUME_HEXAGON =
  "M" +
  hexagon(10)
    .map(([x, y]) => `${round(x)} ${round(y)}`)
    .join("L") +
  "Z";

const ICE_SIZE = 240;

/** One straight crack, from end to end. */
export type Crack = [Point, Point];

/**
 * The cracks that divide the ground into its large plates: an irregular net of
 * twelve, meeting three at a time.
 *
 * A crack that crosses the seam is written once, with one end outside the
 * tile, and the nine offsets draw its other half.
 */
const ICE_PRIMARY: Crack[] = [
  [
    [-8, 28],
    [6, 92],
  ],
  [
    [128, 14],
    [112, 104],
  ],
  [
    [70, 132],
    [52, 226],
  ],
  [
    [170, 150],
    [186, 212],
  ],
  [
    [52, -14],
    [128, 14],
  ],
  [
    [112, 104],
    [70, 132],
  ],
  [
    [70, 132],
    [6, 92],
  ],
  [
    [-8, 28],
    [52, -14],
  ],
  [
    [186, -28],
    [232, 28],
  ],
  [
    [246, 92],
    [170, 150],
  ],
  [
    [170, 150],
    [112, 104],
  ],
  [
    [128, 14],
    [186, -28],
  ],
];

/**
 * The finer cracks inside each plate: three from a point and one across a
 * corner, which splits a plate into four cells. A secondary crack ends on a
 * primary and never crosses one, which is what makes the two read as a
 * hierarchy rather than as one net.
 */
const ICE_SECONDARY: Crack[] = [
  [
    [62, 64],
    [28, 2.8],
  ],
  [
    [62, 64],
    [90, 0],
  ],
  [
    [62, 64],
    [54, 122],
  ],
  [
    [120, 59],
    [80.5, 125],
  ],
  [
    [172, 70],
    [157, -7],
  ],
  [
    [172, 70],
    [220.5, 14],
  ],
  [
    [172, 70],
    [155.5, 138.5],
  ],
  [
    [236.2, 47.2],
    [208, 121],
  ],
  [
    [-4, 176],
    [31.6, 108],
  ],
  [
    [-4, 176],
    [-20.6, 112.3],
  ],
  [
    [-4, 176],
    [7, 257.5],
  ],
  [
    [-62, 181],
    [-31, 240],
  ],
  [
    [124, 176],
    [126.5, 115.5],
  ],
  [
    [124, 176],
    [71, 233],
  ],
  [
    [124, 176],
    [151.2, 237.2],
  ],
  [
    [97.3, 113.8],
    [61, 179],
  ],
];

/** The plum blossoms, inside the cells and now and then over a crack. */
const ICE_BLOSSOMS: At[] = [
  { x: 60, y: 24, r: 0, s: 1.35 },
  { x: 22, y: 64, r: 30, s: 1.15 },
  { x: 98, y: 80, r: 50, s: 1.35 },
  { x: 196, y: 40, r: 10, s: 1.15 },
  { x: 150, y: 92, r: 40, s: 1.35 },
  { x: 10, y: 210, r: 20, s: 1.35 },
  { x: 132, y: 206, r: 60, s: 1.15 },
  { x: 210, y: 170, r: 5, s: 1.35 },
];

/** How near a crack an end must land to be on it, in px. */
const ICE_REACH = 0.5;
/** No crack lies nearer horizontal than this, so none reads as a rule. */
const ICE_LEVEL = Math.sin((15 * Math.PI) / 180);
/** Itself and its eight neighbours, as offsets. */
const ICE_SHIFTS: Point[] = [-1, 0, 1].flatMap((column) =>
  [-1, 0, 1].map((row): Point => [column * ICE_SIZE, row * ICE_SIZE]),
);

/**
 * Refuses a crack network that is not ice, at module load.
 *
 * Three rules, each one a defect a hand edit to the data makes silently: an
 * end that stops in mid air, which ice never does; a crack within 15 degrees
 * of horizontal, which reads as a rule under a line of text; and a secondary
 * crack crossing a primary, which flattens the hierarchy. All three are
 * measured on the torus, against every crack's nine copies.
 *
 * What it does not check is the size of the cells, 30 to 90px across, which
 * needs the faces of the net rather than its edges. That was measured when the
 * data was written.
 */
export function refuseLooseIce(primary: Crack[], secondary: Crack[]): void {
  const all = [...primary, ...secondary];
  for (const crack of all) {
    const [[x0, y0], [x1, y1]] = crack;
    if (Math.abs(y1 - y0) < Math.hypot(x1 - x0, y1 - y0) * ICE_LEVEL) {
      throw new Error(`ice crack from ${x0},${y0} lies too near level`);
    }
    for (const end of crack) refuseLooseEnd(end, crack, all);
  }
  for (const crack of secondary) {
    for (const against of primary) refuseCrossing(crack, against);
  }
}

/** Throws unless `end` lies on some crack other than `own`. */
function refuseLooseEnd(end: Point, own: Crack, all: Crack[]): void {
  const on = all.some((crack) =>
    ICE_SHIFTS.some(
      ([dx, dy]) =>
        (crack !== own || dx !== 0 || dy !== 0) &&
        distanceToCrack(end, crack, dx, dy) < ICE_REACH,
    ),
  );
  if (!on) throw new Error(`ice crack ends in mid air at ${end[0]},${end[1]}`);
}

/** Throws where `crack` crosses any copy of `against`, rather than ending on it. */
function refuseCrossing(crack: Crack, against: Crack): void {
  for (const [dx, dy] of ICE_SHIFTS) {
    const moved: Crack = [
      [against[0][0] + dx, against[0][1] + dy],
      [against[1][0] + dx, against[1][1] + dy],
    ];
    if (straddles(crack, moved) && straddles(moved, crack)) {
      throw new Error(`ice crack from ${crack[0][0]},${crack[0][1]} crosses`);
    }
  }
}

/**
 * Whether the two ends of `crack` lie on opposite sides of the line through
 * `line`, each by more than `ICE_REACH`. An end on the line is a junction,
 * not a crossing.
 */
function straddles(crack: Crack, line: Crack): boolean {
  const [[ax, ay], [bx, by]] = line;
  const length = Math.hypot(bx - ax, by - ay);
  const side = ([x, y]: Point) =>
    ((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / length;
  const first = side(crack[0]);
  const second = side(crack[1]);
  return (
    Math.min(Math.abs(first), Math.abs(second)) > ICE_REACH &&
    first * second < 0
  );
}

/** Distance from `point` to `crack` moved by `dx`, `dy`. */
function distanceToCrack(
  point: Point,
  crack: Crack,
  dx: number,
  dy: number,
): number {
  const [[ax, ay], [bx, by]] = crack;
  const [x0, y0] = [ax + dx, ay + dy];
  const [ex, ey] = [bx - ax, by - ay];
  const along =
    ((point[0] - x0) * ex + (point[1] - y0) * ey) / (ex * ex + ey * ey);
  const t = Math.max(0, Math.min(1, along));
  return Math.hypot(point[0] - (x0 + ex * t), point[1] - (y0 + ey * t));
}

refuseLooseIce(ICE_PRIMARY, ICE_SECONDARY);

/** Every crack in a list as one path, each its own subpath. */
function crackPath(cracks: Crack[]): string {
  return `<path d="${cracks.map(([a, b]) => segment(a, b)).join("")}"/>`;
}

interface PatternSpec {
  id: string;
  name: string;
  family: PatternFamily;
  size: number;
  /** Built against a motif set, so a shape placed a hundred times is written once. */
  build: (motifs: MotifSet) => Layer[];
}

function define({ id, name, family, size, build }: PatternSpec): Pattern {
  const motifs = motifSet();
  const layers = build(motifs);
  // defs() after build(), never before: the set only knows a shape once a layer
  // has asked for it.
  return { id, name, family, size, defs: motifs.defs(), layers };
}

// `spacing` is px of arc between motifs. The values below reproduce the motif
// counts the tiles shipped with, so the change of mechanism is not also a change
// of weight. Strawberry's stems are the one place they differ: two of its four
// branches carry three cubics and two carry two, so per-cubic placement was
// giving the longer branches half again as much foliage per px. Evening that out
// keeps the total and redistributes it.
export const PATTERNS: Pattern[] = [
  define({
    id: "willow",
    name: "Willow Bough",
    family: "morris",
    size: WILLOW_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(WILLOW_STEMS, 2) + stems(WILLOW_TWIGS, 1.1),
      },
      {
        // The mass of leaf behind the leaf, which is what a willow actually
        // looks like and what the two-layer version could not say: a Morris
        // repeat has depth, and depth is another plane rather than more shapes
        // on the same one.
        //
        // It is here because Willow needed the weight. At two layers it
        // measured 0.00485 mean tile dL against a floor of 0.0070, the only
        // tile under the band and by 31%, and it was under because it is the
        // sparsest of the five that then shipped rather than because it is
        // drawn faint. Adding
        // ink to the foliage would have made it denser; adding a plane behind
        // makes it deeper, which is the same number and a different tile.
        weight: "under",
        body:
          filled(
            grow(m, WILLOW_STEMS, {
              shape: ROUND_LEAF,
              spacing: 62,
              lean: 96,
              scale: [1, 0.82],
              taper: 0.85,
              jitter: 0.4,
            }),
          ) +
          filled(
            grow(m, WILLOW_TWIGS, {
              shape: ROUND_LEAF,
              spacing: 68,
              lean: 118,
              scale: 0.7,
              jitter: 0.4,
            }),
          ),
      },
      {
        // The most densely grown of the eight, at 166 placements against
        // Jasmine's 124, which is faithful: the original is a mass of small
        // leaves with barely any ground showing between them.
        weight: "foliage",
        body:
          filled(
            grow(m, WILLOW_STEMS, {
              shape: WILLOW_LEAF,
              spacing: 17.5,
              lean: 62,
              scale: [0.85, 0.7, 0.95],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, WILLOW_TWIGS, {
              shape: WILLOW_LEAF,
              spacing: 16.1,
              lean: 48,
              scale: [0.7, 0.55],
              jitter: 0.35,
            }),
          ) +
          filled(
            grow(m, WILLOW_TWIGS, {
              shape: BUD,
              spacing: 30,
              lean: 100,
              scale: 0.6,
              inset: 0.3,
            }),
          ),
      },
    ],
  }),
  define({
    id: "acanthus",
    name: "Acanthus",
    family: "morris",
    size: ACANTHUS_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(ACANTHUS_STEMS, 2.6) + stems(ACANTHUS_TWIGS, 1.3),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, ACANTHUS_STEMS, {
              shape: ACANTHUS,
              spacing: 60.7,
              lean: 40,
              scale: [1.05, 0.85, 1.2],
              taper: 0.85,
              jitter: 0.25,
            }),
          ) +
          filled(
            grow(m, ACANTHUS_TWIGS, {
              shape: CUT_LEAF,
              spacing: 27.7,
              lean: 52,
              scale: [0.95, 0.75],
              jitter: 0.35,
            }),
          ) +
          // Buds, not blooms: Acanthus has no flower, so it has no bloom layer.
          filled(
            scatter(m, BUD, [
              { x: 150, y: 150, r: 0, s: 1.5 },
              { x: 0, y: 150, r: 90, s: 1.1 },
              { x: 300, y: 150, r: 90, s: 1.1 },
              { x: 150, y: 0, r: 0, s: 1.1 },
              { x: 150, y: 300, r: 0, s: 1.1 },
            ]),
          ),
      },
    ],
  }),
  define({
    id: "pimpernel",
    name: "Pimpernel",
    family: "morris",
    size: PIMPERNEL_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(PIMPERNEL_STEMS, 2.4) + stems(PIMPERNEL_TWIGS, 1.2),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, PIMPERNEL_STEMS, {
              shape: ROUND_LEAF,
              spacing: 39.3,
              lean: 58,
              scale: [0.9, 0.7, 1],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, PIMPERNEL_TWIGS, {
              shape: CUT_LEAF,
              spacing: 41.2,
              lean: 46,
              scale: [0.9, 0.7],
              jitter: 0.35,
            }),
          ),
      },
      {
        // The blooms are placed rather than grown: each one is the centre of an
        // ogee, which is the point of the design and not somewhere a sampler
        // would happen to land.
        weight: "bloom",
        body: filled(
          scatter(m, BLOOM, [
            { x: 70, y: 70, r: -50, s: 1.5 },
            { x: 210, y: 210, r: 130, s: 1.5 },
            { x: 210, y: 70, r: 230, s: 1.3 },
            { x: 70, y: 210, r: 50, s: 1.3 },
            { x: 140, y: 140, r: -90, s: 1 },
            { x: 0, y: 140, r: 0, s: 1 },
            { x: 280, y: 140, r: 180, s: 1 },
          ]),
        ),
      },
    ],
  }),
  define({
    id: "strawberry",
    name: "Strawberry Thief",
    family: "morris",
    size: STRAWBERRY_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(STRAWBERRY_STEMS, 2.2) + stems(STRAWBERRY_TWIGS, 1.1),
      },
      {
        weight: "under",
        body: filled(
          grow(m, STRAWBERRY_STEMS, {
            shape: ROUND_LEAF,
            spacing: 66,
            lean: 104,
            scale: [0.85, 0.7],
            taper: 0.85,
            jitter: 0.4,
          }),
        ),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, STRAWBERRY_STEMS, {
              shape: CUT_LEAF,
              spacing: 29,
              lean: 56,
              scale: [0.95, 0.75, 1.05],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, STRAWBERRY_TWIGS, {
              shape: ROUND_LEAF,
              spacing: 62,
              lean: 44,
              scale: 0.8,
              jitter: 0.35,
            }),
          ),
      },
      {
        weight: "bloom",
        body: filled(
          scatter(m, BERRY, [
            { x: 150, y: 76, r: 10, s: 1.2 },
            { x: 150, y: 226, r: 190, s: 1.2 },
            { x: 22, y: 172, r: -70, s: 1 },
            { x: 278, y: 172, r: 110, s: 1 },
            { x: 102, y: 112, r: 40, s: 0.9 },
            { x: 198, y: 112, r: 140, s: 0.9 },
            { x: 64, y: 224, r: 220, s: 0.9 },
            { x: 236, y: 224, r: 320, s: 0.9 },
          ]),
        ),
      },
    ],
  }),
  define({
    id: "lily",
    name: "Golden Lily",
    family: "morris",
    size: LILY_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(LILY_STEMS, 2.4) + stems(LILY_TWIGS, 1.3),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, LILY_STEMS, {
              shape: ROUND_LEAF,
              spacing: 28.1,
              lean: 64,
              scale: [0.9, 0.7, 1],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, LILY_TWIGS, {
              shape: WILLOW_LEAF,
              spacing: 34.5,
              lean: 44,
              scale: [0.8, 0.6],
              jitter: 0.35,
            }),
          ),
      },
      {
        // Each lily is three petals from one point, which no tangent sampler
        // produces: a flower is a cluster, not a run.
        //
        // This was twenty four placements, the same three rotations and the
        // same three scales retyped under eight origins. `radial` says it once,
        // so "a lily has three petals, forty degrees apart" is now a fact with
        // one home rather than a pattern in a list that has to be read to be
        // seen.
        //
        // The petals also came down from 1.2 / 1.35 to 0.85 / 0.98. Golden Lily
        // was measured at a mean tile weight of 0.01343 against a ceiling of
        // 0.0092: half again as heavy as the heaviest tile the budget allows,
        // and it was all flower. The foliage layer is 7.4% of the tile and the
        // blooms were 16.8%.
        weight: "bloom",
        body: filled(
          LILY_FLOWERS.map((at) =>
            radial(m, PETAL, at, {
              count: 3,
              spread: 40,
              scale: [0.85, 0.98, 0.85],
            }),
          ).join(""),
        ),
      },
    ],
  }),
  define({
    id: "trellis",
    name: "Trellis",
    family: "morris",
    size: TRELLIS_SIZE,
    build: (m) => [
      {
        // Joinery and plant in one weight, because both are structure: the
        // trellis is what the rose is growing on, not a frame around it.
        weight: "ground",
        body:
          stroked(TRELLIS_FRAME, 1.6) +
          stems(TRELLIS_ROSE, 2.2) +
          stems(TRELLIS_TWIGS, 1.1),
      },
      {
        // Cut leaves throughout: a rose leaf is serrated, and it is the one
        // place in this set where the serration is the plant's own mark rather
        // than a way of adding interest to a lobe.
        weight: "foliage",
        body:
          filled(
            grow(m, TRELLIS_ROSE, {
              shape: CUT_LEAF,
              spacing: 30,
              lean: 58,
              scale: [0.95, 0.75, 1.05],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, TRELLIS_TWIGS, {
              shape: CUT_LEAF,
              spacing: 26,
              lean: 48,
              scale: [0.85, 0.65],
              jitter: 0.35,
            }),
          ),
      },
      {
        // Five petals from one point, which is what makes it a wild rose and
        // not a garden one. The ring closes, so `spread` is 360 / count.
        weight: "bloom",
        body: filled(
          TRELLIS_ROSES.map((at) =>
            radial(m, ROSE_PETAL, at, {
              count: 5,
              spread: 72,
              scale: [0.95, 1.05, 0.9],
            }),
          ).join(""),
        ),
      },
    ],
  }),
  define({
    id: "marigold",
    name: "Marigold",
    family: "morris",
    size: MARIGOLD_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body: stems(MARIGOLD_STEMS, 2.4) + stems(MARIGOLD_TWIGS, 1.2),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, MARIGOLD_STEMS, {
              shape: CUT_LEAF,
              spacing: 32,
              lean: 60,
              scale: [0.95, 0.75, 1.05],
              taper: 0.85,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, MARIGOLD_TWIGS, {
              shape: ROUND_LEAF,
              spacing: 36,
              lean: 46,
              scale: [0.85, 0.65],
              jitter: 0.35,
            }),
          ),
      },
      {
        // A marigold head is a ring of narrow rays about one point, and the
        // rays start at that point, so nothing is needed at the centre: ten
        // inner ends meeting is the centre.
        weight: "bloom",
        body: filled(
          MARIGOLD_HEADS.map((at) =>
            radial(m, RAY, at, { count: 10, spread: 36, scale: [1.15, 1] }),
          ).join(""),
        ),
      },
    ],
  }),
  define({
    id: "jasmine",
    name: "Jasmine",
    family: "morris",
    size: JASMINE_SIZE,
    build: (m) => [
      {
        weight: "ground",
        body:
          stems(JASMINE_HAWTHORN, 1.8) +
          stems(JASMINE_TRAILS, 2.2) +
          stems(JASMINE_TWIGS, 1.1),
      },
      {
        // The hawthorn, carried on its own stems rather than grown more
        // faintly on the jasmine's. It is a second plant in the design, which
        // is the difference between a ground and a paler copy of the subject.
        weight: "under",
        body: filled(
          grow(m, JASMINE_HAWTHORN, {
            shape: ROUND_LEAF,
            spacing: 22,
            lean: 92,
            scale: [1.05, 0.85],
            jitter: 0.4,
          }),
        ),
      },
      {
        weight: "foliage",
        body:
          filled(
            grow(m, JASMINE_TRAILS, {
              shape: WILLOW_LEAF,
              spacing: 17,
              lean: 56,
              scale: [1.15, 0.9, 1.25],
              taper: 0.9,
              jitter: 0.3,
            }),
          ) +
          filled(
            grow(m, JASMINE_TWIGS, {
              shape: WILLOW_LEAF,
              spacing: 16,
              lean: 44,
              scale: [1, 0.8],
              jitter: 0.35,
            }),
          ),
      },
      {
        weight: "bloom",
        body: filled(
          JASMINE_FLOWERS.map((at) =>
            radial(m, RAY, at, { count: 5, spread: 72, scale: [0.9, 1, 0.9] }),
          ).join(""),
        ),
      },
    ],
  }),
  define({
    id: "nonpareil",
    name: "Nonpareil",
    family: "papers",
    size: NONPAREIL_SIZE,
    build: (m) => {
      const lines = (parity: number) =>
        Array.from(
          { length: NONPAREIL_SIZE / NONPAREIL_PITCH },
          (_, index) => index,
        )
          .filter((index) => index % 2 === parity)
          .map((index) => nonpareilLine(m, index))
          .join("");
      return [
        { weight: "ground", body: stroked(lines(0), 3.2) },
        // The alternate lines carry the second colour, which is what a marbler
        // gets by dropping two pigments on the bath before combing. Adjacent
        // lines are 15px apart whichever colour they are, so the alternation
        // costs nothing against the mark pitch floor.
        { weight: "foliage", body: stroked(lines(1), 3.2, "{bloom}") },
      ];
    },
  }),
  define({
    id: "seigaiha",
    name: "Seigaiha",
    family: "papers",
    size: SEIGAIHA_SIZE,
    build: (m) => {
      // The stagger is what interlocks the fans into scales instead of
      // stacking them into columns, and it is `lattice`'s to apply: it is the
      // half of the layout that has to come out even for the tile to meet
      // itself, and six rows do.
      const fans = (shape: string) =>
        lattice(
          SEIGAIHA_SIZE,
          SEIGAIHA_PITCH,
          ({ x, y }) => place(m.id(shape), x, y, 0, 1),
          { stagger: true },
        );
      return [
        { weight: "ground", body: stroked(fans(SEIGAIHA_INNER), 2.4) },
        {
          weight: "foliage",
          body: stroked(fans(SEIGAIHA_CREST), 2.4, "{bloom}"),
        },
      ];
    },
  }),
  define({
    id: "asanoha",
    name: "Asanoha",
    family: "papers",
    size: ASANOHA_SIZE,
    build: (m) => {
      const pitch = {
        x: ASANOHA_SIZE / ASANOHA_COLUMNS,
        y: 1.5 * ASANOHA_RADIUS,
      };
      const field = (shape: string) =>
        `<g transform="scale(1 ${round(ASANOHA_SQUASH * 1000) / 1000})">` +
        lattice(
          { x: ASANOHA_SIZE, y: ASANOHA_ROWS * pitch.y },
          pitch,
          ({ x, y }) => place(m.id(shape), x, y, 0, 1),
          { stagger: true },
        ) +
        `</g>`;
      return [
        { weight: "ground", body: stroked(field(ASANOHA_CELL), 2.2) },
        {
          weight: "foliage",
          body: stroked(field(ASANOHA_LEAF), 2.2, "{bloom}"),
        },
      ];
    },
  }),
  define({
    id: "plait",
    name: "Plait",
    family: "papers",
    size: PLAIT_SIZE,
    build: (m) => {
      const strands = ([1, -1] as const).flatMap((rise) =>
        PLAIT_OFFSETS.map((base) => {
          const offset = plaitOffset(rise, base);
          return ribbon(
            plaitBand(rise, offset),
            PLAIT_WIDTH,
            plaitSpans(rise, offset),
          );
        }),
      );
      return [
        {
          // The openings between the strands, which a scribe never leaves bare.
          weight: "ground",
          body: filled(
            lattice(PLAIT_SIZE, { x: 60, y: 60 }, ({ x, y }) =>
              scatter(m, PLAIT_LOZENGE, [
                { x: x + 30, y, r: 45 },
                { x, y: y + 30, r: 45 },
              ]),
            ),
          ),
        },
        {
          weight: "foliage",
          body: stroked(
            strands.map((d) => `<path d="${d}"/>`).join(""),
            2.2,
            "{bloom}",
          ),
        },
      ];
    },
  }),
  define({
    id: "khatam",
    name: "Khatam",
    family: "papers",
    size: KHATAM_SIZE,
    build: (m) => [
      {
        // The setting-out grid the marquetry is laid on, drawn as the joiner
        // leaves it: through the crosses, not through the stars.
        weight: "ground",
        body: stroked(
          [0, 1, 2]
            .flatMap((index) => {
              const at = KHATAM_PITCH / 2 + index * KHATAM_PITCH;
              return [
                `<path d="M${at} 0L${at} ${KHATAM_SIZE}"/>`,
                `<path d="M0 ${at}L${KHATAM_SIZE} ${at}"/>`,
              ];
            })
            .join(""),
          1.2,
        ),
      },
      {
        weight: "foliage",
        body: stroked(
          lattice(
            KHATAM_SIZE,
            { x: KHATAM_PITCH, y: KHATAM_PITCH },
            ({ x, y }) =>
              place(m.id(KHATAM_STAR), x, y, 0, 1) +
              place(
                m.id(KHATAM_CROSS),
                x + KHATAM_PITCH / 2,
                y + KHATAM_PITCH / 2,
                45,
                1,
              ),
          ),
          2.6,
          "{bloom}",
        ),
      },
    ],
  }),
  define({
    id: "shippo",
    name: "Shippo",
    family: "papers",
    size: SHIPPO_SIZE,
    build: (m) => {
      const field = (shape: string) =>
        lattice(SHIPPO_SIZE, { x: SHIPPO_PITCH, y: SHIPPO_PITCH }, ({ x, y }) =>
          place(m.id(shape), x, y, 0, 1),
        );
      return [
        { weight: "ground", body: stroked(field(SHIPPO_EYE), 2.2) },
        {
          weight: "foliage",
          body: stroked(field(SHIPPO_RING), 2.2, "{bloom}"),
        },
      ];
    },
  }),
  define({
    id: "meander",
    name: "Meander",
    family: "papers",
    size: MEANDER_SIZE,
    build: (m) => [
      {
        // The rail a row of keys stands on, drawn once per row rather than once
        // per cell. The cells abut, so a per cell segment would lay the same
        // rule down in five pieces and put a round cap at each join.
        weight: "ground",
        body: stroked(
          Array.from({ length: MEANDER_SIZE / MEANDER_CELL.y }, (_, row) => {
            const at = row * MEANDER_CELL.y + 4 * MEANDER_STEP;
            return `<path d="M0 ${at}L${MEANDER_SIZE} ${at}"/>`;
          }).join(""),
          3.2,
        ),
      },
      {
        weight: "foliage",
        body: stroked(
          lattice(MEANDER_SIZE, MEANDER_CELL, ({ x, y }) =>
            place(m.id(MEANDER_KEY), x, y, 0, 1),
          ),
          3.2,
          "{bloom}",
        ),
      },
    ],
  }),
  define({
    id: "curl",
    name: "Curl",
    family: "papers",
    size: CURL_SIZE,
    build: (m) => {
      const warp = swirl(CURL_CENTRES, CURL_REACH, CURL_TURN, CURL_SIZE);
      // Eight shapes for sixteen lines, along the glide rather than straight
      // down: see `CURL_GLIDE`. The comb's pitch divides the row spacing, so
      // every line in the lower half is one from the upper half moved by it.
      const period = CURL_ROW / CURL_LINE_PITCH;
      const lines = (parity: number) =>
        Array.from({ length: CURL_SIZE / CURL_LINE_PITCH }, (_, index) => index)
          .filter((index) => index % 2 === parity)
          .map((index) => {
            const row = Math.floor(index / period);
            return place(
              m.id(curlLine(warp, (index % period) * CURL_LINE_PITCH)),
              row * CURL_GLIDE[0],
              row * CURL_GLIDE[1],
              0,
              1,
            );
          })
          .join("");
      return [
        { weight: "ground", body: stroked(lines(0), 2.9) },
        // The alternate lines in the second pigment, as in Nonpareil and for
        // the same reason: two colours go on the bath before the comb does.
        //
        // Thinner than Nonpareil's 3.2 although the comb pitch is the same,
        // because a curl compresses the lines it carries: the shear peaks at
        // half the turn, so two lines 15px apart close at the tightest ring.
        //
        // Three numbers, and they are not the same number. The analytic bound,
        // `15 / sqrt(1 + (turn / 2)^2)`, is 5.571px; the displacement itself,
        // resampled at a quarter pixel, measures 5.418px; and the polylines
        // that actually ship, sampled at 4px of x, measure **about 5.0px**, the
        // chords cutting the corner where the curve is tightest.
        //
        // Two decimals on that last one and no more: two measurements of it,
        // point to segment and segment to segment, disagree in the third
        // significant figure, and the emitted coordinates are rounded to 0.1px
        // by `round` anyway, so a third decimal describes the measuring rather
        // than the tile.
        //
        // The last is the one the page gets, so 2.9 leaves about 2.1px of
        // daylight there and keeps the densest 7x7 window at 0.722, beside
        // Seigaiha's 0.718 and under Shippo's 0.786.
        { weight: "foliage", body: stroked(lines(1), 2.9, "{bloom}") },
      ];
    },
  }),
  define({
    id: "sternblume",
    name: "Sternblume",
    family: "papers",
    size: STERNBLUME_SIZE,
    build: (m) => {
      // Moser's 1901 endpaper, and the one member of this family that is an
      // endpaper by name. Every placement is upright, so the motifs written
      // along +x are turned a quarter onto their points.
      return [
        {
          weight: "ground",
          body: stroked(
            sternblumeField(
              (x, y) =>
                place(m.id(STERNBLUME_STAR), x + 60, y, 0, 1) +
                place(m.id(STERNBLUME_HEXAGON), x, y + 60, 0, 1),
            ),
            2.2,
          ),
        },
        {
          weight: "foliage",
          body: filled(
            sternblumeField((x, y) => place(m.id(ARMS), x, y, 90, 1)),
          ),
        },
        {
          weight: "bloom",
          body: filled(
            sternblumeField((x, y) => place(m.id(HEART), x, y, 90, 1)),
          ),
        },
      ];
    },
  }),
  define({
    id: "cintemani",
    name: "Çintemani",
    family: "ornament",
    size: CINTEMANI_SIZE,
    build: (m) => {
      const balls = (shape: string, shift: number) =>
        cintemaniField((x, y) =>
          CINTEMANI_BALLS.map(([bx, by]) =>
            place(m.id(shape), x + bx + shift, y + by - shift, 0, 1),
          ).join(""),
        );
      return [
        {
          weight: "ground",
          body: stroked(
            cintemaniField((x, y) =>
              CINTEMANI_STRIPES.map((below) =>
                place(m.id(STRIPE), x, y + below, 0, 1),
              ).join(""),
            ),
            2.7,
          ),
        },
        {
          weight: "foliage",
          body: stroked(balls(CINTEMANI_RING, 0), 2.3, "{bloom}"),
        },
        {
          weight: "bloom",
          body: filled(balls(CINTEMANI_PEARL, CINTEMANI_PEARL_SHIFT)),
        },
      ];
    },
  }),
  define({
    id: "fleur",
    name: "Fleur de Lys",
    family: "ornament",
    size: FLEUR_SIZE,
    build: (m) => [
      { weight: "ground", body: stems(FLEUR_STEMS, 2.2) },
      {
        // No jitter, and that is the design rather than an omission: Pugin's
        // flat Gothic is regular, and the regularity is what separates it
        // from Morris's naturalism grown on the same engine.
        weight: "foliage",
        body:
          filled(
            grow(m, FLEUR_STEMS, {
              shape: ROUND_LEAF,
              spacing: 48,
              lean: 60,
              scale: 0.5,
              inset: 0.2,
            }),
          ) +
          // A quatrefoil at each crossing, its petals between the stems.
          filled(
            FLEUR_CROSSINGS.map(([x, y]) =>
              radial(
                m,
                ROSE_PETAL,
                { x, y, r: 45 },
                {
                  count: 4,
                  spread: 90,
                  scale: 0.45,
                },
              ),
            ).join(""),
          ),
      },
      {
        weight: "bloom",
        body: filled(
          scatter(
            m,
            FLEUR,
            FLEUR_LOZENGES.map(([x, y]) => ({ x, y, r: -90, s: 0.9 })),
          ),
        ),
      },
    ],
  }),
  define({
    id: "ice",
    name: "Cracked Ice",
    family: "ornament",
    size: ICE_SIZE,
    build: (m) => [
      { weight: "ground", body: stroked(crackPath(ICE_SECONDARY), 2) },
      {
        weight: "foliage",
        body: stroked(crackPath(ICE_PRIMARY), 2.8, "{bloom}"),
      },
      {
        weight: "bloom",
        body: filled(
          ICE_BLOSSOMS.map(
            (at) =>
              radial(m, PLUM_PETAL, at, {
                count: 5,
                spread: 72,
                scale: [1, 0.9],
              }) + place(m.id(PLUM_HEART), at.x, at.y, 0, at.s ?? 1),
          ).join(""),
        ),
      },
    ],
  }),
];

/**
 * How strongly each layer is drawn, as a weight rather than as an opacity.
 *
 * These are OKLab lightness deltas: how far one mark of that layer moves the
 * page it sits on. They were opacities until the ink started following the
 * palette, and then they could not be, because one alpha over many inks is as
 * many weights. Measured at the shipped alphas the mean tile weight ran 1.27x
 * apart in light and 1.32x in dark, against a budget band 1.31x wide: the
 * palette alone consumed the whole budget, and the dimmer inks landed up to 30%
 * under target in dark. That measurement was taken across the seven palettes
 * that shipped then, and is left attached to seven rather than restated over
 * the catalogue, because nobody has re-run it.
 *
 * Solving the alpha from the weight instead takes that spread to 1.052x in
 * light and 1.030x in dark, and what is left is not the palette: in continuous
 * colour the seven agree to 1.002x, and the residual is the compositor
 * quantising the blend to 8 bits per channel. The measurements are in
 * `docs/decisions.md`.
 *
 * Dark asks for more than light. A pattern that reads as gentle on white
 * disappears into near-black at the same strength, because the tile is mostly
 * negative space: the earlier tuning reasoned the opposite, from the glare a
 * solid light fill has on a dark ground, and was wrong.
 *
 * The gaps between the four are the whole reason the pattern reads as depth
 * rather than as a flat scatter, so they are the first thing to preserve if
 * these are ever retuned.
 */
const TARGETS: Record<ResolvedTheme, Record<LayerWeight, number>> = {
  light: { ground: 0.026, under: 0.033, foliage: 0.042, bloom: 0.057 },
  dark: { ground: 0.061, under: 0.07, foliage: 0.083, bloom: 0.102 },
};

/**
 * The most alpha a layer may be solved to.
 *
 * Not the weight ceiling: that is `TARGETS`, and it is the same perceptual
 * number for every palette. This is the guard on what an ink is allowed to
 * spend reaching it, and it binds only where the ink is so close to its own
 * page that no reasonable alpha gets there. The highest solve across every
 * palette mode is **still** Solarized dark's bloom at 0.2082, recounted
 * against the whole catalogue each time a palette landed, so at 0.30 this
 * catches an ink that is genuinely unusable rather than one that is merely
 * dim.
 *
 * It replaced a flat 0.15, which was the right number while the alpha was the
 * instrument and is the wrong one now: a weight Endpaper reaches at 0.1322 in
 * dark costs Solarized 0.2082, so a flat 0.15 refuses a shipped palette, and
 * the dark ground alpha alone runs 0.0720 (Ayu) to 0.1093 (Rose Pine).
 */
const ALPHA_CEILING = 0.3;

/**
 * Which ramp steps the wallpaper takes its colours from.
 *
 * These were four hexes written out in this file. Three of them were exactly
 * `accent-700`, `bloom-700` and `bloom-300`, and the fourth was a teal one step
 * off `accent-300`: the rule was already here, written a second time in the one
 * place that could not follow a palette. Naming the tokens instead is what makes
 * a new palette's wallpaper correct without this file being opened, and it is
 * why nothing here is a colour any more.
 *
 * The page is read for the same reason the inks are. A weight is a distance
 * from something, and the something is the page the tile is pasted onto, so the
 * solve needs all three. The page token comes from `palettes.ts` rather than
 * being named again here: it is the one row this table and the picker's share,
 * and a cross-reference in a comment is not a mechanism.
 */
const COLOUR_TOKENS: Record<ResolvedTheme, WallpaperColours> = {
  light: {
    ink: "--color-accent-700",
    bloom: "--color-bloom-700",
    page: PAGE_TOKEN.light,
  },
  dark: {
    ink: "--color-accent-300",
    bloom: "--color-bloom-300",
    page: PAGE_TOKEN.dark,
  },
};

/**
 * The colours a tile is drawn with, and the page it is drawn on.
 *
 * Token names going in, values coming out. The page is not an ink and is never
 * painted: it is there because the alpha is solved against it.
 */
interface WallpaperColours {
  ink: string;
  bloom: string;
  page: string;
}

/**
 * The alpha each weight is drawn at, solved for these colours.
 *
 * Exported and pure so a test can state the colours and read the answer. The
 * ground layer is drawn in `ink` and everything with a fill in `bloom`, which
 * is why the two are solved separately: at one alpha they are two weights.
 *
 * An unparseable colour yields nothing rather than a default. `applyWallpaper`
 * refuses to paint at all in that case, and a fallback alpha here would paint
 * something and hide the reason.
 */
export function wallpaperWeights(
  theme: ResolvedTheme,
  colours: WallpaperColours,
): Record<LayerWeight, number> | null {
  const page = parseHex(colours.page);
  const ink = parseHex(colours.ink);
  const bloom = parseHex(colours.bloom);
  if (!page || !ink || !bloom) return null;

  const solve = (weight: LayerWeight): number =>
    Math.min(
      ALPHA_CEILING,
      solveAlpha(
        weight === "ground" ? ink : bloom,
        page,
        TARGETS[theme][weight],
      ),
    );

  return {
    ground: solve("ground"),
    under: solve("under"),
    foliage: solve("foliage"),
    bloom: solve("bloom"),
  };
}

/**
 * Read the colours for `theme` off the document's own tokens.
 *
 * Separate from `patternDataUri` because a data URI cannot see a custom
 * property: CSS variables do not cross into the SVG document, so the value has
 * to be resolved here and substituted in. Keeping the read out of the generator
 * also keeps the generator pure, which is what lets a test state the colours
 * rather than mount a stylesheet.
 */
export function wallpaperColours(theme: ResolvedTheme): WallpaperColours {
  const style = getComputedStyle(document.documentElement);
  const tokens = COLOUR_TOKENS[theme];
  return {
    ink: style.getPropertyValue(tokens.ink).trim(),
    bloom: style.getPropertyValue(tokens.bloom).trim(),
    page: style.getPropertyValue(tokens.page).trim(),
  };
}

/**
 * The nine positions a tile is drawn at to make the repeat seamless.
 *
 * Itself plus its eight neighbours, so a motif hanging off any edge is drawn
 * again on the opposite one and the viewBox clips the rest. Without this every
 * shape would have to be kept clear of the edges, which is what makes a
 * hand-placed repeat look like a grid of stamps.
 */
const TILING = [-1, 0, 1];

function tiled(id: string, size: number): string {
  return TILING.flatMap((column) =>
    TILING.map(
      (row) => `<use href="#${id}" x="${column * size}" y="${row * size}"/>`,
    ),
  ).join("");
}

/**
 * A pattern as a `background-image` value, in the given colours.
 *
 * Returns nothing for colours it cannot parse, which is the same answer
 * `wallpaperWeights` gives and for the same reason: a tile drawn in a colour
 * nobody chose is worse than no tile.
 */
export function patternDataUri(
  pattern: Pattern,
  theme: ResolvedTheme,
  colours: WallpaperColours,
): string {
  const { size } = pattern;
  const weights = wallpaperWeights(theme, colours);
  if (!weights) return "";

  // Motif definitions first, then one group per layer, all inside the same
  // <defs>: a <use> pointing at a group that itself contains <use> elements is
  // two levels deep, which is legal and is what keeps the nine offsets working
  // now that a motif is a reference rather than a shape.
  const defs = [pattern.defs];
  const drawn: string[] = [];

  pattern.layers.forEach((layer, index) => {
    const id = `l${index}`;
    const body = layer.body
      .replace(/\{ink\}/g, colours.ink)
      .replace(/\{bloom\}/g, colours.bloom);
    defs.push(`<g id="${id}">${body}</g>`);
    // Four decimals: the solve settles far finer than that, and every digit
    // past it is bytes in a string that is regenerated on every theme change.
    const alpha = weights[layer.weight].toFixed(4);
    drawn.push(`<g opacity="${alpha}">${tiled(id, size)}</g>`);
  });

  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" ` +
    `viewBox="0 0 ${size} ${size}">` +
    `<defs>${defs.join("")}</defs>` +
    drawn.join("") +
    `</svg>`;

  // encodeURIComponent rather than base64: it stays readable in devtools and
  // avoids the btoa unicode trap entirely.
  return `url("data:image/svg+xml,${encodeURIComponent(svg.replace(/\s+/g, " "))}")`;
}

/**
 * Pick one at random.
 *
 * A different pattern each time somebody comes back, which is the point: it is
 * a small pleasure rather than a setting. Deliberately *not* stored, because
 * remembering it would defeat the whole idea.
 */
export function randomPattern(): Pattern {
  return PATTERNS[Math.floor(Math.random() * PATTERNS.length)]!;
}
