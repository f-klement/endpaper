/**
 * Components shared by several pages, but too domain-specific for
 * `src/components/`.
 *
 * The colocation rule in one line: one page → that page's folder; several
 * pages → here; general and domain-free → `src/components/`.
 *
 * `LabelDialog` is imported by its module, not from here: the station's
 * screen imports this file, and `StationPage.test.tsx` refuses every route it
 * reaches that a station's token may not call, the label routes among them.
 */

export { default as BarcodeScanner } from "./ScannerShell";
export { default as BookCard } from "./BookCard";
export {
  default as CatalogueFilters,
  NO_CATALOGUE_FILTERS,
  catalogueParams,
  type CatalogueFilterValues,
} from "./CatalogueFilters";
export { default as ChargedFee } from "./ChargedFee";
export { default as CoverImage } from "./CoverImage";
export { default as DeskCopyList } from "./DeskCopyList";
export { default as FolderSweepNotice } from "./FolderSweepNotice";
export { default as HeldFor } from "./HeldFor";
export {
  default as LegalLinks,
  LEGAL_TITLE,
  LegalFooter,
  LegalPageBody,
} from "./LegalLinks";
export { default as LibraryNews } from "./LibraryNews";
export {
  default as LoanLossVerbs,
  ClaimedMark,
  LostMark,
  type LoanLossActions,
} from "./LoanLoss";
export { default as LoanRequestRow } from "./LoanRequestRow";
export { default as LoanRow } from "./LoanRow";
export { default as LoanRowSkeleton } from "./LoanRowSkeleton";
export { default as LocationField } from "./LocationField";
export { Page, PageHeader, PageCount } from "./Page";
export { default as PatronForm } from "./PatronForm";
export { default as PaidByOthers } from "./PaidByOthers";
export {
  default as RecordScanFeedback,
  type PatronDesk,
} from "./RecordScanFeedback";
export { default as RefusedRequests } from "./RefusedRequests";
export {
  default as ScanModes,
  ALL_MODES,
  modeAccent,
  type StripMode,
} from "./ScanModes";
export {
  default as SearchBar,
  DEBOUNCE_MS,
  MIN_QUERY_LENGTH,
} from "./SearchBar";
export { default as SenderHealthLine } from "./SenderHealthLine";
export { default as SettingsSection } from "./SettingsSection";
export { default as TagPicker } from "./TagPicker";
export { default as WelcomeFrame, type WelcomeOverlay } from "./WelcomeFrame";
