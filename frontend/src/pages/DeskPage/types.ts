/**
 * What the desk does with the next scan. Check out is an admin's alone, and
 * declare lost an admin's or a station's (ticket 844, Q233). Used here records
 * a copy read in the building without a loan, in library mode alone.
 */
export type DeskMode = "return" | "renew" | "checkout" | "lost" | "use";
