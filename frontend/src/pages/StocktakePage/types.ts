import type { ComponentType } from "react";

import type { StocktakeCopyOut } from "../../api/generated/model";

/**
 * Where a walk files what it saw: on the location it checks, or into the
 * collection it walks, through that walk's own route, which refuses a member
 * a marked collection as every filing door does (owner, Q263 and Q266 of
 * ticket 824).
 */
export type FilingTarget =
  | { location: string }
  | { walk: number; collection: string };

/** What the unexpected list hands the control that files its copies. */
export interface FileHereProps {
  /** The copies seen on this shelf though shelved elsewhere, each saying how a scan named it. */
  copies: StocktakeCopyOut[];
  /** The shelf being checked, which they are filed on. */
  target: FilingTarget;
  /** Called once they are filed, so the walk reads its report again. */
  onFiled: () => void;
}

/**
 * The control that files the unexpected copies on the checked shelf.
 *
 * **A slot, filled by the member's route alone.** Filing is a bulk write a
 * station's token may not make, and the station's screen must not reach a
 * route it may not call (`tests/pages/StationPage/StationPage.test.tsx`), so
 * the control lives outside this page's barrel and the station passes none.
 */
export type FileHereSlot = ComponentType<FileHereProps>;
