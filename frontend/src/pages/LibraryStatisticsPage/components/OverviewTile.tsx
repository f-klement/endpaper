import {
  BookCondition,
  BookFormat,
  FeeKind,
  HoldSource,
  type Locale,
  OwnershipStatus,
  PaymentMethod,
  PickupSource,
  RightsBasis,
  StatisticsMetric,
  type StatisticsPartOut,
  type StatisticsReadingOut,
  type StatisticsTileOut,
} from "../../../api/generated/model";
import { MeterBar } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { ORIGIN_LABELS, PRINT_ROLE_LABELS } from "../../types";

const TITLES: Record<StatisticsMetric, MessageKey> = {
  [StatisticsMetric.copies_held]: "libraryStats.metric.copiesHeld",
  [StatisticsMetric.titles_held]: "libraryStats.metric.titlesHeld",
  [StatisticsMetric.issues]: "libraryStats.metric.issues",
  [StatisticsMetric.overdue_now]: "libraryStats.metric.overdueNow",
  [StatisticsMetric.valid_cards]: "libraryStats.metric.validCards",
  [StatisticsMetric.processing_backlog]:
    "libraryStats.metric.processingBacklog",
  [StatisticsMetric.missing_fields]: "libraryStats.metric.missingFields",
  [StatisticsMetric.record_origin]: "libraryStats.metric.recordOrigin",
  [StatisticsMetric.edited_here]: "libraryStats.metric.editedHere",
  [StatisticsMetric.authority_work]: "libraryStats.metric.authorityWork",
  [StatisticsMetric.duplicates]: "libraryStats.metric.duplicates",
  [StatisticsMetric.copy_identity]: "libraryStats.metric.copyIdentity",
  [StatisticsMetric.classification_coverage]:
    "libraryStats.metric.classificationCoverage",
  [StatisticsMetric.location_hygiene]: "libraryStats.metric.locationHygiene",
  [StatisticsMetric.catalogue_records]: "libraryStats.metric.catalogueRecords",
  [StatisticsMetric.stocktakes]: "libraryStats.metric.stocktakes",
  [StatisticsMetric.missing_at_stocktake]:
    "libraryStats.metric.missingAtStocktake",
  [StatisticsMetric.misplaced]: "libraryStats.metric.misplaced",
  [StatisticsMetric.found_by_search]: "libraryStats.metric.foundBySearch",
  [StatisticsMetric.unknown_codes]: "libraryStats.metric.unknownCodes",
  [StatisticsMetric.not_checked_lately]: "libraryStats.metric.notCheckedLately",
  [StatisticsMetric.devices]: "libraryStats.metric.devices",
  [StatisticsMetric.labels]: "libraryStats.metric.labels",
  [StatisticsMetric.storage]: "libraryStats.metric.storage",
  [StatisticsMetric.retention]: "libraryStats.metric.retention",
  [StatisticsMetric.copies_per_title]: "libraryStats.metric.copiesPerTitle",
  [StatisticsMetric.stock_by_format]: "libraryStats.metric.stockByFormat",
  [StatisticsMetric.stock_age]: "libraryStats.metric.stockAge",
  [StatisticsMetric.condition]: "libraryStats.metric.condition",
  [StatisticsMetric.not_for_loan]: "libraryStats.metric.notForLoan",
  [StatisticsMetric.ownership_states]: "libraryStats.metric.ownershipStates",
  [StatisticsMetric.turnover]: "libraryStats.metric.turnover",
  [StatisticsMetric.loans_per_copy]: "libraryStats.metric.loansPerCopy",
  [StatisticsMetric.never_lent]: "libraryStats.metric.neverLent",
  [StatisticsMetric.dead_stock]: "libraryStats.metric.deadStock",
  [StatisticsMetric.on_loan]: "libraryStats.metric.onLoan",
  [StatisticsMetric.renewals]: "libraryStats.metric.renewals",
  [StatisticsMetric.loans_with_renewals]:
    "libraryStats.metric.loansWithRenewals",
  [StatisticsMetric.returns]: "libraryStats.metric.returns",
  [StatisticsMetric.late_returns]: "libraryStats.metric.lateReturns",
  [StatisticsMetric.loan_time]: "libraryStats.metric.loanTime",
  [StatisticsMetric.renewals_refused]: "libraryStats.metric.renewalsRefused",
  [StatisticsMetric.loans_by_door]: "libraryStats.metric.loansByDoor",
  [StatisticsMetric.load_by_door]: "libraryStats.metric.loadByDoor",
  [StatisticsMetric.station_transactions]:
    "libraryStats.metric.stationTransactions",
  [StatisticsMetric.reading_room_loans]: "libraryStats.metric.readingRoomLoans",
  [StatisticsMetric.uses_here]: "libraryStats.metric.usesHere",
  [StatisticsMetric.use_with_in_house]: "libraryStats.metric.useWithInHouse",
  [StatisticsMetric.active_borrowers]: "libraryStats.metric.activeBorrowers",
  [StatisticsMetric.new_registrations]: "libraryStats.metric.newRegistrations",
  [StatisticsMetric.cards_lapsed]: "libraryStats.metric.cardsLapsed",
  [StatisticsMetric.erasures]: "libraryStats.metric.erasures",
  [StatisticsMetric.cards_by_category]: "libraryStats.metric.cardsByCategory",
  [StatisticsMetric.catchment]: "libraryStats.metric.catchment",
  [StatisticsMetric.self_service]: "libraryStats.metric.selfService",
  [StatisticsMetric.reachable]: "libraryStats.metric.reachable",
  [StatisticsMetric.fee_exempt]: "libraryStats.metric.feeExempt",
  [StatisticsMetric.approval_requests]: "libraryStats.metric.approvalRequests",
  [StatisticsMetric.pickups_filed]: "libraryStats.metric.pickupsFiled",
  [StatisticsMetric.pickup_outcomes]: "libraryStats.metric.pickupOutcomes",
  [StatisticsMetric.pickup_times]: "libraryStats.metric.pickupTimes",
  [StatisticsMetric.put_back]: "libraryStats.metric.putBack",
  [StatisticsMetric.holds]: "libraryStats.metric.holds",
  [StatisticsMetric.hold_queues]: "libraryStats.metric.holdQueues",
  [StatisticsMetric.request_limit_hits]: "libraryStats.metric.requestLimitHits",
  [StatisticsMetric.demand_pressure]: "libraryStats.metric.demandPressure",
  [StatisticsMetric.buy_signals]: "libraryStats.metric.buySignals",
  [StatisticsMetric.fees_charged]: "libraryStats.metric.feesCharged",
  [StatisticsMetric.fees_settled]: "libraryStats.metric.feesSettled",
  [StatisticsMetric.fees_outstanding]: "libraryStats.metric.feesOutstanding",
  [StatisticsMetric.fees_accruing]: "libraryStats.metric.feesAccruing",
  [StatisticsMetric.fee_collection_rate]:
    "libraryStats.metric.feeCollectionRate",
  [StatisticsMetric.scheduled_hours]: "libraryStats.metric.scheduledHours",
  [StatisticsMetric.visits]: "libraryStats.metric.visits",
  [StatisticsMetric.loans_per_open_hour]:
    "libraryStats.metric.loansPerOpenHour",
  [StatisticsMetric.lost]: "libraryStats.metric.lost",
  [StatisticsMetric.claims]: "libraryStats.metric.claims",
  [StatisticsMetric.found_again]: "libraryStats.metric.foundAgain",
  [StatisticsMetric.replacement_recovered]:
    "libraryStats.metric.replacementRecovered",
  [StatisticsMetric.virtual_visits]: "libraryStats.metric.virtualVisits",
  [StatisticsMetric.catalogue_searches]:
    "libraryStats.metric.catalogueSearches",
  [StatisticsMetric.empty_searches]: "libraryStats.metric.emptySearches",
  [StatisticsMetric.availability_asks]: "libraryStats.metric.availabilityAsks",
  [StatisticsMetric.protocol_use]: "libraryStats.metric.protocolUse",
  [StatisticsMetric.lookups]: "libraryStats.metric.lookups",
  [StatisticsMetric.file_loans]: "libraryStats.metric.fileLoans",
  [StatisticsMetric.file_turnaways]: "libraryStats.metric.fileTurnaways",
  [StatisticsMetric.file_saturation]: "libraryStats.metric.fileSaturation",
  [StatisticsMetric.file_delivery]: "libraryStats.metric.fileDelivery",
  [StatisticsMetric.file_loans_by_basis]:
    "libraryStats.metric.fileLoansByBasis",
  [StatisticsMetric.reader_app_use]: "libraryStats.metric.readerAppUse",
  [StatisticsMetric.lcp_licences]: "libraryStats.metric.lcpLicences",
  [StatisticsMetric.files_held]: "libraryStats.metric.filesHeld",
  [StatisticsMetric.device_uptime]: "libraryStats.metric.deviceUptime",
  [StatisticsMetric.lectern_use]: "libraryStats.metric.lecternUse",
  [StatisticsMetric.print_volume]: "libraryStats.metric.printVolume",
  [StatisticsMetric.printer_offline]: "libraryStats.metric.printerOffline",
  [StatisticsMetric.visitor_devices]: "libraryStats.metric.visitorDevices",
};

/**
 * Why a figure reads partial, where the reason is not the loans' retention:
 * a stocktake closed before its report kept the copies it saw.
 */
const PARTIAL: Partial<Record<StatisticsMetric, MessageKey>> = {
  [StatisticsMetric.missing_at_stocktake]: "libraryStats.partialStocktake",
  [StatisticsMetric.found_by_search]: "libraryStats.partialStocktake",
};

/**
 * The note under a partial figure. **Printer downtime names the opening
 * hours only when it is hidden**, which the server does while no hours are
 * set; with hours set it is still short in a period older than the tallies,
 * and naming the hours then would hide the real cause.
 */
function partialNote(tile: StatisticsTileOut): MessageKey {
  if (tile.metric === StatisticsMetric.printer_offline && tile.reading.hidden)
    return "libraryStats.partialOpeningHours";
  return PARTIAL[tile.metric] ?? "libraryStats.partial";
}

/**
 * The parts the server sends, by key: the overdue bands
 * (`analytics.OVERDUE_BANDS`), the processing steps (`_backlog_steps`) and
 * the parts of each catalogue, stocktake, device and system figure. A key
 * not named here is drawn as the server spells it rather than dropped, so a
 * part added there is seen before it is translated; a classification
 * scheme's code is drawn so on purpose.
 */
const PARTS: ReadonlyMap<string, MessageKey> = new Map<string, MessageKey>([
  ["1_7", "libraryStats.part.late1to7"],
  ["8_30", "libraryStats.part.late8to30"],
  ["31_90", "libraryStats.part.late31to90"],
  ["over_90", "libraryStats.part.lateOver90"],
  ["unnumbered", "libraryStats.part.unnumbered"],
  ["unlabelled", "libraryStats.part.unlabelled"],
  ["unclassified", "libraryStats.part.unclassified"],
  ["unshelved", "libraryStats.part.unshelved"],
  ["isbn", "libraryStats.part.isbn"],
  ["author", "libraryStats.part.author"],
  ["year", "libraryStats.part.year"],
  ["language", "libraryStats.part.language"],
  ["cover", "libraryStats.part.cover"],
  ["subject", "libraryStats.part.subject"],
  ["description", "libraryStats.part.description"],
  ["hand", "libraryStats.part.hand"],
  ["import", "libraryStats.part.import"],
  ["harvest", "libraryStats.part.harvest"],
  ["typed_catalogue", "libraryStats.part.typedCatalogue"],
  ["catalogue", "libraryStats.part.catalogue"],
  ["unknown", "libraryStats.part.unknown"],
  ["titles", "libraryStats.part.titles"],
  ["authors", "libraryStats.part.authors"],
  ["unidentified_authors", "libraryStats.part.unidentifiedAuthors"],
  ["existing_only", "libraryStats.part.existingOnly"],
  ["near_duplicates", "libraryStats.part.nearDuplicates"],
  ["locations", "libraryStats.part.locations"],
  ["expected", "libraryStats.part.expected"],
  ["sightings", "libraryStats.part.sightings"],
  ["station", "libraryStats.part.station"],
  ["visitor", "libraryStats.part.visitor"],
  ["expiring", "libraryStats.part.expiring"],
  ["pending", "libraryStats.part.pending"],
  ["revoked", "libraryStats.part.revoked"],
  ["printed_spine", "libraryStats.part.printedSpine"],
  ["printed_item", "libraryStats.part.printedItem"],
  ["without_spine", "libraryStats.part.withoutSpine"],
  ["without_item", "libraryStats.part.withoutItem"],
  ["database", "libraryStats.part.database"],
  ["covers", "libraryStats.part.covers"],
  ["oldest_returned_days", "libraryStats.part.oldestReturned"],
  ["copies_1", "libraryStats.part.oneCopy"],
  ["copies_2", "libraryStats.part.twoCopies"],
  ["copies_3_4", "libraryStats.part.threeOrFourCopies"],
  ["copies_5_plus", "libraryStats.part.fiveOrMoreCopies"],
  ["loans_0", "libraryStats.part.noLoan"],
  ["loans_1", "libraryStats.part.oneLoan"],
  ["loans_2_4", "libraryStats.part.twoToFourLoans"],
  ["loans_5_9", "libraryStats.part.fiveToNineLoans"],
  ["loans_10_plus", "libraryStats.part.tenOrMoreLoans"],
  ["published_0_4", "libraryStats.part.published0to4"],
  ["published_5_9", "libraryStats.part.published5to9"],
  ["published_10_19", "libraryStats.part.published10to19"],
  ["published_20_plus", "libraryStats.part.published20plus"],
  ["published_unknown", "libraryStats.part.publishedUnknown"],
  ["added_under_1", "libraryStats.part.addedUnder1"],
  ["added_1_4", "libraryStats.part.added1to4"],
  ["added_5_9", "libraryStats.part.added5to9"],
  ["added_10_plus", "libraryStats.part.added10plus"],
  ["never", "libraryStats.part.neverLent"],
  ["in_use", "libraryStats.part.inUse"],
  ["reserved", "libraryStats.part.reserved"],
  ["restricted", "libraryStats.part.restricted"],
  ["approval", "libraryStats.part.approval"],
  ["issues", "libraryStats.part.issues"],
  ["copies", "libraryStats.part.copies"],
  ["idle_12", "libraryStats.part.idle12"],
  ["idle_24", "libraryStats.part.idle24"],
  ["idle_36", "libraryStats.part.idle36"],
  ["lendable", "libraryStats.part.lendable"],
  ["renewals", "libraryStats.part.renewals"],
  ["returned", "libraryStats.part.returned"],
  ["used_here", "libraryStats.part.usedHere"],
]);

/** The doors a loan event is counted at (`enums.LoanDoor`), CIR8's and WRK2's parts. */
const LOAN_DOORS: ReadonlyMap<string, MessageKey> = new Map<string, MessageKey>(
  [
    ["desk", "libraryStats.part.doorDesk"],
    ["station", "libraryStats.part.doorStation"],
    ["book_page", "libraryStats.part.doorBookPage"],
    ["self_service", "libraryStats.part.doorSelfService"],
    ["stocktake", "libraryStats.part.doorStocktake"],
    ["approval", "libraryStats.part.doorApproval"],
    ["automatic", "libraryStats.part.doorAutomatic"],
  ],
);

/** The rights basis a file is lent on (`enums.RightsBasis`), DIG5's and DIG8's parts. */
const RIGHTS_BASES = new Map<string, MessageKey>([
  [RightsBasis.public_domain, "libraryStats.part.basisPublicDomain"],
  [RightsBasis.open_licence, "libraryStats.part.basisOpenLicence"],
  [RightsBasis.own_work, "libraryStats.part.basisOwnWork"],
  [RightsBasis.licensed, "libraryStats.part.basisLicensed"],
]);

/**
 * Parts whose key means something only beside its figure: `unknown` is a
 * format, a condition or an ownership nobody recorded, and a format, a
 * condition and an ownership are named as the copy form names them. These
 * are read before `PARTS`.
 */
const METRIC_PARTS: Partial<
  Record<StatisticsMetric, ReadonlyMap<string, MessageKey>>
> = {
  [StatisticsMetric.catalogue_records]: new Map<string, MessageKey>(
    Object.entries(ORIGIN_LABELS),
  ),
  [StatisticsMetric.stock_by_format]: new Map<string, MessageKey>([
    [BookFormat.hardcover, "copy.format.hardcover"],
    [BookFormat.paperback, "copy.format.paperback"],
    [BookFormat.ebook, "copy.format.ebook"],
    [BookFormat.audiobook, "copy.format.audiobook"],
    [BookFormat.comic, "copy.format.comic"],
    [BookFormat.other, "copy.format.other"],
    ["unknown", "libraryStats.part.noFormat"],
  ]),
  [StatisticsMetric.condition]: new Map<string, MessageKey>([
    [BookCondition.new, "copy.condition.new"],
    [BookCondition.good, "copy.condition.good"],
    [BookCondition.fair, "copy.condition.fair"],
    [BookCondition.poor, "copy.condition.poor"],
    [BookCondition.ex_library, "copy.condition.ex_library"],
    [BookCondition.damaged, "copy.condition.damaged"],
    ["unknown", "copy.condition.unset"],
  ]),
  [StatisticsMetric.ownership_states]: new Map<string, MessageKey>([
    [OwnershipStatus.owned, "ownership.owned"],
    [OwnershipStatus.not_owned, "ownership.not_owned"],
    [OwnershipStatus.unknown, "ownership.unknown"],
    [OwnershipStatus.withdrawn, "ownership.withdrawn"],
    [OwnershipStatus.lost, "ownership.lost"],
    [OwnershipStatus.licensed, "ownership.licensed"],
  ]),
  [StatisticsMetric.renewals_refused]: new Map<string, MessageKey>([
    ["renewals_exhausted", "libraryStats.part.renewalsExhausted"],
    ["renewed_just_now", "libraryStats.part.renewedJustNow"],
    ["too_soon", "libraryStats.part.tooSoon"],
    ["wanted", "libraryStats.part.wanted"],
    ["no_loan_period", "libraryStats.part.noLoanPeriod"],
    ["reading_room", "libraryStats.part.readingRoom"],
    ["claimed_returned", "libraryStats.part.claimedReturned"],
  ]),
  [StatisticsMetric.loans_by_door]: LOAN_DOORS,
  [StatisticsMetric.load_by_door]: LOAN_DOORS,
  [StatisticsMetric.station_transactions]: new Map<string, MessageKey>([
    ["", "libraryStats.part.removedStation"],
  ]),
  [StatisticsMetric.cards_by_category]: new Map<string, MessageKey>([
    ["", "libraryStats.part.noCategory"],
  ]),
  [StatisticsMetric.catchment]: new Map<string, MessageKey>([
    ["", "libraryStats.part.noPostcode"],
  ]),
  [StatisticsMetric.self_service]: new Map<string, MessageKey>([
    ["with_account", "libraryStats.part.withAccount"],
    ["without_account", "libraryStats.part.withoutAccount"],
  ]),
  [StatisticsMetric.reachable]: new Map<string, MessageKey>([
    ["with_email", "libraryStats.part.withEmail"],
    ["without_email", "libraryStats.part.withoutEmail"],
  ]),
  [StatisticsMetric.fee_exempt]: new Map<string, MessageKey>([
    ["exempt", "libraryStats.part.exempt"],
    ["liable", "libraryStats.part.liable"],
  ]),
  [StatisticsMetric.cards_lapsed]: new Map<string, MessageKey>([
    ["renewed", "libraryStats.part.renewed"],
  ]),
  [StatisticsMetric.approval_requests]: new Map<string, MessageKey>([
    ["approved", "libraryStats.part.approved"],
    ["declined", "libraryStats.part.declined"],
    ["cancelled", "libraryStats.part.cancelled"],
    ["decision_minutes", "libraryStats.part.decisionMinutes"],
  ]),
  [StatisticsMetric.pickups_filed]: new Map<string, MessageKey>([
    [PickupSource.desk, "libraryStats.part.doorDesk"],
    [PickupSource.patron, "libraryStats.part.doorPatron"],
    [PickupSource.lectern, "libraryStats.part.doorLectern"],
    [PickupSource.approval, "libraryStats.part.doorApproval"],
    [PickupSource.hold, "libraryStats.part.doorHold"],
  ]),
  [StatisticsMetric.pickup_outcomes]: new Map<string, MessageKey>([
    ["collected", "libraryStats.part.collected"],
    ["cancelled", "libraryStats.part.pickupCancelled"],
    ["lapsed", "libraryStats.part.lapsed"],
    ["not_found", "libraryStats.part.notFound"],
  ]),
  [StatisticsMetric.pickup_times]: new Map<string, MessageKey>([
    ["ready", "libraryStats.part.ready"],
    ["collect_minutes", "libraryStats.part.collectMinutes"],
    ["collected_from_counter", "libraryStats.part.collectedFromCounter"],
  ]),
  [StatisticsMetric.put_back]: new Map<string, MessageKey>([
    ["to_fetch", "libraryStats.part.toFetch"],
    ["on_the_counter", "libraryStats.part.onTheCounter"],
  ]),
  [StatisticsMetric.holds]: new Map<string, MessageKey>([
    ["filled", "libraryStats.part.filled"],
    ["cancelled", "libraryStats.part.pickupCancelled"],
    ["expired", "libraryStats.part.expired"],
    ["wait_days", "libraryStats.part.waitDays"],
  ]),
  [StatisticsMetric.hold_queues]: new Map<string, MessageKey>([
    ["longest", "libraryStats.part.longest"],
  ]),
  [StatisticsMetric.request_limit_hits]: new Map<string, MessageKey>([
    [HoldSource.desk, "libraryStats.part.doorDesk"],
    [HoldSource.patron, "libraryStats.part.doorPatron"],
    [HoldSource.lectern, "libraryStats.part.doorLectern"],
  ]),
  [StatisticsMetric.demand_pressure]: new Map<string, MessageKey>([
    ["waiting", "libraryStats.part.waiting"],
  ]),
  [StatisticsMetric.fees_charged]: new Map<string, MessageKey>([
    [FeeKind.overdue, "libraryStats.part.feeOverdue"],
    [FeeKind.manual, "libraryStats.part.feeManual"],
    [FeeKind.card_fee, "libraryStats.part.feeCard"],
    [FeeKind.replacement, "libraryStats.part.feeReplacement"],
    [FeeKind.processing, "libraryStats.part.feeProcessing"],
  ]),
  [StatisticsMetric.fees_settled]: new Map<string, MessageKey>([
    [PaymentMethod.cash, "patronFees.method.cash"],
    [PaymentMethod.card, "patronFees.method.card"],
    [PaymentMethod.transfer, "patronFees.method.transfer"],
    [PaymentMethod.other, "patronFees.method.other"],
    ["voided", "libraryStats.part.voided"],
    ["refunded", "libraryStats.part.refunded"],
    ["waived", "libraryStats.part.waived"],
    ["written_off", "libraryStats.part.writtenOff"],
  ]),
  [StatisticsMetric.fees_outstanding]: new Map<string, MessageKey>([
    ["0_30", "libraryStats.part.owed30"],
    ["31_90", "libraryStats.part.owed90"],
    ["91_365", "libraryStats.part.owed365"],
    ["over_365", "libraryStats.part.owedOver365"],
  ]),
  // `hand` is typed in here, where elsewhere it is a record made by hand.
  [StatisticsMetric.visits]: new Map<string, MessageKey>([
    ["counter", "libraryStats.part.doorCounter"],
    ["hand", "libraryStats.part.typedIn"],
  ]),
  [StatisticsMetric.scheduled_hours]: new Map<string, MessageKey>([
    ["open_days", "libraryStats.part.openDays"],
    ["closed_days", "libraryStats.part.closedDays"],
  ]),
  [StatisticsMetric.loans_per_open_hour]: new Map<string, MessageKey>([
    ["loans", "libraryStats.part.loansAndRenewals"],
    ["open_minutes", "libraryStats.part.hoursOpen"],
  ]),
  [StatisticsMetric.lost]: new Map<string, MessageKey>([
    ["declared", "libraryStats.part.lossDeclared"],
    ["automatic", "libraryStats.part.lossAutomatic"],
    ["not_on_loan", "libraryStats.part.lossNotOnLoan"],
  ]),
  [StatisticsMetric.claims]: new Map<string, MessageKey>([
    ["returned", "libraryStats.part.returned"],
    ["lost", "libraryStats.part.claimLost"],
    ["withdrawn", "libraryStats.part.claimWithdrawn"],
  ]),
  [StatisticsMetric.found_again]: new Map<string, MessageKey>([
    ["lost", "libraryStats.part.lostInPeriod"],
  ]),
  [StatisticsMetric.replacement_recovered]: new Map<string, MessageKey>([
    ["charged", "libraryStats.part.charged"],
    ["paid", "libraryStats.part.paid"],
    ["voided", "libraryStats.part.voided"],
    ["refunded", "libraryStats.part.refunded"],
    ["cancelled_found", "libraryStats.part.cancelledFound"],
  ]),
  [StatisticsMetric.catalogue_searches]: new Map<string, MessageKey>([
    ["record_views", "libraryStats.part.recordViews"],
  ]),
  [StatisticsMetric.protocol_use]: new Map<string, MessageKey>([
    ["refused", "libraryStats.part.refused"],
  ]),
  [StatisticsMetric.file_loans]: new Map<string, MessageKey>([
    ["given_back", "libraryStats.part.givenBackEarly"],
    ["ran_out", "libraryStats.part.ranOut"],
  ]),
  [StatisticsMetric.file_saturation]: new Map<string, MessageKey>([
    ["files", "libraryStats.part.limitedFiles"],
    ["full_days", "libraryStats.part.fullDays"],
    ["file_days", "libraryStats.part.lendableDays"],
  ]),
  [StatisticsMetric.file_delivery]: new Map<string, MessageKey>([
    ["loans", "libraryStats.part.fileLoansStarted"],
    ["unused", "libraryStats.part.unusedLinks"],
  ]),
  [StatisticsMetric.file_loans_by_basis]: RIGHTS_BASES,
  [StatisticsMetric.files_held]: RIGHTS_BASES,
  [StatisticsMetric.reader_app_use]: new Map<string, MessageKey>([
    ["start", "libraryStats.part.feedStart"],
    ["loans", "libraryStats.part.feedLoans"],
    ["lendable", "libraryStats.part.feedLendable"],
  ]),
  [StatisticsMetric.lcp_licences]: new Map<string, MessageKey>([
    ["returned", "libraryStats.part.lcpReturned"],
    ["revoked", "libraryStats.part.lcpRevoked"],
    ["cancelled", "libraryStats.part.lcpCancelled"],
    ["expired", "libraryStats.part.lcpExpired"],
    ["revoked_by_endpaper", "libraryStats.part.lcpRevokedByEndpaper"],
    ["unknown", "libraryStats.part.lcpUnknown"],
  ]),
  [StatisticsMetric.lectern_use]: new Map<string, MessageKey>([
    ["searches", "libraryStats.part.lecternSearches"],
    ["requests", "libraryStats.part.lecternRequests"],
  ]),
  // The roles by their key, beside `analytics.PRINT_PARTS`, which no role is called.
  [StatisticsMetric.print_volume]: new Map<string, MessageKey>([
    ...Object.entries(PRINT_ROLE_LABELS),
    ["by_hand", "libraryStats.part.printedByHand"],
    ["lapsed", "libraryStats.part.printLapsed"],
    ["wait_minutes", "libraryStats.part.printWait"],
  ]),
  [StatisticsMetric.visitor_devices]: new Map<string, MessageKey>([
    ["revoked", "libraryStats.part.revoked"],
    ["passes_ended", "libraryStats.part.passesEnded"],
  ]),
};

/**
 * Figures whose parts are names the library or its readers chose, a
 * category, a postcode area, a search term kept, a device's label or a
 * printer's, or a catalogue's own source name: a category called `unknown`
 * or a term typed as `isbn` is that name, so only `METRIC_PARTS` is read for
 * these, never `PARTS`. A catalogue's part is named by `lookupPartName`.
 */
const NAMED_PARTS: ReadonlySet<StatisticsMetric> = new Set([
  StatisticsMetric.station_transactions,
  StatisticsMetric.cards_by_category,
  StatisticsMetric.catchment,
  StatisticsMetric.empty_searches,
  StatisticsMetric.lookups,
  StatisticsMetric.device_uptime,
  StatisticsMetric.printer_offline,
]);

/** A figure written for the reader: a count, or a measure in its unit. */
export type Written = (value: number, locale: Locale) => string;

const BYTE_UNITS = ["byte", "kilobyte", "megabyte", "gigabyte", "terabyte"];

/** A size in bytes, in the largest decimal unit it reaches: `1.5 MB`. */
export function bytes(value: number, locale: string): string {
  let step = 0;
  while (value >= 1000 ** (step + 1) && step < BYTE_UNITS.length - 1) step++;
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit: BYTE_UNITS[step],
    maximumFractionDigits: 1,
  }).format(value / 1000 ** step);
}

/** A span in whole days: `12 days`. */
export function days(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit: "day",
    unitDisplay: "long",
  }).format(value);
}

/** A span in whole minutes: `12 minutes`. */
export function minutes(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit: "minute",
    unitDisplay: "long",
  }).format(value);
}

function count(value: number, locale: string): string {
  return new Intl.NumberFormat(locale).format(value);
}

/** A ratio the server sends in hundredths, written with two decimals: `1.25`. */
export function hundredths(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value / 100);
}

/** A span the server sends in minutes, written in hours: `12.5 hours`. */
export function hours(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit: "hour",
    unitDisplay: "long",
    maximumFractionDigits: 1,
  }).format(value / 60);
}

/** A whole percent: `45%`. */
export function percent(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, { style: "percent" }).format(
    value / 100,
  );
}

/** Figures that are not counts, written in their unit, their parts alike. */
const UNITS: Partial<Record<StatisticsMetric, Written>> = {
  [StatisticsMetric.storage]: bytes,
  [StatisticsMetric.turnover]: hundredths,
  [StatisticsMetric.loan_time]: days,
  [StatisticsMetric.fee_collection_rate]: percent,
  [StatisticsMetric.scheduled_hours]: hours,
  [StatisticsMetric.loans_per_open_hour]: hundredths,
  [StatisticsMetric.pickup_times]: minutes,
  [StatisticsMetric.demand_pressure]: hundredths,
  [StatisticsMetric.device_uptime]: percent,
  [StatisticsMetric.printer_offline]: minutes,
};

/**
 * Figures in the library's currency, in its minor units, their parts alike.
 * The page hands their writer in, since only it knows the currency.
 */
const MONEY: ReadonlySet<StatisticsMetric> = new Set([
  StatisticsMetric.fees_charged,
  StatisticsMetric.fees_settled,
  StatisticsMetric.fees_outstanding,
  StatisticsMetric.fees_accruing,
  StatisticsMetric.replacement_recovered,
]);

/**
 * Figures whose parts are the counts they were worked out from rather than
 * shares of them: turnover is loans over copies, and the mean loan time is
 * over the returns; a lapsed card count stands beside the cards renewed, and
 * the requests filed beside how each was settled, as the holds placed are, and the
 * hours scheduled stand beside the days open and closed, and the loans per open
 * hour over both. The pickup times and the holds per copy are means over their
 * counts; the copies to put back and the holds waiting stand beside other counts
 * of now. A claim made in one period may end in the next, and the copies
 * found again stand beside those lost. File loans stand beside those ended
 * early and those that ran out, the files fully lent beside the files with a
 * limit and their days, the downloads beside the loans and the links unused,
 * and the LCP licences issued beside those closed. A Lectern's sign ins stand
 * beside the searches and requests made there, the print jobs by role beside
 * those sent by hand and the leases lapsed, and the Lecterns joined beside
 * those revoked and the passes ended.
 * Their parts are written as counts, with no bar.
 */
const ALONGSIDE: ReadonlySet<StatisticsMetric> = new Set([
  StatisticsMetric.turnover,
  StatisticsMetric.scheduled_hours,
  StatisticsMetric.loans_per_open_hour,
  StatisticsMetric.loan_time,
  StatisticsMetric.cards_lapsed,
  StatisticsMetric.approval_requests,
  StatisticsMetric.pickup_times,
  StatisticsMetric.put_back,
  StatisticsMetric.holds,
  StatisticsMetric.hold_queues,
  StatisticsMetric.demand_pressure,
  StatisticsMetric.buy_signals,
  StatisticsMetric.claims,
  StatisticsMetric.found_again,
  StatisticsMetric.file_loans,
  StatisticsMetric.file_saturation,
  StatisticsMetric.file_delivery,
  StatisticsMetric.lcp_licences,
  StatisticsMetric.lectern_use,
  StatisticsMetric.print_volume,
  StatisticsMetric.visitor_devices,
]);

/**
 * Parts that measure something other than a share of the tile's figure: the
 * oldest loan kept is an age beside a count of loans, so it is written and
 * drawn with no bar against that count; a request's mean wait for a
 * decision, a pickup's on the counter and a print job's in the queue are in
 * minutes, a hold's in days, and the hours open are sent in minutes. A measure is read before `ALONGSIDE`.
 */
const MEASURES: ReadonlyMap<string, Written> = new Map([
  ["oldest_returned_days", days],
  ["decision_minutes", minutes],
  ["open_minutes", hours],
  ["collect_minutes", minutes],
  ["wait_days", days],
  ["wait_minutes", minutes],
]);

/**
 * The signed difference, and its share of the earlier figure where it has one.
 * `written` writes the difference in the figure's unit, as for money; a count
 * otherwise.
 */
export function change(
  reading: StatisticsReadingOut,
  compared: StatisticsReadingOut,
  locale: Locale,
  written?: Written,
): string {
  const difference = reading.value - compared.value;
  const signed = signedIn(difference, locale, written);
  if (compared.value === 0) return signed;
  const share = new Intl.NumberFormat(locale, {
    style: "percent",
    signDisplay: "exceptZero",
    maximumFractionDigits: 0,
  }).format(difference / compared.value);
  return `${signed} (${share})`;
}

/**
 * Rates whose change is written in percentage points, with no share of the
 * earlier rate beside it: "+5 (+12%)" would read as a count and a rate of it.
 */
const POINTS: ReadonlySet<StatisticsMetric> = new Set([
  StatisticsMetric.fee_collection_rate,
]);

/** The change against the comparison, as the sentence the tile shows. */
function changeSentence(
  tile: StatisticsTileOut,
  compared: StatisticsReadingOut,
  locale: Locale,
  signed: Written | undefined,
  t: Translate,
): string {
  if (POINTS.has(tile.metric)) {
    const points = signedIn(
      tile.reading.value - compared.value,
      locale,
      undefined,
    );
    return t("libraryStats.changePoints", { change: points });
  }
  return t("libraryStats.change", {
    change: change(tile.reading, compared, locale, signed),
  });
}

function signedIn(
  difference: number,
  locale: Locale,
  written: Written | undefined,
): string {
  if (!written) {
    return new Intl.NumberFormat(locale, { signDisplay: "exceptZero" }).format(
      difference,
    );
  }
  const sign = difference > 0 ? "+" : difference < 0 ? "-" : "";
  return sign + written(Math.abs(difference), locale);
}

/**
 * One figure: its value, its change against the comparison, and its parts.
 *
 * **A partial figure is marked**, on either side of the comparison: loans
 * older than the retention period are gone, so a period reaching past it
 * counts short, and a change against it would read as a fall that is not one.
 * `PARTIAL` names a figure short for another reason. `money` writes a figure
 * in the library's currency (`MONEY`); a count stands in where the page has
 * none to hand.
 */
export default function OverviewTile({
  tile,
  money,
}: {
  tile: StatisticsTileOut;
  money?: Written;
}) {
  const { t } = useTranslation();
  const partial = !tile.reading.complete || tile.compared?.complete === false;
  const inMoney = MONEY.has(tile.metric) ? money : undefined;
  const written = inMoney ?? UNITS[tile.metric] ?? count;
  return (
    <article className="card p-4 flex flex-col gap-2">
      <h2 className="text-sm text-paper-600 dark:text-paper-400">
        {t(TITLES[tile.metric])}
      </h2>
      <Headline tile={tile} written={written} signed={inMoney} />
      {partial && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t(partialNote(tile))}
        </p>
      )}
      <Parts
        metric={tile.metric}
        parts={tile.reading.parts}
        total={tile.reading.value}
        written={written}
      />
    </article>
  );
}

/**
 * The figure and its change. **A hidden figure is written as such, and so is
 * no change against or from it**: a change beside a hidden side would give
 * back the count the threshold hid.
 */
function Headline({
  tile,
  written,
  signed,
}: {
  tile: StatisticsTileOut;
  written: Written;
  signed: Written | undefined;
}) {
  const { t, locale } = useTranslation();
  const compared = tile.compared?.hidden ? null : tile.compared;
  return (
    <>
      <p className="text-3xl font-bold text-paper-900 tabular-nums dark:text-paper-50">
        {tile.reading.hidden
          ? t("libraryStats.hidden")
          : written(tile.reading.value, locale)}
      </p>
      {compared && !tile.reading.hidden && (
        <p className="text-xs text-paper-600 tabular-nums dark:text-paper-400">
          {changeSentence(tile, compared, locale, signed, t)}
        </p>
      )}
    </>
  );
}

/**
 * Each part as a bar against the tile's own total, with the figure written
 * beside it, which is what a screen reader reads. A part that is a measure of
 * its own is written alone, as is each part of an `ALONGSIDE` figure, and a
 * negative part, such as the voids taken off the fees settled, which no bar
 * can draw.
 */
function Parts({
  metric,
  parts,
  total,
  written,
}: {
  metric: StatisticsMetric;
  parts: StatisticsPartOut[];
  total: number;
  written: Written;
}) {
  const { locale } = useTranslation();
  if (parts.length === 0) return null;
  const measureOf = ({ key, value }: StatisticsPartOut): Written | undefined =>
    MEASURES.get(key) ??
    (ALONGSIDE.has(metric) ? count : value < 0 ? written : undefined);
  const shares = parts.filter((part) => !measureOf(part));
  // A percent part is a share of the whole, so its bar is drawn against 100
  // rather than against the widest part.
  const widest =
    written === percent
      ? 100
      : Math.max(total, ...shares.map((part) => part.value), 1);
  return (
    <ul className="mt-1 flex flex-col gap-1 text-xs text-paper-700 dark:text-paper-300">
      {parts.map((part) => (
        <li key={part.key} className="flex items-center gap-2">
          <span className="w-28 shrink-0">
            <PartName metric={metric} part={part} />
          </span>
          <PartFigure
            part={part}
            measure={measureOf(part)}
            widest={widest}
            written={written}
            locale={locale}
          />
        </li>
      ))}
    </ul>
  );
}

/**
 * A share's bar and figure, or a measure written in its own unit. A hidden
 * part is written as such with no bar, whose length would give it back.
 */
function PartFigure({
  part,
  measure,
  widest,
  written,
  locale,
}: {
  part: StatisticsPartOut;
  measure: Written | undefined;
  widest: number;
  written: Written;
  locale: Locale;
}) {
  const { t } = useTranslation();
  if (part.hidden) return <span>{t("libraryStats.hidden")}</span>;
  if (measure) {
    return <span className="tabular-nums">{measure(part.value, locale)}</span>;
  }
  return (
    <>
      <MeterBar value={part.value} max={widest} />
      <span className="min-w-10 text-right tabular-nums">
        {written(part.value, locale)}
      </span>
    </>
  );
}

/**
 * A part's name: its figure's own (`METRIC_PARTS`) before the shared ones,
 * or its key as the server spells it where none is translated.
 */
function PartName({
  metric,
  part,
}: {
  metric: StatisticsMetric;
  part: StatisticsPartOut;
}) {
  const { t } = useTranslation();
  if (metric === StatisticsMetric.lookups && !part.hidden) {
    return <>{lookupPartName(part.key, t)}</>;
  }
  const key = partNameKey(metric, part);
  return <>{key ? t(key) : part.key}</>;
}

/** What a catalogue answered to a lookup, as the server suffixes its source. */
const LOOKUP_ANSWERS: ReadonlyMap<string, MessageKey> = new Map<
  string,
  MessageKey
>([
  ["found", "libraryStats.part.lookupFound"],
  ["failed", "libraryStats.part.lookupFailed"],
]);

/**
 * A part of the lookups figure: a catalogue asked, keyed by its source, or
 * what it found and where it failed, keyed `<source>.found` and
 * `<source>.failed`. A source this build has no name for, such as a catalogue
 * an admin typed in, is written as the server spells it.
 */
function lookupPartName(key: string, t: Translate): string {
  const dot = key.lastIndexOf(".");
  const answer = dot < 0 ? undefined : LOOKUP_ANSWERS.get(key.slice(dot + 1));
  const source = answer ? key.slice(0, dot) : key;
  // `hasOwn`: a source spelled like an `Object` member names no catalogue.
  const named = Object.hasOwn(ORIGIN_LABELS, source)
    ? t(ORIGIN_LABELS[source as keyof typeof ORIGIN_LABELS])
    : source;
  return answer ? t(answer, { catalogue: named }) : named;
}

/**
 * The message naming a part, if any: `NAMED_PARTS` never fall back to
 * `PARTS`. Their one hidden part is the groups too small to name, merged by
 * the server under a key that names none of them (owner, Q244).
 */
function partNameKey(
  metric: StatisticsMetric,
  { key: name, hidden }: StatisticsPartOut,
): MessageKey | undefined {
  if (hidden && NAMED_PARTS.has(metric))
    return "libraryStats.part.hiddenGroups";
  const own = METRIC_PARTS[metric]?.get(name);
  if (own || NAMED_PARTS.has(metric)) return own;
  return PARTS.get(name);
}
