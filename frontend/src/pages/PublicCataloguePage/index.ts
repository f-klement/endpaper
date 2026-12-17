/**
 * The published catalogue's public surface.
 *
 * Five screens, and the **only** ones in this application that show data
 * without a session: the listing, a record, a legal page (ticket 872), the
 * library in numbers (ticket 930) and new on the shelf (ticket 883).
 * `app/App.tsx` mounts them above the session gate (the listing, on a
 * published library, also at every path the signed out table names no other
 * screen for) and `app/routes.tsx` mounts them again inside it, so a
 * member following a link to a public record gets the record rather than a
 * 404. Both tables read this barrel, and the signed out one wraps them in
 * `SignedOutCatalogue`.
 */

export { default } from "./PublicCataloguePage";
export { default as PublicBookPage } from "./PublicBookPage";
export { default as LegalPage } from "./LegalPage";
export { default as NumbersPage } from "./NumbersPage";
export { default as NewArrivalsPage } from "./NewArrivalsPage";
export { SignedOutCatalogue } from "./components/PublicShell";
