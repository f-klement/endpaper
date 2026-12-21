import type { Messages } from "./en";

/**
 * German messages.
 *
 * Typed as `Messages`, so leaving a key out is a compile error. Without that,
 * a missing translation shows up as an English sentence in the middle of a
 * German page, which is exactly the sort of thing nobody notices until a guest
 * does.
 *
 * Two conventions here:
 *
 * * **No em dashes.** House style for all UI strings, and German typography
 *   uses them differently from English anyway.
 * * **No address, in either register.** German makes you choose between `du`
 *   and `Sie`, and this file chooses neither.
 *
 *   The file used to be `du` throughout, justified as "a household bookshelf,
 *   not a bank". That was right until library mode existed, at which point it
 *   was wrong for an institution: a German library addresses a Benutzer:in as
 *   `Sie`, and a catalogue written in `du` reads as careless. A formal overlay
 *   was built, measured at **82 of 888 strings**, and reviewed. **The owner
 *   retired it on 2026-09-03**: "rephrase the german version, so we dont need
 *   to keep two versions for the same language."
 *
 *   So **82** strings differ from the file the overlay was measured against.
 *   The same total, and deliberately not the same set: `public.noResultsHint`
 *   joins it, having been written in `Sie` and so needing no formal variant of
 *   its own, and `appearance.wallpaperSurprise` leaves it, being the one place
 *   the reader addresses the app rather than the other way round.
 *
 *   German has the machinery for it: the infinitive for every instruction ("Bitte die
 *   Ziffern prüfen"), `eigen-` for a possessive that carries weight ("Eigene
 *   Lektüre"), a plain article for one that does not ("Die Bibliothek konnte
 *   nicht geladen werden"), the passive and `lässt sich`, and `wer …` for a
 *   conditional about the reader.
 *
 *   **One string on screen does carry a `du` form, and it is not an
 *   exception.** `appearance.wallpaperSurprise` is "Überrasch mich": the
 *   reader addressing the app, not the app addressing the reader, and the
 *   rule here is about the second. Worth knowing because it is the one string
 *   that leans on the blind spot below rather than merely coexisting with it:
 *   no rule can see it, so nothing would stop it being changed to something
 *   the rule should catch.
 *
 *   **A string added here in `du` or `Sie` fails the build**, at
 *   `frontend/tests/i18n/de.test.ts`, which also carries the one exemption
 *   (the idiom "Mein und Dein", where `Dein` is a noun) and the blind spot
 *   nothing can close: an informal imperative is a bare verb stem and is
 *   homographic with a noun, so "Suche den Code" and "Suche läuft" cannot be
 *   told apart by any rule. That one still needs a reader.
 *
 *   The published catalogue is no longer an exception either. It addressed a
 *   visitor as `Sie` while the rest of the app said `du`; with one address
 *   free file it needs no rule of its own.
 */
export const de: Messages = {
  // ── Navigation und Rahmen ───────────────────────────────────────────────
  "nav.library": "Bibliothek",
  "nav.scan": "Scannen",
  "nav.loans": "Ausleihen",
  "nav.stats": "Statistik",
  "nav.settings": "Einstellungen",
  "nav.patrons": "Benutzer:innen",
  "nav.desk": "Ausleihtheke",
  "nav.deskWaiting": "Wartend: {count}",
  "nav.libraryStats": "Bibliotheksstatistik",
  "nav.menu": "Menü",
  "nav.menuFor": "Menü für {name}",
  "nav.switchAccount": "Konto wechseln",
  "nav.exportLibrary": "Bibliothek exportieren",
  "nav.exportFormat.csv": "Eine Tabelle mit allen Spalten",
  "nav.exportFormat.txt": "Reiner Text, ein Buch nach dem anderen",
  "nav.exportFormat.html": "Eine Webseite, die sich ohne Verbindung öffnet",
  "nav.exportFormat.marcxml":
    "MARC-Datensätze für das System einer anderen Bibliothek",
  "nav.logout": "Abmelden",
  "nav.returnToMyAccount": "Zurück zu meinem Konto",

  // ── Allgemein ───────────────────────────────────────────────────────────
  "common.cancel": "Abbrechen",
  "common.save": "Speichern",
  "common.saving": "Wird gespeichert...",
  "common.edit": "Bearbeiten",
  "common.delete": "Löschen",
  "common.done": "Fertig",
  "common.add": "Hinzufügen",
  "common.close": "Schließen",
  "common.undo": "Rückgängig",
  "common.back": "Zurück",
  "common.tryAgain": "Erneut versuchen",
  "common.loading": "Wird geladen...",
  "common.somethingWentWrong": "Etwas ist schiefgelaufen.",
  "common.cannotReachServer":
    "Der Server ist nicht erreichbar. Bitte die Verbindung prüfen und es erneut versuchen.",
  "common.selectAll": "Alle auswählen",
  "common.clearSelection": "Auswahl aufheben",
  "common.selectedCount": "{count} ausgewählt",

  // ── Lesestatus ──────────────────────────────────────────────────────────
  "status.unread": "Ungelesen",
  "status.want_to_read": "Möchte ich lesen",
  "status.reading": "Lese ich gerade",
  "status.read": "Gelesen",
  // Not a literal translation of "Did not finish". "Abgebrochen" is what a
  // German reader says about a book they gave up on, and it fits a pill.
  "status.did_not_finish": "Abgebrochen",
  "status.all": "Alle",
  "status.mine": "Mein Lesestatus",

  // ── Besitz ──────────────────────────────────────────────────────────────
  "ownership.owned": "Im Regal",
  "ownership.not_owned": "Nicht im Besitz",
  "ownership.unknown": "Nicht bestätigt",
  "ownership.withdrawn": "Ausgesondert",
  "ownership.lost": "Verloren",
  "ownership.licensed": "Lizenziertes E-Book",
  "ownership.label": "Besitz",
  "ownership.filterAll": "Beliebig",
  "ownership.explain":
    "Ob ein Exemplar wirklich hier steht. Unabhängig davon, ob es gelesen wurde.",
  "copyLoss.isLost":
    "Dieses Exemplar ist verloren. Wiedergefunden stellt es zurück ins Regal; eine als verloren gemeldete Ausleihe bleibt verloren.",
  "copyLoss.markLost": "Als verloren markieren",
  "copyLoss.markLostExplain":
    "Für ein Exemplar, das ohne Ausleihe im Regal fehlt. Ein ausgeliehenes Exemplar geht verloren, indem seine Ausleihe als verloren gemeldet wird.",
  "copyLoss.found": "Wiedergefunden",
  "copyLoss.foundTitle": "Dieses Exemplar wiedergefunden?",
  "copyLoss.foundExplain":
    "Das Exemplar kommt zurück ins Regal. Eine noch offene Ersatzgebühr darauf wird erlassen, eine bereits bezahlte wird zur fälligen Erstattung. Ein erneutes Markieren als verloren berechnet niemandem etwas.",
  "copyLoss.refused.copyOnLoan":
    "Dieses Exemplar ist ausgeliehen: stattdessen seine Ausleihe als verloren melden.",
  "copyLoss.refused.notOnTheShelf":
    "Nur ein Exemplar im Regal kann als verloren markiert werden.",
  "copyLoss.refused.notLost": "Dieses Exemplar ist nicht verloren.",
  "copyLoss.failed": "Das Exemplar konnte nicht geändert werden.",
  "ownership.confirmSelected": "Als im Regal markieren",
  "ownership.markNotOwned": "Als nicht im Besitz markieren",
  "ownership.bulkResult":
    "{updated} geändert, {unchanged} bereits gesetzt, {skipped} übersprungen.",
  "ownership.unconfirmedBanner":
    "Bei {count} Büchern ist nicht bestätigt, ob sie im Regal stehen.",
  "ownership.reviewThem": "Jetzt prüfen",

  "library.overdueBanner": "{count} Ausleihen sollten angemahnt werden.",
  "library.overdueBannerAction": "Ansehen",
  "library.channelBroken": "Nachrichten kommen über {channels} nicht an.",
  "library.channelBrokenAction": "Einstellungen prüfen",
  "library.vocabularyOffer":
    "Noch ist kein Schlagwortvokabular hier kopiert, daher fragt jede Schlagwortsuche die Quelle. Eine Kopie lässt sich in den Einstellungen unter Schlagwortvokabulare herunterladen.",
  "library.vocabularyOfferAction": "Einstellungen öffnen",
  "library.vocabularyOfferDismiss": "Ausblenden",
  "library.vocabularyLoading":
    "Ein Schlagwortvokabular wird gerade hierher kopiert. Der Fortschritt steht in den Einstellungen unter Schlagwortvokabulare.",
  "library.vocabularyLoadingAction": "Fortschritt anzeigen",

  // ── Bibliothek ──────────────────────────────────────────────────────────
  "library.title": "Bibliothek",
  "library.scanButton": "+ Scannen",
  "library.search": "Bücher suchen...",
  "library.searchLabel": "Bücher suchen",
  "library.sortLabel": "Bücher sortieren",
  "library.tags": "Schlagwörter",
  "library.clear": "Zurücksetzen",
  "library.loadMore": "Mehr laden",
  "library.noBooks": "Keine Bücher gefunden",
  "library.adjustFilters": "Es mit anderen Filtern versuchen",
  "library.scanFirstBook":
    "Einen Barcode scannen, um das erste Buch hinzuzufügen",
  "library.couldNotLoad": "Die Bibliothek konnte nicht geladen werden.",
  "library.select": "Auswählen",
  "library.viewLabel": "Darstellung der Bibliothek",
  "library.viewGrid": "Cover",
  "library.viewTable": "Tabelle",
  "library.viewList": "Liste",
  "library.loaned": "Verliehen",
  "library.originLabel": "Woher die Bücher kommen",
  "library.originAll": "Übernommen oder hinzugefügt",
  "library.originHarvested": "Übernommen",
  "library.originAdded": "Hier hinzugefügt",
  "library.harvestRun": "Übernahmelauf",

  "sort.title_asc": "Titel A bis Z",
  "sort.title_desc": "Titel Z bis A",
  "sort.author": "Autor",
  "sort.year_desc": "Jahr (neueste)",
  "sort.year_asc": "Jahr (älteste)",
  "sort.newest": "Zuletzt hinzugefügt",
  "sort.series": "Reihenfolge der Reihe",
  "sort.ddc": "DDC-Notation",
  "classification.section": "Klassifikation",
  "classification.filter": "Klassifikation",
  "classification.headings": "Schlagworte und Notationen",
  "classification.divisions": "DDC-Sachgruppe",
  "classification.noneOnBook": "Noch keine Klassifikation.",
  "classification.noneToFilter": "Noch kein Buch im Bestand tr\u00e4gt eine.",
  "classification.filterBy": "Nur B\u00fccher mit {heading} zeigen",
  "classification.scheme.ddc": "DDC",
  "classification.scheme.lcc": "Library of Congress",
  "classification.scheme.gnd": "GND",
  "classification.scheme.lcsh": "Schlagwort",
  "classification.kind.content": "Inhaltstyp",
  "classification.kind.carrier": "Datenträgertyp",
  "pendingHeadings.section": "Von einer Übernahme vorgeschlagen",
  "pendingHeadings.explain":
    "Ein übernommener Datensatz schlägt diese vor. Keiner davon gehört zum Buch, bevor er bestätigt ist.",
  "pendingHeadings.confirm": "Alle {count} bestätigen",
  "pendingHeadings.confirmOne": "Bestätigen",
  "pendingHeadings.discard": "Verwerfen",
  "pendingHeadings.discardConfirm":
    "Diese Vorschläge verwerfen? Eine spätere Übernahme desselben Datensatzes schlägt sie nicht noch einmal vor.",
  "pendingHeadings.discardConfirmOne":
    "Diesen Vorschlag verwerfen? Eine spätere Übernahme desselben Datensatzes schlägt ihn nicht noch einmal vor.",
  "headingField.section": "Schlagwort hinzufügen",
  "headingField.label": "Schlagwort suchen",
  "headingField.placeholder": "Den Anfang eines Schlagworts eingeben",
  "headingField.vocabulary": "Vokabular",
  "headingField.settingTitle": "Schlagwortfeld",
  "headingField.setting": "Schlagwörter aus den lokalen Vokabularen anbieten",
  "headingField.settingHint":
    "Bei einem Buch bietet ein Feld beim Tippen Schlagwörter aus einer geladenen Kopie eines Vokabulars an. Es liest nur die Kopie auf diesem Server.",
  "purchaseSuggestions.settingTitle": "Anschaffungsvorschläge",
  "purchaseSuggestions.setting":
    "Anschaffungsvorschläge von Benutzer:innen annehmen",
  "purchaseSuggestions.settingHint":
    "Angemeldete Benutzer:innen können zu Hause im eigenen Konto einen Titel zur Anschaffung vorschlagen. Das Personal nimmt jeden auf der Seite Pflege an, bestellt ihn oder lehnt ihn ab, und die Benutzer:in sieht, wie es um ihn steht.",
  "onlineLinks.section": "Verweise im Netz",
  "onlineLinks.relation.resource": "Die Ressource selbst",
  "onlineLinks.relation.version": "Eine Fassung davon",
  "onlineLinks.remove": "{link} entfernen",
  "onlineLinks.removeConfirm":
    "Den Verweis {link} entfernen? Ein erneuter Import des Datensatzes fügt ihn wieder hinzu.",
  "onlineLinks.relation.related": "Verwandt",
  "openAccess.section": "Freie Ausgabe im Netz",
  "openAccess.ask": "Nach einer freien Ausgabe im Netz suchen",
  "openAccess.asking": "Suche läuft…",
  "openAccess.askHint":
    "Schickt die ISBN dieses Buchs an Crossref und seine DOI an Unpaywall. Gespeichert wird erst, was unten gewählt wird.",
  "openAccess.noDoi": "Crossref verzeichnet keine DOI für dieses Buch.",
  "openAccess.doi": "Gefundene DOI: {doi}",
  "openAccess.doiKept": "DOI {doi}, schon an diesem Buch.",
  "openAccess.notAsked":
    "Unpaywall wurde nicht gefragt: Unter Einstellungen ist noch keine Kontaktadresse dafür gesetzt.",
  "openAccess.noCopy": "Unpaywall kennt keine freie Ausgabe.",
  "openAccess.linkKept": "schon ein Verweis an diesem Buch",
  "openAccess.keepDoi": "DOI übernehmen",
  "openAccess.keepLink": "Verweis übernehmen",
  "openAccess.keepBoth": "Beides übernehmen",
  "openAccess.failed":
    "Die Suche nach einer freien Ausgabe ist fehlgeschlagen.",

  // ── Buchdetails ─────────────────────────────────────────────────────────
  "book.uploadCover": "Cover hochladen",
  "book.refreshMetadata": "Angaben aktualisieren",
  "book.libraryLink": "In meiner Bibliothek finden",
  "book.refreshing": "Wird aktualisiert...",
  "book.by": "von {author}",
  "book.isbn": "ISBN: {isbn}",
  "book.pages": "{count} Seiten",
  "book.privateToggle": "Privat (nur für mich sichtbar)",
  "book.privateBadge": "Privat",
  "book.approvalCopyStaysPublic":
    "Ein Exemplar, das nur mit Freigabe durch Admins ausgeliehen wird, bleibt öffentlich. Admins können es vorher anders einordnen.",
  "book.description": "Beschreibung",
  "book.contentsNote": "Inhalt",
  "book.categories": "Kategorien",
  "book.notFound": "Buch nicht gefunden.",
  "book.remove": "In den Papierkorb",
  "book.movedToTrash": "In den Papierkorb verschoben.",
  "book.refused.onLoanTrash":
    "Dieses Exemplar ist verliehen und wurde nicht in den Papierkorb verschoben. Bitte erst zurückbuchen.",
  "book.descriptionShared":
    "Dieses Exemplar ist privat, aber seine Beschreibung (Titel, Autorin oder Autor und die übrigen Angaben) gilt auch für ein Exemplar, das andere sehen können. Sie lässt sich darum nur an einem öffentlichen Exemplar ändern, sofern es eines gibt; hier lassen sich nur die eigenen Angaben dieses Exemplars ändern.",
  "book.noTags": "Noch keine Schlagwörter",
  "book.addTag": "+ Hinzufügen",
  "book.removeTag": "{tag} entfernen",

  // ── Wie ein Shop ein Buch nennt ───────────────────────────────────────────
  "identifier.asin": "Amazon-Referenz: {value}",
  "identifier.google_books": "Google-Books-Referenz: {value}",
  "identifier.calibre_uuid": "Calibre-Referenz: {value}",
  "identifier.doi": "DOI: {value}",
  "identifier.other": "{scheme}-Referenz: {value}",
  "identifier.remove": "{identifier} entfernen",
  "identifier.removeConfirm":
    "{value} entfernen? Auf dieser Seite lässt sich die Angabe nicht wieder hinzufügen.",

  // ── Abschnitte der Buchdetails ──────────────────────────────────────────
  "section.reading": "Eigene Lektüre",
  "section.filing": "Dieses Exemplar einordnen",
  "section.copies": "Eigene Exemplare",
  "section.lending": "Dieses Exemplar verleihen",
  "section.writing": "Notizen und Zitate",
  "section.about": "Über dieses Buch",

  // ── Feldnamen ───────────────────────────────────────────────────────────
  "field.title": "Titel",
  "field.author": "Autor",
  "field.publisher": "Verlag",
  "field.year": "Erscheinungsjahr",
  "field.language": "Sprache",
  "field.pageCount": "Seitenzahl",
  "field.readingStatus": "Lesestatus",
  "field.rating": "Bewertung",
  "field.ownership": "Besitz",
  "field.addedBy": "Hinzugefügt von",
  "field.addedAt": "Hinzugefügt am",
  // "Signatur" ist der bibliothekarische Begriff für die Notation, unter der
  // ein Buch im Regal steht. Bewusst nicht "Regal": das ist `location.label`,
  // die freie Beschreibung, wo ein Buch in diesem Haushalt tatsächlich steht.
  "field.callNumber": "Signatur",
  "field.classification": "Schlagwörter",

  // ── Spalten der Tabelle wählen ──────────────────────────────────────────
  "columns.label": "Spalten",
  "columns.summary": "{shown} von {total}",
  "columns.reset": "Zurück zu den üblichen Spalten",
  "columns.alwaysShown": "Der Titel wird immer angezeigt.",

  // ── Ausklappbereich der Karte ───────────────────────────────────────────
  "card.details": "Details",
  "card.detailsFor": "Details zu {title}",

  // ── Zusätzliche Angaben ─────────────────────────────────────────────────
  "enrich.button": "Weitere Angaben suchen",
  "enrich.working": "Wird gesucht...",
  "enrich.updated": "Ergänzt: {fields}.",
  "enrich.nothingNew":
    "Nichts Neues gefunden. Die Angaben hier sind bereits vollständig.",
  "enrich.pickTitle": "Welche Ausgabe ist das?",
  "enrich.pickHint":
    "Die Ausgabe wählen, die vorliegt. Es werden nur leere Felder ergänzt, eigene Angaben bleiben stehen.",
  "enrich.proposedClassifications": "Vorgeschlagene Klassifikationen",
  "enrich.noClassifications": "Keine Klassifikationen vorgeschlagen.",
  "enrich.notFound": "Google Books hat keinen Eintrag zu diesem Buch.",
  "enrich.disabled":
    "Die Google Books Suche ist ausgeschaltet. Ein Administrator kann sie in den Einstellungen aktivieren.",
  "enrich.field.subtitle": "Untertitel",
  "enrich.field.author": "Autor",
  "enrich.field.publisher": "Verlag",
  "enrich.field.year": "Jahr",
  "enrich.field.description": "Beschreibung",
  "enrich.field.contents_note": "Inhalt",
  "enrich.field.page_count": "Seitenzahl",
  "enrich.field.language": "Sprache",
  "enrich.field.categories": "Kategorien",
  "enrich.field.cover_url": "Cover",
  "enrich.field.google_books_id": "Referenz",

  // ── Goodreads ───────────────────────────────────────────────────────────
  "goodreads.lookup": "Bei Goodreads nachschlagen",

  // ── Scannen ─────────────────────────────────────────────────────────────
  "scan.title": "Barcode scannen",
  "scan.pointAtBarcode": "Auf den Barcode richten",
  "scan.torch": "Kameralicht",
  "scan.holdFurtherBack":
    "Noch nichts erkannt? Das Buch weiter weg halten, damit die Kamera scharf stellt.",
  "scan.startScanning": "Scannen starten",
  "scan.stopScanning": "Scannen beenden",
  "scan.cameraIdle": "Die Kamera ist aus",
  "scan.cameraIdleHint":
    "Es wird nichts aufgezeichnet, die Kamera bleibt geschlossen, bis sie gestartet wird.",
  "scan.notABook":
    "{code} gelesen, das ist kein Buch-Barcode. Der gesuchte Code steht über der ISBN.",
  "scan.printed.open":
    "Barcode lässt sich nicht scannen? Die gedruckte Nummer lesen",
  "scan.printed.close": "Stattdessen den Barcode scannen",
  "scan.printed.aim":
    "Die ISBN-Zeile oder die Ziffern unter dem Barcode in den Rahmen bringen",
  "scan.printed.loading": "Texterkennung wird geladen...",
  "scan.printed.read": "Nummer lesen",
  "scan.printed.reading": "Wird gelesen...",
  "scan.printed.confirm":
    "Vor dem Nachschlagen mit der Nummer im Buch vergleichen.",
  "scan.printed.found": "ISBN {isbn} gelesen",
  "scan.printed.lookUp": "Nachschlagen",
  "scan.printed.misread":
    "{code} gelesen, aber die Prüfziffer stimmt nicht, also wurde eine Ziffer falsch gelesen. Das Buch ruhig und näher am Licht halten und erneut lesen.",
  "scan.printed.nothing":
    "Keine ISBN im Rahmen. Die Nummer im Rahmen ausrichten und erneut lesen.",
  "scan.printed.again": "Erneut lesen",
  "scan.printed.unavailable":
    "Die Texterkennung startet in diesem Browser nicht. Die ISBN bitte unten eintippen.",
  "scan.tryAgain": "Erneut versuchen",
  "scan.cameraUnavailable": "Kamera nicht verfügbar",
  "scan.cameraUnloaded":
    "Der Scanner wurde nicht geladen. Ein Neuladen der Seite holt ihn zurück; eine eingetippte ISBN funktioniert weiterhin.",
  "scan.orEnterManually": "Oder ISBN von Hand eingeben:",
  "scan.isbnLabel": "ISBN",
  "scan.lookUp": "Nachschlagen",
  "scan.lookingUp": "Buch wird gesucht...",
  "scan.invalidIsbn":
    "Das sieht nicht nach einer gültigen ISBN aus. Bitte die Ziffern prüfen und es erneut versuchen.",
  "scan.notFoundManual":
    "Keine Angaben zur ISBN {isbn} gefunden. Das Buch lässt sich trotzdem von Hand anlegen.",
  "scan.unansweredManual":
    "Kein Katalog hat zur ISBN {isbn} geantwortet. Das Buch lässt sich trotzdem von Hand anlegen.",
  "scan.addByHand": "Von Hand anlegen",
  "scan.titleRequired": "Titel *",
  "scan.titlePlaceholder": "Buchtitel",
  "scan.authorPlaceholder": "Name des Autors",
  "scan.couldNotAdd": "Das Buch konnte nicht hinzugefügt werden.",
  "scan.openTheOneWeHave": "Vorhandenes Exemplar öffnen",
  "scan.inTrash":
    "Liegt im Papierkorb und wurde nicht selbst hinzugefügt, deshalb wurde es nicht aufgenommen. Wird es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht, lässt es sich erneut hinzufügen.",
  "scan.alreadyHeldIsbn":
    "Dieses Buch ist schon in der Bibliothek: gleiche ISBN.",
  "scan.alreadyHeldTitleAuthor":
    "Möglicherweise dasselbe Buch: eines in der Bibliothek hat diesen Titel und Autor.",
  "scan.authorField": "Autor",
  "scan.addCover": "Coverfoto hinzufügen (optional)",
  "scan.replaceCover": "Coverfoto ersetzen (optional)",
  "scan.privateBook": "Privat (nur für mich sichtbar)",
  "scan.addToLibrary": "Zur Bibliothek hinzufügen",
  "scan.adding": "Wird hinzugefügt...",
  "scan.tagsSelected": "({count} ausgewählt)",

  // ── Suche (Google Books, bevor ein Buch existiert) ──────────────────────
  "search.orSearchByTitle": "Oder nach Titel suchen:",
  "search.placeholder": "Titel, Autor oder beides",
  "search.label": "Nach Titel oder Autor suchen",
  "search.button": "Suchen",
  "search.searching": "Suche läuft...",
  "search.noResults":
    "Keine Treffer. Weniger Wörter versuchen, oder das Buch von Hand eintragen.",
  "search.pickHint":
    "Einen Treffer auswählen, um die Angaben zu übernehmen. Gespeichert wird erst nach dem Bestätigen.",
  "search.withoutKey":
    "Es wird Open Library durchsucht. Ein Google-Books-Schlüssel ergänzt Beschreibungen und Genres.",
  "search.slow.offer":
    "{names} sind langsamer, als eine schnelle Suche warten kann.",
  "search.slow.button": "Gründlicher suchen",
  "search.slow.done": "Alle Kataloge wurden gefragt.",
  "search.slow.busy":
    "Es läuft immer nur eine lange Suche gleichzeitig. Bitte gleich noch einmal versuchen.",
  "search.slow.nothingAsked":
    "Es wurde nichts durchsucht. Jeder Katalog, den diese Bibliothek eingeschaltet hat, ist ein langsamer.",
  "search.source.from": "Quelle: {names}",
  "search.narrow.title": "Nur einige Kataloge fragen",
  "search.narrow.chosen": "Es werden nur {names} gefragt",
  "search.narrow.lookupHint":
    "Für die nächste gescannte oder eingegebene ISBN. Ist nichts angekreuzt, wird jeder Katalog gefragt.",
  "search.narrow.searchHint":
    "Nur für die nächste Suche. Ist nichts angekreuzt, wird jeder Katalog gefragt.",
  "search.narrow.asked": "Es wurden nur {names} gefragt.",
  "search.narrow.refused":
    "Die Kataloge, die diese Bibliothek fragt, haben sich geändert, daher wurde nichts gefragt. Die angebotene Auswahl ist jetzt aktuell.",

  // ── Ausleihen ───────────────────────────────────────────────────────────
  "loans.title": "Ausleihen",
  "loans.showAll": "Alle anzeigen",
  "loans.activeOnly": "Nur laufende",
  "loans.none": "Keine Ausleihen",
  "loans.noneActive": "Keine laufenden Ausleihen",
  "loans.allAccountedFor": "Alle Bücher sind da",
  "loans.loanedToBy": "Verliehen an {to} von {by}",
  "loans.loanedToExternalBy": "Verliehen an {name} (ohne Konto) von {by}",
  "loans.returnedOn": "Zurück am {date}",
  "loans.lostOn": "Verloren am {date}",
  "loans.lost": "Verloren",
  "loans.claimedOn": "Als zurückgegeben gemeldet am {date}",
  "loans.declareLost": "Als verloren melden",
  "loans.claimReturned": "Rückgabe gemeldet",
  "loans.withdrawClaim": "Meldung zurücknehmen",
  "loans.declareLostTitle": "Diese Ausleihe als verloren melden?",
  "loans.declareLostExplain":
    "Die Ausleihe wird als verloren geschlossen, und das Exemplar fehlt im Regal, bis es gefunden wird. Die Ausleihe an Benutzer:innen wird nach den Gebühren der Bibliothek berechnet.",
  "loans.claimTitle": "Als zurückgegeben melden?",
  "loans.claimExplain":
    "Die Ausleihe bleibt offen und zählt weiter zu den Ausleihen der Person, wird aber nicht mehr gemahnt, und die Verspätung endet heute. Eine Rückgabe, eine Verlustmeldung oder das Zurücknehmen der Meldung beendet sie.",
  "loans.refused.notOut":
    "Diese Ausleihe ist schon geschlossen, oder das Exemplar hat sich geändert.",
  "loans.refused.claimed":
    "Diese Ausleihe ist schon als zurückgegeben gemeldet.",
  "loans.refused.notClaimed": "Für diese Ausleihe liegt keine Meldung vor.",
  "loans.refused.feesNotInForce":
    "Berechnet wird nur eine Ausleihe an Benutzer:innen, und nur solange Gebühren gelten.",
  "loans.replacement": "Ersatz in {currency}",
  "loans.replacementFromPrice": "Aus dem Kaufpreis des Exemplars.",
  "loans.replacementFromDefault": "Der Standardersatz der Bibliothek.",
  "loans.replacementNone":
    "Von selbst wird nichts berechnet: Das Exemplar hat keinen Preis in dieser Währung und die Bibliothek keinen Standardersatz, oder die Benutzer:in zahlt keine Gebühren. Ein eingegebener Betrag wird berechnet.",
  "loans.replacementTyped": "Berechnet wie eingegeben.",
  "loans.replacementCleared": "Es wird kein Ersatz berechnet.",
  "loans.processingBeside": "Dazu eine Bearbeitungsgebühr von {amount}.",
  "loans.replacementUnread":
    "Der Betrag konnte nicht gelesen werden; berechnet wird der ermittelte Betrag.",
  "loans.lossFailed": "Die Ausleihe konnte nicht geändert werden.",
  "loans.lentPastLimit": "Von {by} über das Ausleihlimit hinaus verliehen",
  "loans.markReturned": "Als zurück markieren",
  "loans.updating": "Wird aktualisiert...",
  "loans.management": "Ausleihe verwalten",
  "loans.loanTo": "Verleihen an...",
  "loans.loanToLabel": "Ausleihen an",
  "loans.loanButton": "Verleihen",
  "loans.askForApproval": "Freigabe anfragen",
  "loans.markAsReturned": "Als zurückgegeben markieren",
  "loans.badge": "Verliehen an {name}",
  "loans.badgeExternal": "Verliehen an {name}, ohne Konto hier",
  "loans.borrowerMember": "Ein Mitglied",
  "loans.borrowerExternal": "Jemand anderes",
  "loans.borrowerKind": "Wer leiht es aus",
  "loans.externalNameLabel": "Name der Person",
  "loans.externalNamePlaceholder": "Wer hat es",
  "loans.couldNotLoad": "Die Ausleihen konnten nicht geladen werden.",
  "loanRequests.title": "Warten auf Freigabe",
  "loanRequests.couldNotLoad": "Die Anfragen konnten nicht geladen werden.",
  "loanRequests.pending": "Wartet auf die Freigabe durch Admins.",
  "loanRequests.approved": "Freigegeben und ausgeliehen.",
  "loanRequests.beingFetched": "Freigegeben, wird geholt.",
  "loanRequests.readyForPickup": "Freigegeben und an der Ausleihe abholbereit.",
  "loanRequests.pickupCancelled":
    "Freigegeben, aber die Abholung wurde storniert.",
  "loanRequests.pickupLapsed": "Freigegeben, aber nicht rechtzeitig abgeholt.",
  "loanRequests.pickupNotFound":
    "Freigegeben, aber das Exemplar war nicht im Regal.",
  "loanRequests.declined": "Von Admins abgelehnt.",
  "loanRequests.cancelled": "Zurückgezogen.",
  "loanRequests.askedBy": "Angefragt von {name}",
  "loanRequests.for": "Für {name}",
  "loanRequests.forPatron": "Für eine angemeldete Person",
  "loanRequests.closed":
    "Diese Anfrage ist bereits beantwortet oder zurückgezogen.",
  "loanRequests.copyTaken":
    "Dieses Exemplar ist ausgeliehen oder für eine andere Abholung zurückgelegt und kann jetzt nicht freigegeben werden.",
  "loanRequests.heldForAnother":
    "Dieses Exemplar ist für eine andere Person zurückgelegt und kann jetzt nicht freigegeben werden.",
  "loanRequests.approveNotForLoan":
    "Dieses Exemplar ist nicht ausleihbar. Ein zweites Freigeben legt es trotzdem zur Abholung zurück.",
  "loanRequests.approve": "Freigeben",
  "loanRequests.decline": "Ablehnen",
  "loanRequests.cancel": "Anfrage zurückziehen",

  // ── Notizen ─────────────────────────────────────────────────────────────
  "notes.title": "Notizen",
  "notes.none": "Noch keine Notizen",
  "notes.placeholder": "Notiz hinzufügen...",
  "notes.addLabel": "Notiz hinzufügen",
  "notes.editLabel": "Notiz bearbeiten",
  // "Nur für mich sichtbar" is `book.privateToggle`'s own wording, kept
  // verbatim so privacy reads the same on a note as on a book.
  //
  // The hint is address free like the rest of this file: "hier hinzugefügte
  // Notizen" carries the "here" without a `du` or a `Sie` to own it.
  "notes.privateBadge": "Nur für mich sichtbar",
  "notes.sharedHint":
    "Hier hinzugefügte Notizen sind für alle Mitglieder sichtbar, die dieses Buch sehen können.",

  // ── Custom fields ───────────────────────────────────────────────────────
  "customFields.title": "Eigene Felder",
  "customFields.explain":
    "Angaben zu einem Buch, für die Endpaper keinen Platz hat, zum Beispiel ein Link auf dasselbe Buch in einer anderen App.",
  "customFields.none": "Noch keine eigenen Felder",
  "customFields.nameLabel": "Feldname",
  "customFields.namePlaceholder": "Calibre-web",
  "customFields.kindLabel": "Was darin steht",
  "customFields.kindText": "Text",
  "customFields.kindUrl": "Ein Weblink",
  "customFields.addButton": "Feld hinzufügen",
  "customFields.renameLabel": "Neuer Name für {name}",
  "customFields.deleteConfirm":
    "{name} löschen? Der Eintrag wird bei jedem Buch entfernt und lässt sich nicht wiederherstellen.",
  "customFields.bookNone": "Noch nichts eingetragen",
  "customFields.editButton": "Angaben bearbeiten",
  "customFields.valuePlaceholder": "Leer lassen, um zu löschen",
  "customFields.opensElsewhere": "Öffnet in einem neuen Tab",
  "patronFields.title": "Angaben zu Benutzer:innen",
  "patronFields.explain":
    "Angaben, die die Bibliothek zu allen Benutzer:innen führt, über die Felder von Endpaper hinaus. Jede ist eine Zeile Text und wird im Formular der Benutzer:innen eingetragen.",
  "patronFields.none": "Noch keine Angaben festgelegt",
  "patronFields.nameLabel": "Name der Angabe",
  "patronFields.namePlaceholder": "Schulklasse",
  "patronFields.addButton": "Angabe hinzufügen",
  "patronFields.renameLabel": "Neuer Name für {name}",
  "patronFields.deleteConfirm":
    "{name} löschen? Der Eintrag wird bei allen Benutzer:innen entfernt und lässt sich nicht wiederherstellen.",
  "patronFields.refused.nameTaken":
    "Eine andere Angabe trägt schon diesen Namen.",
  "patronFields.refused.full":
    "Mehr Angaben lassen sich nicht festlegen. Bitte erst eine löschen.",

  // ── Klassifikationen ────────────────────────────────────────────────────
  "schemes.title": "Klassifikationen",
  "schemes.explain":
    "Die Klassifikationen, aus denen die Einordnung eines Buches stammen kann. Eine eigene lässt sich hinzufügen, um nach einer Klassifikation zu katalogisieren, die Endpaper nicht kennt; wie deren Nummern sortiert werden, wird dabei einmal festgelegt.",
  "schemes.codeLabel": "Kürzel",
  "schemes.nameLabel": "Name",
  "schemes.ruleLabel": "Sortiert wie",
  "schemes.ruleGeneric": "Einfacher Text",
  "schemes.ruleDewey": "Dewey",
  "schemes.ruleLcc": "Library of Congress",
  "schemes.addButton": "Klassifikation hinzufügen",
  "schemes.renameLabel": "Neuer Name für {name}",
  "schemes.deleteConfirm":
    "{name} löschen? Das lässt sich nicht rückgängig machen.",
  "schemes.inUse":
    "{count} sichtbare Bücher verwenden diese Klassifikation noch, daher lässt sie sich nicht löschen.",
  "schemes.inUseOne":
    "1 sichtbares Buch verwendet diese Klassifikation noch, daher lässt sie sich nicht löschen.",
  "schemes.inUseUnseen":
    "Nicht sichtbare Bücher verwenden diese Klassifikation noch, daher lässt sie sich nicht löschen.",

  // ── Schlagwortvokabulare ────────────────────────────────────────────────
  "vocabularies.title": "Schlagwortvokabulare",
  "vocabularies.explain":
    "Eine lokale Kopie eines Vokabulars beantwortet Schlagwortsuchen, ohne jedes Mal die Quelle zu fragen. Bis eine Kopie heruntergeladen ist, und während des Herunterladens, fragen Suchen die Quelle direkt.",
  "vocabularies.download": "Herunterladen",
  "vocabularies.refresh": "Aktualisieren",
  "vocabularies.licence": "Lizenz: {licence}",
  "vocabularies.licenceNone": "Keine Lizenz angegeben",
  "vocabularies.notCopyable":
    "Die Lizenz erlaubt keine lokale Kopie, daher fragen Suchen immer die Quelle direkt.",
  "vocabularies.notLoaded":
    "Noch nicht heruntergeladen. Suchen fragen die Quelle direkt.",
  "vocabularies.fetched": "Abgerufen am {date}, {count} Einträge.",
  "vocabularies.released": "Von der Quelle veröffentlicht am {date}.",
  "vocabularies.releasedUnknown":
    "Die Quelle nennt kein Veröffentlichungsdatum.",
  "vocabularies.phaseQueued": "Wartet auf den Start",
  "vocabularies.phaseFetching": "Wird heruntergeladen",
  "vocabularies.phaseConverting": "Wird umgewandelt",
  "vocabularies.phaseLoading": "Wird geladen",
  "vocabularies.phaseFailed": "Das letzte Herunterladen ist fehlgeschlagen.",
  "vocabularies.phasePercent": "{phase}: {percent} %",
  "vocabularies.failedBecause":
    "Das letzte Herunterladen ist fehlgeschlagen: {error}",

  // ── Zitate ──────────────────────────────────────────────────────────────
  "quotes.title": "Zitate",
  "quotes.none": "Noch keine Zitate",
  "quotes.placeholder": "Eine Stelle abschreiben...",
  "quotes.addLabel": "Die Stelle",
  "quotes.editLabel": "Zitat bearbeiten",
  "quotes.addButton": "Zitat hinzufügen",
  "quotes.pageLabel": "Seite, auf der das Zitat steht",
  "quotes.editPageLabel": "Seite des Zitats bearbeiten",
  "quotes.pagePlaceholder": "Seite",
  "quotes.noteLabel": "Anmerkung dazu",
  "quotes.editNoteLabel": "Anmerkung bearbeiten",
  "quotes.notePlaceholder": "Warum gerade dieses (optional)",
  "quotes.onPage": "S. {page}",
  "quotes.empty": "Noch keine Zitate gespeichert",
  "quotes.emptyHint":
    "Ein Buch öffnen und eine Stelle abschreiben, die bleiben soll.",
  "quotes.couldNotLoad": "Die Zitate konnten nicht geladen werden.",
  "quotes.pagination": "Zitatseiten",
  "quotes.pageOf": "Seite {page} von {of}",
  "quotes.previous": "Zurück",
  "quotes.next": "Weiter",

  // ── Statistik ───────────────────────────────────────────────────────────
  "stats.title": "Sammlung in Zahlen",
  "stats.booksInLibrary": "Bücher in der Bibliothek",
  "stats.byMember": "Hinzugefügt nach Person",
  "stats.byType": "Nach Art",
  "stats.byGenre": "Nach Genre",
  "stats.byAge": "Nach Alter",
  "stats.byCustomTag": "Nach freien Schlagwörtern",
  "stats.byCollection": "Nach Sammlung",
  "stats.finishedByMonth": "Gelesen, nach Monat",
  "stats.finishedTotal": "Bücher gelesen",
  "stats.pagesByMonth":
    "Gelesene Seiten, nach Monat (nach Seiten erfasste Bücher)",

  "stats.averageRating": "Durchschnitt aus {count} Bewertungen",
  "stats.overTime": "Hinzugefügt im Zeitverlauf",
  "stats.couldNotLoad": "Die Statistik konnte nicht geladen werden.",
  "stats.loading": "Statistik wird geladen",
  "libraryStats.title": "Bibliotheksstatistik",
  "libraryStats.cashUpLink": "Kassenabschluss eines Tages",
  "cashUp.title": "Kassenabschluss",
  "cashUp.back": "Zurück zur Statistik",
  "cashUp.day": "Tag",
  "cashUp.print": "Drucken",
  "cashUp.loading": "Kassenabschluss wird geladen",
  "cashUp.couldNotLoad": "Der Kassenabschluss konnte nicht geladen werden.",
  "cashUp.noCurrency":
    "Keine Währung gewählt, daher werden keine Gebühren eingenommen.",
  "cashUp.taken": "Ausgestellte Quittungen",
  "cashUp.voided": "Stornierte Quittungen",
  "cashUp.totals": "Summen je Kasse",
  "cashUp.none": "Keine.",
  "cashUp.receipt": "Nr.",
  "cashUp.time": "Ausgestellt",
  "cashUp.method": "Bezahlt mit",
  "cashUp.till": "Kasse",
  "cashUp.total": "Betrag",
  "cashUp.voidedAt": "Storniert",
  "cashUp.takenTotal": "Eingenommen",
  "cashUp.voidedTotal": "Storniert",
  "cashUp.net": "Netto",
  "cashUp.refunded": "Erstattungen",
  "cashUp.refundsVoided": "Stornierte Erstattungen",
  "cashUp.refundedTotal": "Erstattet",
  "cashUp.givenAt": "Erstattet am",
  "cashUp.givenAs": "Erstattet als",
  "cashUp.till.desk": "Theke",
  "cashUp.till.station": "Station",
  // The yearly return (A9): the DBS and ISO 2789 sheets, and how the stock is sorted.
  "libraryStats.yearlyReturnLink": "Jahresstatistik",
  "yearlyReturn.title": "Jahresstatistik {year}",
  "yearlyReturn.back": "Zurück zur Statistik",
  "yearlyReturn.year": "Jahr",
  "yearlyReturn.print": "Drucken",
  "yearlyReturn.download": "CSV herunterladen",
  "yearlyReturn.loading": "Die Jahresstatistik wird geladen",
  "yearlyReturn.couldNotLoad":
    "Die Jahresstatistik konnte nicht geladen werden.",
  "yearlyReturn.refused": "Der Wert wurde nicht gespeichert.",
  "yearlyReturn.edition":
    "Die Deutsche Bibliotheksstatistik nach dem DBS Fragebogen {edition} und das Kernblatt nach ISO 2789.",
  "yearlyReturn.draft": "Das Jahr ist noch nicht vorbei, dies ist ein Entwurf.",
  "yearlyReturn.position": "Nr.",
  "yearlyReturn.line": "Frage",
  "yearlyReturn.value": "Wert",
  "yearlyReturn.unit": "Einheit",
  "yearlyReturn.mark": "Herkunft",
  "yearlyReturn.entry": "Eintragen",
  "yearlyReturn.enterFor": "Wert für {line}",
  "yearlyReturn.clearFor": "Den eingetragenen Wert für {line} entfernen",
  "yearlyReturn.save": "Speichern",
  "yearlyReturn.clear": "Entfernen",
  "yearlyReturn.repeats": "Wiederholt die DBS Frage",
  "yearlyReturn.computedWas": "berechnet {value}",
  "yearlyReturn.partial": "unvollständig",
  "yearlyReturn.unmarked.title":
    "Die Fragen 24 und 25 sind unvollständig: Für diese Sammlungen ist nicht angegeben, ob sie Kinder und Jugendliteratur enthalten. Vor der Abgabe für jede unten angeben, ob sie es tut.",
  "yearlyReturn.unmarked.deleted":
    "Eine inzwischen gelöschte Sammlung, die sich nicht mehr angeben lässt: die Fragen 24 und 25 von Hand eintragen",
  "yearlyReturn.yes": "Ja",
  "yearlyReturn.no": "Nein",
  "yearlyReturn.csv.sheet": "Bogen",
  "yearlyReturn.sheet.dbs": "Deutsche Bibliotheksstatistik (DBS)",
  "yearlyReturn.sheet.iso": "Kernblatt nach ISO 2789",
  "yearlyReturn.section.I": "Allgemeine Angaben",
  "yearlyReturn.section.II": "Benutzer, Besuche",
  "yearlyReturn.section.III": "Medienangebot, Mediennutzung",
  "yearlyReturn.section.IV": "Ausgaben, Finanzen",
  "yearlyReturn.section.V": "Personal",
  "yearlyReturn.section.VI": "Service, Dienstleistungen, Sonstiges",
  "yearlyReturn.mark.computed": "Berechnet",
  "yearlyReturn.mark.entered": "Eingetragen",
  "yearlyReturn.mark.notAvailable": "Nicht verfügbar",
  "yearlyReturn.why.byHand": "Von Hand einzutragen",
  "yearlyReturn.why.noYearEnd": "Zum Jahresende wurde kein Bestand erfasst",
  "yearlyReturn.why.notCounted": "Noch nicht gezählt, von Hand einzutragen",
  "yearlyReturn.unit.count": "Anzahl",
  "yearlyReturn.unit.hours": "Stunden",
  "yearlyReturn.unit.money": "Betrag",
  "yearlyReturn.unit.squareMetres": "Quadratmeter",
  "yearlyReturn.unit.fte": "Vollzeitäquivalente",
  "yearlyReturn.unit.yesNo": "Ja oder nein",
  "yearlyReturn.mappings.title": "Wie der Bestand zugeordnet wird",
  "yearlyReturn.mappings.hint":
    "Für jede Sammlung angeben, ob sie Kinder und Jugendliteratur enthält; Exemplare an einem als Magazin markierten Standort zählen als Magazinbestand, getrennt von der Freihand.",
  "yearlyReturn.mappings.loading": "Die Zuordnung wird geladen",
  "yearlyReturn.mappings.couldNotLoad":
    "Die Zuordnung konnte nicht geladen werden.",
  "yearlyReturn.mappings.refused": "Die Änderung wurde nicht gespeichert.",
  "yearlyReturn.mappings.collections": "Kinder und Jugendliteratur",
  "yearlyReturn.mappings.places": "Magazin",
  "yearlyReturn.mappings.noCollections": "Noch keine Sammlung.",
  "yearlyReturn.mappings.unmarked": "Noch nicht angegeben",
  "yearlyReturn.mappings.children": "Kinder und Jugendliteratur",
  "yearlyReturn.mappings.notChildren": "Keine Kinder und Jugendliteratur",
  "yearlyReturn.mappings.noPlaces": "Noch kein Exemplar hat einen Standort.",
  "yearlyReturn.mappings.place": "{place}, {copies} Exemplare",
  "yearlyReturn.line.population": "Einwohnerzahl des Bibliotheksortes",
  "yearlyReturn.line.libraries": "Zahl der Bibliotheken",
  "yearlyReturn.line.branches": "darunter Zweigstellen",
  "yearlyReturn.line.mobile": "darunter Fahrbibliotheken",
  "yearlyReturn.line.service_points":
    "Zahl der externen Dienstleistungsstellen",
  "yearlyReturn.line.floor_area": "Publikumsfläche",
  "yearlyReturn.line.main_floor_area":
    "darunter Publikumsfläche der Hauptstelle",
  "yearlyReturn.line.yearly_hours":
    "Jahresöffnungsstunden mit Bibliothekspersonal",
  "yearlyReturn.line.yearly_hours_open_library":
    "Jahresöffnungsstunden Open Library",
  "yearlyReturn.line.click_and_collect":
    "Click and Collect, Abhol oder Lieferdienste",
  "yearlyReturn.line.weekly_hours":
    "Wochenöffnungsstunden der Hauptstelle mit Bibliothekspersonal",
  "yearlyReturn.line.weekly_hours_open_library":
    "Wochenöffnungsstunden der Hauptstelle Open Library",
  "yearlyReturn.line.visits": "Besuche",
  "yearlyReturn.line.stock": "Physische Medien insgesamt",
  "yearlyReturn.line.loans": "Entleihungen insgesamt",
  "yearlyReturn.line.physical_loans": "Entleihungen physischer Medien",
  "yearlyReturn.line.open_access": "Medien in Freihandaufstellung",
  "yearlyReturn.line.open_access_loans":
    "Entleihungen aus Freihand und E Medien",
  "yearlyReturn.line.closed_stacks": "Magazinbestand",
  "yearlyReturn.line.print": "Printmedien in Freihand",
  "yearlyReturn.line.print_loans": "Entleihungen von Printmedien",
  "yearlyReturn.line.children": "darunter Kinder und Jugendliteratur",
  "yearlyReturn.line.children_loans":
    "darunter Entleihungen von Kinder und Jugendliteratur",
  "yearlyReturn.line.non_print": "Non Prints in Freihand",
  "yearlyReturn.line.non_print_loans": "Entleihungen von Non Prints",
  "yearlyReturn.line.e_media": "E Medien der Bibliothek",
  "yearlyReturn.line.e_media_consortium": "E Medien des Verbunds",
  "yearlyReturn.line.e_loans": "Entleihungen von E Medien",
  "yearlyReturn.line.additions": "Zugang ohne E Medien",
  "yearlyReturn.line.donations": "darunter geschenkte Medien",
  "yearlyReturn.line.platforms":
    "Lizenzierte virtuelle Plattformen, Dienste und Datenbanken",
  "yearlyReturn.line.virtual_use": "Nutzung virtueller Angebote",
  "yearlyReturn.line.print_subscriptions": "Laufende Abonnements in Printform",
  "yearlyReturn.line.electronic_subscriptions":
    "Laufende Abonnements in elektronischer Form",
  "yearlyReturn.line.exchange_stock": "Austausch oder Blockbestände genutzt",
  "yearlyReturn.line.interlibrary_received":
    "Bestellungen im nehmenden Leihverkehr",
  "yearlyReturn.line.interlibrary_given":
    "Bestellungen im gebenden Leihverkehr",
  "yearlyReturn.line.running_costs": "Ausgaben insgesamt",
  "yearlyReturn.line.acquisitions": "Ausgaben für Erwerbung",
  "yearlyReturn.line.virtual_acquisitions":
    "darunter Lizenzen für virtuelle Medien",
  "yearlyReturn.line.staff_costs": "Ausgaben für Personal",
  "yearlyReturn.line.other_costs": "Sonstige laufende Ausgaben",
  "yearlyReturn.line.investment": "Einmalige Investitionen",
  "yearlyReturn.line.total_costs": "Gesamtausgaben",
  "yearlyReturn.line.own_funds": "Ausgaben des Trägers (Eigenmittel)",
  "yearlyReturn.line.third_party_funds": "Drittmittel insgesamt",
  "yearlyReturn.line.funding_eu": "Drittmittel: Europäische Union",
  "yearlyReturn.line.funding_federal": "Drittmittel: Bund",
  "yearlyReturn.line.funding_state": "Drittmittel: Land",
  "yearlyReturn.line.funding_district": "Drittmittel: Landkreis",
  "yearlyReturn.line.funding_church": "Drittmittel: Bistum oder Landeskirche",
  "yearlyReturn.line.funding_other": "Drittmittel: sonstige",
  "yearlyReturn.line.own_income": "Eigene Einnahmen",
  "yearlyReturn.line.fee_income":
    "Einnahmen aus Gebühren, zu den eigenen Einnahmen",
  "yearlyReturn.line.annual_fee": "Jahresgebühr",
  "yearlyReturn.line.posts": "Stellen laut Stellenplan",
  "yearlyReturn.line.employed": "Zahl der beschäftigten Personen",
  "yearlyReturn.line.staff_fte": "Personalkapazität aller Beschäftigten",
  "yearlyReturn.line.librarians": "Fachbibliothekare",
  "yearlyReturn.line.library_assistants":
    "Fachangestellte und Bibliotheksassistenten",
  "yearlyReturn.line.funded_staff": "Mitarbeiter aus Förderprogrammen",
  "yearlyReturn.line.other_staff": "Weiteres Personal",
  "yearlyReturn.line.volunteers": "Ehrenamtlich tätige Personen",
  "yearlyReturn.line.volunteer_fte": "Personalkapazität der Ehrenamtlichen",
  "yearlyReturn.line.trainees": "Auszubildende",
  "yearlyReturn.line.training_hours": "Fortbildungsstunden der Mitarbeiter",
  "yearlyReturn.line.workplaces": "Benutzerarbeitsplätze insgesamt",
  "yearlyReturn.line.computer_workplaces": "darunter Computerarbeitsplätze",
  "yearlyReturn.line.internet_terminals":
    "darunter öffentliche Internetterminals",
  "yearlyReturn.line.homepage": "Bibliothekshomepage",
  "yearlyReturn.line.web_catalogue": "Web OPAC",
  "yearlyReturn.line.interactive_services": "Interaktive Funktionen",
  "yearlyReturn.line.social_web": "Socialweb Angebote",
  "yearlyReturn.line.email_enquiries": "Auskunftsdienst per E Mail",
  "yearlyReturn.line.virtual_stock": "Virtuelle Bestände",
  "yearlyReturn.line.information_services": "Aktive Informationsdienste",
  "yearlyReturn.line.wifi": "WLAN",
  "yearlyReturn.line.social_work": "Soziale Bibliotheksarbeit",
  "yearlyReturn.line.partners": "Anzahl der Kooperationspartner",
  "yearlyReturn.line.written_partnerships": "darunter schriftlich vereinbart",
  "yearlyReturn.line.events":
    "Führungen, Veranstaltungen, Ausstellungen insgesamt",
  "yearlyReturn.line.online_events": "darunter Online Veranstaltungen",
  "yearlyReturn.line.introductions": "Einführungen in die Bibliotheksbenutzung",
  "yearlyReturn.line.children_events":
    "Veranstaltungen für Kinder und Jugendliche",
  "yearlyReturn.line.adult_events": "Veranstaltungen für Erwachsene",
  "yearlyReturn.line.exhibitions": "Ausstellungen",
  "yearlyReturn.line.other_events": "Sonstige Veranstaltungen",
  "yearlyReturn.line.event_attendance": "Besuche bei Veranstaltungen",
  "yearlyReturn.line.online_attendance":
    "davon Besuche von Online Veranstaltungen",
  "yearlyReturn.line.school_libraries": "Betreuung von Schulbibliotheken",
  "yearlyReturn.line.administration_libraries":
    "Betreuung von Verwaltungsbibliotheken",
  "yearlyReturn.line.contracted_services":
    "Sonstige vertraglich geregelte Dienstleistungen",
  "yearlyReturn.line.rfid": "RFID Verbuchung",
  "yearlyReturn.line.mobile_devices": "Mobile Endgeräte",
  "yearlyReturn.line.friends": "Förderverein oder Freundeskreis",
  "yearlyReturn.line.iso_loans": "Erstausleihen",
  "yearlyReturn.line.iso_renewals": "Verlängerungen",
  "yearlyReturn.line.iso_active_users": "Aktive Nutzer",
  "yearlyReturn.line.iso_visits": "Besuche",
  "yearlyReturn.line.iso_in_house_use": "Präsenznutzung",
  "yearlyReturn.line.iso_additions": "Zugang",
  "yearlyReturn.line.iso_withdrawals": "Abgang",
  "yearlyReturn.line.iso_stock": "Bestand",
  "libraryStats.loading": "Statistik wird geladen",
  "libraryStats.couldNotLoad": "Die Statistik konnte nicht geladen werden.",
  "libraryStats.chooseDays": "Ersten und letzten Tag wählen.",
  "libraryStats.periodLabel": "Zeitraum",
  "libraryStats.period.day": "Tag",
  "libraryStats.period.week": "Woche",
  "libraryStats.period.month": "Monat",
  "libraryStats.period.quarter": "Quartal",
  "libraryStats.period.year": "Jahr",
  "libraryStats.period.custom": "Frei gewählt",
  "libraryStats.comparisonLabel": "Verglichen mit",
  "libraryStats.comparison.previous": "dem Zeitraum davor",
  "libraryStats.comparison.lastYear": "demselben Zeitraum im Vorjahr",
  "libraryStats.comparison.none": "nichts",
  "libraryStats.to": "bis",
  "libraryStats.from": "Von",
  "libraryStats.until": "Bis",
  "libraryStats.earlier": "Früher",
  "libraryStats.later": "Später",
  "libraryStats.change": "{change} gegenüber dem Vergleich",
  "libraryStats.changePoints": "{change} Prozentpunkte gegenüber dem Vergleich",
  "libraryStats.partial":
    "Kann zu niedrig sein: Ausleihen, die älter als die Aufbewahrungsfrist sind, werden nicht mehr gespeichert.",
  "libraryStats.nothingWhole":
    "Für diesen Zeitraum gibt es nichts zu zeigen: Mitglieder sehen nur ganze Monate, und Ausleihen, die älter als die Aufbewahrungsfrist sind, werden nicht mehr gespeichert.",
  "libraryStats.metric.copiesHeld": "Exemplare im Bestand",
  "libraryStats.metric.titlesHeld": "Titel im Bestand",
  "libraryStats.metric.issues": "Ausleihen",
  "libraryStats.metric.overdueNow": "Jetzt überfällig",
  "libraryStats.metric.validCards": "Gültige Ausweise",
  "libraryStats.metric.processingBacklog":
    "Noch nicht fertig bearbeitete Exemplare",
  "libraryStats.part.late1to7": "Bis 7 Tage überfällig",
  "libraryStats.part.late8to30": "8 bis 30 Tage überfällig",
  "libraryStats.part.late31to90": "31 bis 90 Tage überfällig",
  "libraryStats.part.lateOver90": "Über 90 Tage überfällig",
  "libraryStats.part.unnumbered": "Ohne Nummer",
  "libraryStats.part.unlabelled": "Ohne Rückenschild",
  "libraryStats.part.unclassified": "Ohne Systematik",
  "libraryStats.part.unshelved": "Ohne Standort",
  "libraryStats.part.isbn": "Ohne ISBN",
  "libraryStats.part.author": "Ohne Verfasser",
  "libraryStats.part.year": "Ohne Jahr",
  "libraryStats.part.language": "Ohne Sprache",
  "libraryStats.part.cover": "Ohne Cover",
  "libraryStats.part.subject": "Ohne Sachgebiet",
  "libraryStats.part.description": "Ohne Beschreibung",
  "libraryStats.part.hand": "Von Hand erfasst",
  "libraryStats.part.import": "Importiert",
  "libraryStats.part.harvest": "Per Harvesting übernommen",
  "libraryStats.part.typedCatalogue": "Ein hier eingetragener Katalog",
  "libraryStats.part.catalogue": "Ein Katalog",
  "libraryStats.part.unknown": "Unbekannt",
  "libraryStats.part.titles": "Titel",
  "libraryStats.part.authors": "Verfasser",
  "libraryStats.part.unidentifiedAuthors": "Verfasser ohne Normdaten",
  "libraryStats.part.existingOnly": "Nur eine bisherige Nummer",
  "libraryStats.part.nearDuplicates": "Wie ein anderer geschrieben",
  "libraryStats.part.locations": "Standorte",
  "libraryStats.part.expected": "Erwartet",
  "libraryStats.part.sightings": "Sichtungen",
  "libraryStats.part.station": "Stationen",
  "libraryStats.part.visitor": "Besuchergeräte",
  "libraryStats.part.expiring": "Läuft bald ab",
  "libraryStats.part.pending": "Wartet auf Verbindung",
  "libraryStats.part.revoked": "Widerrufen",
  "libraryStats.part.printedSpine": "Gedruckte Rückenschilder",
  "libraryStats.part.printedItem": "Gedruckte Exemplaretiketten",
  "libraryStats.part.withoutSpine": "Ohne Rückenschild",
  "libraryStats.part.withoutItem": "Ohne Exemplaretikett",
  "libraryStats.part.database": "Datenbank",
  "libraryStats.part.covers": "Cover",
  "libraryStats.part.oldestReturned": "Älteste aufbewahrte Ausleihe",
  "libraryStats.metric.missingFields": "Titel mit fehlenden Angaben",
  "libraryStats.metric.recordOrigin": "Herkunft der Titelaufnahmen",
  "libraryStats.metric.editedHere": "Hier bearbeitete Titelaufnahmen",
  "libraryStats.metric.authorityWork": "Zu bestätigende Schlagwörter",
  "libraryStats.metric.duplicates": "Gruppen möglicher Doppelter",
  "libraryStats.metric.copyIdentity": "Exemplare ohne Zugangsnummer",
  "libraryStats.metric.classificationCoverage": "Klassifizierte Titel",
  "libraryStats.metric.locationHygiene": "Standorte",
  "libraryStats.metric.catalogueRecords":
    "Aus einem Katalog übernommene Datensätze",
  "libraryStats.metric.stocktakes": "Abgeschlossene Inventuren",
  "libraryStats.metric.missingAtStocktake": "Bei der Inventur vermisst",
  "libraryStats.metric.misplaced": "Verstellte Exemplare",
  "libraryStats.metric.foundBySearch": "Per Suche abgehakt",
  "libraryStats.metric.unknownCodes": "Gelesene unbekannte Codes",
  "libraryStats.metric.notCheckedLately":
    "Seit einem Jahr nicht geprüfte Standorte",
  "libraryStats.metric.devices": "Verbundene Geräte",
  "libraryStats.metric.labels": "Gedruckte Etiketten",
  "libraryStats.metric.storage": "Belegter Speicher",
  "libraryStats.metric.retention": "Zum Löschen fällige Ausleihen",
  "libraryStats.metric.copiesPerTitle": "Titel nach Exemplarzahl",
  "libraryStats.metric.stockByFormat": "Exemplare nach Format",
  "libraryStats.metric.stockAge": "Alter des Bestands",
  "libraryStats.metric.condition": "Exemplare nach Zustand",
  "libraryStats.metric.notForLoan": "Nicht frei ausleihbare Exemplare",
  "libraryStats.metric.ownershipStates": "Exemplare nach Besitzstand",
  "libraryStats.metric.turnover": "Umsatz",
  "libraryStats.metric.loansPerCopy": "Exemplare nach Ausleihen im Zeitraum",
  "libraryStats.metric.neverLent": "Nie ausgeliehene Exemplare",
  "libraryStats.metric.deadStock": "Seit zwei Jahren nicht ausgeliehen",
  "libraryStats.metric.onLoan": "Derzeit ausgeliehene Exemplare",
  "libraryStats.metric.renewals": "Verlängerungen",
  "libraryStats.metric.loansWithRenewals": "Ausleihen und Verlängerungen",
  "libraryStats.metric.returns": "Rückgaben",
  "libraryStats.metric.lateReturns": "Verspätete Rückgaben",
  "libraryStats.metric.loanTime": "Mittlere Leihdauer",
  "libraryStats.metric.renewalsRefused": "Abgelehnte Verlängerungen",
  "libraryStats.metric.activeBorrowers": "Aktive Ausleihende",
  "libraryStats.metric.newRegistrations": "Neuanmeldungen",
  "libraryStats.metric.cardsLapsed": "Abgelaufene Ausweise",
  "libraryStats.metric.erasures": "Gelöschte Benutzer:innen",
  "libraryStats.metric.cardsByCategory": "Gültige Ausweise nach Kategorie",
  "libraryStats.metric.catchment": "Gültige Ausweise nach Postleitzahlbereich",
  "libraryStats.metric.selfService": "Gültige Ausweise mit Konto",
  "libraryStats.metric.reachable": "Gültige Ausweise mit E-Mail-Adresse",
  "libraryStats.metric.feeExempt": "Gebührenbefreite gültige Ausweise",
  "libraryStats.metric.approvalRequests": "Gestellte Freigabeanfragen",
  "libraryStats.metric.pickupsFiled": "Zurückgelegte Exemplare",
  "libraryStats.metric.pickupOutcomes": "Abgeschlossene Abholungen",
  "libraryStats.metric.pickupTimes": "Mittlere Zeit bis zur Ausleihtheke",
  "libraryStats.metric.putBack": "Zurückzustellende Exemplare",
  "libraryStats.metric.holds": "Gestellte Vormerkungen",
  "libraryStats.metric.holdQueues": "Wartende Vormerkungen",
  "libraryStats.metric.requestLimitHits": "Am Limit abgelehnte Anfragen",
  "libraryStats.metric.demandPressure": "Wartende Vormerkungen je Exemplar",
  "libraryStats.metric.buySignals": "Titel für ein weiteres Exemplar",
  "libraryStats.metric.feesCharged": "Berechnete Gebühren",
  "libraryStats.metric.feesSettled": "Beglichene Gebühren",
  "libraryStats.metric.feesOutstanding": "Offene Gebühren",
  "libraryStats.metric.feesAccruing": "Laufende Gebühren offener Ausleihen",
  "libraryStats.metric.feeCollectionRate":
    "In diesem Zeitraum eingenommen im Verhältnis zu berechnet",
  "libraryStats.hidden": "verborgen",
  "libraryStats.part.oneCopy": "Ein Exemplar",
  "libraryStats.part.twoCopies": "Zwei Exemplare",
  "libraryStats.part.threeOrFourCopies": "3 oder 4 Exemplare",
  "libraryStats.part.fiveOrMoreCopies": "5 oder mehr Exemplare",
  "libraryStats.part.noLoan": "Nicht ausgeliehen",
  "libraryStats.part.oneLoan": "Einmal",
  "libraryStats.part.twoToFourLoans": "2 bis 4 Mal",
  "libraryStats.part.fiveToNineLoans": "5 bis 9 Mal",
  "libraryStats.part.tenOrMoreLoans": "10 Mal oder öfter",
  "libraryStats.part.published0to4": "In den letzten 5 Jahren erschienen",
  "libraryStats.part.published5to9": "Vor 5 bis 9 Jahren erschienen",
  "libraryStats.part.published10to19": "Vor 10 bis 19 Jahren erschienen",
  "libraryStats.part.published20plus": "Vor 20 oder mehr Jahren erschienen",
  "libraryStats.part.publishedUnknown": "Erscheinungsjahr unbekannt",
  "libraryStats.part.addedUnder1": "Seit weniger als einem Jahr im Bestand",
  "libraryStats.part.added1to4": "Seit 1 bis 4 Jahren im Bestand",
  "libraryStats.part.added5to9": "Seit 5 bis 9 Jahren im Bestand",
  "libraryStats.part.added10plus": "Seit 10 oder mehr Jahren im Bestand",
  "libraryStats.part.neverLent": "Nie verliehen",
  "libraryStats.part.inUse": "Vom Besitzer in Gebrauch",
  "libraryStats.part.reserved": "In einer Präsenzsammlung",
  "libraryStats.part.restricted": "In einer Sammlung nur für Admins",
  "libraryStats.part.approval": "Ausleihe nach Freigabe",
  "libraryStats.part.issues": "Ausleihen",
  "libraryStats.part.copies": "Exemplare",
  "libraryStats.part.idle12": "Seit einem Jahr nicht ausgeliehen",
  "libraryStats.part.idle24": "Seit zwei Jahren nicht ausgeliehen",
  "libraryStats.part.idle36": "Seit drei Jahren nicht ausgeliehen",
  "libraryStats.part.lendable": "Ausleihbare Exemplare",
  "libraryStats.part.renewals": "Verlängerungen",
  "libraryStats.part.returned": "Zurückgegeben",
  "libraryStats.part.renewalsExhausted": "Keine Verlängerung mehr frei",
  "libraryStats.part.renewedJustNow": "Kurz zuvor verlängert",
  "libraryStats.part.tooSoon": "Zu früh zum Verlängern",
  "libraryStats.part.wanted": "Vorgemerkt",
  "libraryStats.part.noLoanPeriod": "Keine Leihfrist",
  "libraryStats.part.readingRoom": "Lesesaalausleihe",
  "libraryStats.part.claimedReturned": "Als zurückgegeben gemeldet",
  "libraryStats.part.noFormat": "Kein Format erfasst",
  "libraryStats.part.noCategory": "In keiner Kategorie",
  "libraryStats.part.noPostcode": "Keine Postleitzahl erfasst",
  "libraryStats.part.hiddenGroups": "Weitere Gruppen",
  "libraryStats.part.withAccount": "Mit Konto",
  "libraryStats.part.withoutAccount": "Ohne Konto",
  "libraryStats.part.withEmail": "Mit E-Mail-Adresse",
  "libraryStats.part.withoutEmail": "Ohne E-Mail-Adresse",
  "libraryStats.part.exempt": "Gebührenbefreit",
  "libraryStats.part.liable": "Gebührenpflichtig",
  "libraryStats.part.renewed": "Verlängerte Ausweise",
  "libraryStats.part.approved": "Genehmigt",
  "libraryStats.part.declined": "Abgelehnt",
  "libraryStats.part.cancelled": "Zurückgezogen",
  "libraryStats.part.decisionMinutes":
    "Mittlere Wartezeit auf eine Entscheidung",
  "libraryStats.part.doorDesk": "An der Ausleihe",
  "libraryStats.part.doorPatron": "Von der Person selbst",
  "libraryStats.part.doorLectern": "Am Lesepult",
  "libraryStats.part.doorApproval": "Freigegebene Anfrage",
  "libraryStats.part.doorAutomatic": "Automatisch verlängert",
  "libraryStats.part.doorHold": "Für eine Vormerkung",
  "libraryStats.metric.loansByDoor": "Ausleihen nach Zugang",
  "libraryStats.metric.loadByDoor": "Thekenlast nach Zugang",
  "libraryStats.metric.stationTransactions":
    "Ausleihen, Rückgaben und Verlängerungen je Station",
  "libraryStats.metric.readingRoomLoans": "Ausleihen im Lesesaal",
  "libraryStats.metric.usesHere": "Nutzungen im Haus",
  "libraryStats.metric.useWithInHouse": "Nutzung einschließlich im Haus",
  "libraryStats.part.usedHere": "Nutzungen im Haus",
  "libraryStats.part.doorStation": "An einer Station",
  "libraryStats.part.doorBookPage": "Auf der Seite des Exemplars",
  "libraryStats.part.doorSelfService": "Selbstbedienung",
  "libraryStats.part.doorStocktake": "Bei einer Inventur gefunden",
  "libraryStats.part.removedStation": "Eine entfernte Station",
  "libraryStats.part.collected": "Abgeholt",
  "libraryStats.part.pickupCancelled": "Storniert",
  "libraryStats.part.lapsed": "Nicht rechtzeitig abgeholt",
  "libraryStats.part.notFound": "Nicht im Regal gefunden",
  "libraryStats.part.ready": "An die Ausleihtheke gelegt",
  "libraryStats.part.collectMinutes": "Mittlere Zeit an der Ausleihtheke",
  "libraryStats.part.collectedFromCounter": "Von der Ausleihtheke abgeholt",
  "libraryStats.part.toFetch": "Zu holen",
  "libraryStats.part.onTheCounter": "An der Ausleihtheke",
  "libraryStats.part.filled": "Erfüllt",
  "libraryStats.part.expired": "Abgelaufen",
  "libraryStats.part.waitDays": "Mittlere Wartezeit bis zur Erfüllung",
  "libraryStats.part.longest": "Längste Warteschlange",
  "libraryStats.part.waiting": "Wartende Vormerkungen",
  "libraryStats.part.feeOverdue": "Überziehung",
  "libraryStats.part.feeManual": "Von Hand berechnet",
  "libraryStats.part.feeCard": "Ausweisgebühr",
  "libraryStats.part.feeReplacement": "Ersatz für ein verlorenes Exemplar",
  "libraryStats.part.feeProcessing": "Bearbeitung eines verlorenen Exemplars",
  "libraryStats.part.voided": "Storniert",
  "libraryStats.part.refunded": "Erstattet",
  "libraryStats.part.waived": "Erlassen",
  "libraryStats.part.writtenOff": "Abgeschrieben",
  "libraryStats.part.owed30": "Bis 30 Tage alt",
  "libraryStats.part.owed90": "31 bis 90 Tage alt",
  "libraryStats.part.owed365": "91 bis 365 Tage alt",
  "libraryStats.part.owedOver365": "Älter als ein Jahr",
  "libraryStats.collections.title": "Nutzung nach Sammlung",
  "libraryStats.collections.none": "Es ist kein Exemplar im Bestand.",
  "libraryStats.collections.collection": "Sammlung",
  "libraryStats.collections.unfiled": "Keiner Sammlung zugeordnet",
  "libraryStats.collections.copies": "Exemplare",
  "libraryStats.collections.issues": "Ausleihen",
  "libraryStats.collections.turnover": "Umsatz",
  "libraryStats.collections.relativeUse": "Relative Nutzung",
  "libraryStats.collections.idle": "Seit {months} Monaten nicht ausgeliehen",
  "libraryStats.mostLent.title": "Im Zeitraum am häufigsten ausgeliehen",
  "libraryStats.mostLent.none": "Im Zeitraum wurde nichts ausgeliehen.",
  "libraryStats.mostLent.book": "Titel",
  "libraryStats.mostLent.loans": "Ausleihen",
  "libraryStats.saturation.title": "Dateien mit allen Plätzen vergeben",
  "libraryStats.saturation.none":
    "Keine Datei verleiht eine begrenzte Zahl zugleich.",
  "libraryStats.saturation.firstOf":
    "Die {shown} vollsten von {total} Dateien.",
  "libraryStats.saturation.book": "Titel",
  "libraryStats.saturation.copies": "Plätze",
  "libraryStats.saturation.fullDays": "Tage voll",
  "libraryStats.saturation.share": "Anteil der Tage",
  "libraryStats.queues.title": "Titel mit Warteschlange",
  "libraryStats.queues.none": "Auf keinen Titel wird gewartet.",
  "libraryStats.queues.firstOf":
    "Die {shown} längsten von {total} Warteschlangen.",
  "libraryStats.queues.book": "Titel",
  "libraryStats.queues.waiting": "Wartend",
  "libraryStats.queues.copies": "Exemplare",
  "libraryStats.queues.buy": "Kaufsignal",
  "libraryStats.queues.buyYes": "{ratio} oder mehr je Exemplar",
  "libraryStats.weeding.title": "Aussonderungsliste",
  "libraryStats.weeding.horizon": "Nicht ausgeliehen seit",
  "libraryStats.weeding.months": "{count} Monaten",
  "libraryStats.weeding.none":
    "Jedes Exemplar wurde in dieser Zeit ausgeliehen.",
  "libraryStats.weeding.shown": "{shown} von {total} Exemplaren angezeigt",
  "libraryStats.weeding.download": "CSV herunterladen",
  "libraryStats.weeding.fileName": "aussonderungsliste",
  "libraryStats.weeding.book": "Titel",
  "libraryStats.weeding.accession": "Zugangsnummer",
  "libraryStats.weeding.location": "Standort",
  "libraryStats.weeding.collection": "Sammlung",
  "libraryStats.weeding.added": "Zugang",
  "libraryStats.weeding.lastLent": "Zuletzt ausgeliehen",
  "libraryStats.weeding.never": "Nie",
  "libraryStats.weeding.loans": "Ausleihen insgesamt",
  "libraryStats.weeding.condition": "Zustand",
  "libraryStats.partialStocktake":
    "Kann zu niedrig sein: Eine Inventur wurde abgeschlossen, bevor dies gezählt wurde.",
  "libraryStats.partialOpeningHours":
    "Kann zu niedrig sein: Druckerausfälle werden nur gezählt, solange Öffnungszeiten und Zeitzone der Bibliothek eingestellt sind.",
  "libraryStats.tabsLabel": "Statistik",
  "libraryStats.tab.overview": "Übersicht",
  "libraryStats.tab.collection": "Bestand",
  "libraryStats.tab.circulation": "Ausleihe",
  "libraryStats.tab.patrons": "Benutzer:innen",
  "libraryStats.tab.requests": "Anfragen",
  "libraryStats.tab.money": "Geld",
  "libraryStats.tab.catalogue": "Katalog",
  "libraryStats.tab.stocktake": "Verluste und Inventur",
  "libraryStats.tab.digital": "Digitale Ausleihe",
  "libraryStats.tab.devices": "Geräte",
  "libraryStats.tab.system": "System",
  "libraryStats.system.title": "Installation",
  "libraryStats.system.release": "Version",
  "libraryStats.system.schema": "Datenbankschema",
  "libraryStats.system.archived": "Zuletzt erstellte Sicherung",
  "libraryStats.system.archiveSize": "Größe der letzten Sicherung",
  "libraryStats.system.restored": "Letzte Wiederherstellung",
  "libraryStats.system.never": "Nie",
  "libraryStats.tab.hours": "Öffnungszeiten und Besuche",
  "libraryStats.metric.scheduledHours": "Geplante Öffnungsstunden",
  "libraryStats.metric.visits": "Besuche",
  "libraryStats.metric.loansPerOpenHour": "Ausleihen je Öffnungsstunde",
  "libraryStats.metric.virtualVisits": "Besuche im Online-Katalog",
  "libraryStats.metric.catalogueSearches": "Katalogsuchen",
  "libraryStats.metric.emptySearches": "Suchen ohne Treffer",
  "libraryStats.metric.availabilityAsks": "Verfügbarkeitsabfragen",
  "libraryStats.metric.protocolUse": "SRU- und OAI-Anfragen",
  "libraryStats.metric.lookups": "ISBN-Abfragen",
  "libraryStats.part.doorCounter": "Besucherzähler",
  "libraryStats.part.typedIn": "Von Hand eingetragen",
  "libraryStats.part.openDays": "Öffnungstage",
  "libraryStats.part.closedDays": "Schließtage",
  "libraryStats.part.loansAndRenewals": "Ausleihen und Verlängerungen",
  "libraryStats.part.hoursOpen": "Geöffnete Stunden",
  "libraryStats.metric.lost": "Verlorene Exemplare",
  "libraryStats.metric.claims": "Als zurückgegeben gemeldet",
  "libraryStats.metric.foundAgain": "Wiedergefundene Exemplare",
  "libraryStats.metric.replacementRecovered":
    "In diesem Zeitraum eingenommener Ersatz",
  "libraryStats.part.lossDeclared": "Vom Personal als verloren erklärt",
  "libraryStats.part.lossAutomatic": "Automatisch als verloren erklärt",
  "libraryStats.part.lossNotOnLoan": "Ohne Ausleihe als verloren markiert",
  "libraryStats.part.claimLost": "Als verloren erklärt",
  "libraryStats.part.claimWithdrawn": "Meldung zurückgenommen",
  "libraryStats.part.lostInPeriod": "Im Zeitraum verloren",
  "libraryStats.part.charged": "In diesem Zeitraum berechnet",
  "libraryStats.part.paid": "Bezahlt",
  "libraryStats.part.cancelledFound": "Beim Wiederfinden storniert",
  "libraryStats.part.recordViews": "Geöffnete Titel",
  "libraryStats.part.refused": "Abgelehnt",
  "libraryStats.part.lookupFound": "Gefunden bei {catalogue}",
  "libraryStats.part.lookupFailed": "{catalogue} hat nicht geantwortet",
  "libraryStats.metric.fileLoans": "Dateiausleihen",
  "libraryStats.metric.fileTurnaways":
    "Abgewiesene Dateiausleihen, alle Exemplare verliehen",
  "libraryStats.metric.fileSaturation": "An einem Tag voll verliehene Dateien",
  "libraryStats.metric.fileDelivery": "Dateidownloads",
  "libraryStats.metric.fileLoansByBasis": "Dateiausleihen nach Rechtsgrundlage",
  "libraryStats.metric.readerAppUse": "Anfragen von Lese-Apps",
  "libraryStats.metric.lcpLicences": "Ausgestellte LCP-Lizenzen",
  "libraryStats.metric.filesHeld": "Ausleihbare Dateien im Bestand",
  "libraryStats.part.givenBackEarly": "Vorzeitig beendet",
  "libraryStats.part.ranOut": "Abgelaufen",
  "libraryStats.part.limitedFiles": "Dateien mit Exemplargrenze",
  "libraryStats.part.fullDays": "Tage voll verliehen",
  "libraryStats.part.lendableDays": "Ausleihbare Tage",
  "libraryStats.part.fileLoansStarted": "Begonnene Ausleihen",
  "libraryStats.part.unusedLinks": "Ungenutzt geschlossene Links",
  "libraryStats.part.basisPublicDomain": "Gemeinfrei",
  "libraryStats.part.basisOpenLicence": "Offene Lizenz",
  "libraryStats.part.basisOwnWork": "Eigenes Werk",
  "libraryStats.part.basisLicensed": "Lizenziert",
  "libraryStats.part.feedStart": "Startseite",
  "libraryStats.part.feedLoans": "Ausleihliste",
  "libraryStats.part.feedLendable": "Ausleihbare Dateien",
  "libraryStats.part.lcpReturned": "In der Lese-App zurückgegeben",
  "libraryStats.part.lcpRevoked": "Am Server widerrufen",
  "libraryStats.part.lcpCancelled": "Am Server storniert",
  "libraryStats.part.lcpExpired": "Abgelaufen",
  "libraryStats.part.lcpRevokedByEndpaper": "Von Endpaper widerrufen",
  "libraryStats.part.lcpUnknown": "Am Server nicht mehr vorhanden",
  "libraryStats.metric.deviceUptime": "Geräte online",
  "libraryStats.metric.lecternUse": "Anmeldungen an einem Lesepult",
  "libraryStats.metric.printVolume": "Gesendete Druckaufträge",
  "libraryStats.metric.printerOffline":
    "Drucker offline während der Öffnungszeiten",
  "libraryStats.metric.visitorDevices": "Verbundene Lesepulte",
  "libraryStats.part.lecternSearches": "Suchen",
  "libraryStats.part.lecternRequests": "Bestellungen",
  "libraryStats.part.printedByHand": "Von Hand gesendet",
  "libraryStats.part.printLapsed":
    "Von einem Drucker übernommen, nicht rechtzeitig gedruckt",
  "libraryStats.part.printWait": "Mittlere Wartezeit in der Warteschlange",
  "libraryStats.part.passesEnded": "Abgelaufene Zugänge",
  "libraryStats.uptime.title": "Lesepulte online nach Tag",
  "libraryStats.uptime.caption":
    "Anteil des Tages, den jedes verbundene Lesepult online war, ab {first}. Je dunkler die Zelle, desto länger war es online.",
  "libraryStats.uptime.none":
    "In den vollen Monaten des Zeitraums war kein Lesepult verbunden.",
  "libraryStats.uptime.device": "Lesepult",
  "libraryStats.busy.title": "Betrieb an der Theke",
  "libraryStats.busy.caption":
    "Ausleihen, Rückgaben und Verlängerungen nach Wochentag und Stunde. Die üblichen Öffnungszeiten sind umrandet.",
  "libraryStats.busy.partial":
    "Gezählt werden nur die vollen Monate im Zeitraum, daher kann die Zahl zu niedrig sein.",
  "libraryStats.busy.none":
    "In den vollen Monaten des Zeitraums wurde an der Theke nichts gezählt.",
  "libraryStats.busy.numbers": "Zahlen zeigen",
  "libraryStats.busy.weekday": "Wochentag",
  "libraryStats.visits.title": "Erfasste Besuche",
  "libraryStats.visits.year": "Jahr",
  "libraryStats.visits.month": "Monat",
  "libraryStats.visits.whole": "Ganzer Monat",
  "libraryStats.visits.notWhole": "nicht erfasst",
  "libraryStats.visits.daysCounted": "Gezählte Tage",
  "libraryStats.visits.counted": "Summe der Tage",
  "libraryStats.visits.remove": "Entfernen",
  "libraryStats.visits.removeMonth": "Summe für {month} entfernen",
  "libraryStats.visits.dayForm": "Besuche an einem Tag",
  "libraryStats.visits.monthForm": "Besuche in einem ganzen Monat",
  "libraryStats.visits.day": "Tag",
  "libraryStats.visits.count": "Besuche",
  "libraryStats.visits.save": "Speichern",
  "libraryStats.visits.removeDay": "Diesen Tag entfernen",
  "libraryStats.visits.import": "Datei eines Besucherzählers einlesen",
  "libraryStats.visits.importHint":
    "Eine Zeile je Tag: das Datum als JJJJ-MM-TT und die Zahl, getrennt durch Komma, Semikolon oder Tabulator.",
  "libraryStats.visits.imported":
    "{days} Tage gesetzt, vom {first} bis zum {last}.",
  "libraryStats.visits.couldNotSave":
    "Die Besuche konnten nicht gespeichert werden.",
  "libraryStats.visits.countedWhole":
    "Dieser Monat ist als eine Summe erfasst. Zum Zählen der Tage zuerst die Summe entfernen.",
  "libraryStats.visits.countedByDay":
    "Dieser Monat ist nach Tagen erfasst. Zum Erfassen als Summe zuerst die Tage entfernen.",
  "libraryStats.counter.title": "Türzähler",
  "libraryStats.counter.open": "Türzähler einrichten",
  "libraryStats.counter.close": "Schließen",
  "libraryStats.counter.hint":
    "Ein Türzähler sendet seine Datei mit einem eigenen Token an diese Adresse. Das Token öffnet nichts anderes, und der Server behält nur einen Hashwert davon.",
  "libraryStats.counter.address": "Adresse",
  "libraryStats.counter.token": "Token",
  "libraryStats.counter.none": "Kein Token für einen Türzähler ist gültig.",
  "libraryStats.counter.inForce":
    "Ein Token wurde am {issued} ausgegeben und gilt bis {ends}.",
  "libraryStats.counter.shownOnce":
    "Das Token jetzt kopieren: Es wird nur dieses eine Mal angezeigt. Ein neues beendet dieses.",
  "libraryStats.counter.issue": "Token ausgeben",
  "libraryStats.counter.reissue": "Neues Token ausgeben",
  "libraryStats.counter.revoke": "Token beenden",
  "libraryStats.counter.underProxy":
    "Ein Türzähler kann nicht senden, wo ein Proxy die Anmeldung übernimmt.",
  "libraryStats.counter.couldNotSave":
    "Das Token konnte nicht geändert werden.",
  "libraryStats.walks.title": "Im Zeitraum abgeschlossene Inventuren",
  "libraryStats.walks.none": "Im Zeitraum wurde keine Inventur abgeschlossen.",
  "libraryStats.walks.location": "Standort oder Sammlung",
  "libraryStats.walks.started": "Begonnen",
  "libraryStats.walks.closed": "Abgeschlossen",
  "libraryStats.walks.expected": "Erwartet",
  "libraryStats.walks.seen": "Gesehen",
  "libraryStats.walks.missing": "Vermisst",
  "libraryStats.walks.misplaced": "Verstellt",
  "libraryStats.walks.unknown": "Unbekannte Codes",
  "libraryStats.walks.sightings": "Sichtungen",
  "libraryStats.walks.bySearch": "Per Suche",
  "libraryStats.walks.notKept": "Nicht erfasst",
  "libraryStats.unchecked.none":
    "Jeder Standort wurde im letzten Jahr geprüft.",
  "libraryStats.unchecked.never": "Nie geprüft",
  "libraryStats.unchecked.last": "Zuletzt geprüft am {date}",

  "stats.purchaseTotal":
    "ausgegeben für die Bücher mit Preis in einer Währung ({count} von {total})",
  "stats.pricedWithoutCurrency":
    "Nicht mitgezählt: mit Preis, ohne Währung ({count})",

  // ── Schlagwörter ────────────────────────────────────────────────────────
  "tags.type": "Art",
  "tags.genre": "Genre",
  "tags.age": "Alter",
  "tags.custom": "Freie Schlagwörter",
  "tags.count": "{count}",
  "tags.countWithChosen": "{chosen} von {count}",
  "tags.newLabel": "Neues Schlagwort",
  "tags.newPlaceholder": "Urlaubslektüre",
  "tags.add": "Schlagwort hinzufügen",
  "tags.pending": "Nach dem Speichern",
  "tags.create": "Anlegen",
  "tags.delete": "{name} löschen",
  "tags.deleteConfirm":
    'Das Schlagwort "{name}" löschen? Es verschwindet bei jedem Buch, für alle, und lässt sich nicht rückgängig machen.',
  "tags.builtInHint": "Eingebaute Schlagwörter lassen sich nicht löschen.",

  // ── Anmeldung ───────────────────────────────────────────────────────────
  // The product name, left in English on purpose: a brand is not translated.
  "login.appName": "Endpaper",
  "login.tagline": "Ein eigener Bücherkatalog",
  "login.signIn": "Anmelden",
  "login.createAccount": "Konto erstellen",
  "login.switchToSignIn": "Zum Anmelden wechseln",
  "login.switchToRegister": "Zur Registrierung wechseln",
  "login.username": "Benutzername",
  "login.password": "Passwort",
  "login.usernamePlaceholder": "Benutzername eingeben",
  "login.passwordPlaceholder": "Passwort eingeben",
  "login.email": "E-Mail-Adresse",
  "login.emailOptional": "optional",
  "login.emailHint":
    "Hierhin ginge eine persönlich adressierte Erinnerung. Verschickt wird noch nichts, und die Adresse lässt sich auch später eintragen.",
  "login.emailPlaceholder": "name@example.org",
  "login.pleaseWait": "Bitte warten...",
  "login.browseCatalogue": "Den öffentlichen Katalog durchsuchen",
  "login.firstAccountAdmin":
    "Das zuerst erstellte Konto wird zum Administrator.",
  "login.directoryHint":
    "Anmeldung mit dem Verzeichniskonto. Konten werden dort verwaltet, nicht hier.",
  "login.failed": "Anmeldung fehlgeschlagen.",
  "login.setBackground": "Hintergrundbild festlegen",
  "login.changeBackground": "Hintergrundbild ändern",
  "login.uploading": "Wird hochgeladen...",
  "login.signingYouIn": "Anmeldung läuft",

  // ── Getting back in, and confirming an address ──────────────────────────
  "login.forgotPassword": "Passwort vergessen?",
  "login.haveCode": "Ich habe einen Bestätigungscode",
  "login.backToSignIn": "Zurück zur Anmeldung",
  "recovery.title": "Wieder hineinkommen",
  "recovery.intro":
    "Das muss eine Administratorin freigeben, die dann einen Einmalcode nennt. Dieser ist unten einzutragen.",
  "recovery.ask": "Administratorin fragen",
  "recovery.asked":
    "Falls es dieses Konto gibt, wurde eine Administratorin gefragt. Der Code kommt dann von dort.",
  "recovery.codeLabel": "Einmalcode",
  "recovery.codePlaceholder": "ABCD-EFGH-JKLM",
  "recovery.newPassword": "Neues Passwort",
  "recovery.newPasswordPlaceholder": "Mindestens 8 Zeichen",
  "recovery.setPassword": "Passwort setzen",
  "recovery.done": "Das neue Passwort ist gesetzt. Damit anmelden.",
  "recovery.failed":
    "Dieser Code ist nicht verwendbar. Bitte eine Administratorin um eine Freigabe bitten.",
  "verify.title": "Adresse bestätigen",
  "verify.intro":
    "Bitte den Code eintragen, der an die eigene Adresse ging. Kommt keine Nachricht an, kann eine Administratorin das Konto stattdessen bestätigen.",
  "verify.submit": "Bestätigen",
  "verify.resend": "Erneut senden",
  "verify.resent":
    "Falls dieses Konto auf eine Bestätigung wartet, wurde ein Code gesendet.",
  "verify.done": "Das Konto ist bestätigt. Jetzt anmelden.",
  "verify.failed":
    "Dieser Code ist nicht verwendbar. Bitte einen neuen anfordern.",
  "login.registered":
    "Das Konto ist angelegt. Die Adresse mit dem gesendeten Code bestätigen, oder eine Administratorin um die Bestätigung bitten.",
  "login.emailRequiredHint":
    "Diese Bibliothek bestätigt neue Konten, daher wird eine Adresse gebraucht. Ein Code geht dorthin.",
  "login.soleAdminWarning":
    "Dieses Passwort gut aufbewahren. Eine Zurücksetzung gibt eine andere Administratorin frei, also hat das erste Konto einer Bibliothek niemanden, der seine eigene freigibt.",

  // ── Einstellungen ───────────────────────────────────────────────────────
  "settings.title": "Einstellungen",
  "settings.saved": "Einstellungen gespeichert.",
  "settings.couldNotLoad": "Die Einstellungen konnten nicht geladen werden.",
  "settings.adminOnly": "Nur Administratoren können das ändern.",

  "settings.appearance.title": "Darstellung",
  "settings.appearance.summary":
    "Das Farbschema, hell oder dunkel, das Hintergrundmuster und die Sprache der App.",
  "settings.account.title": "Eigenes Konto",
  "settings.account.summary":
    "Die Adresse, an die eine persönlich adressierte Erinnerung ginge.",
  "settings.catalogue.title": "Katalogquellen",
  "settings.catalogue.summary":
    "Woher die Angaben zu einem Buch stammen, wenn es gescannt oder gesucht wird.",
  "settings.library.title": "Eigene Bibliothek",
  "settings.library.summary":
    "Bücher aus einem anderen Dienst übernehmen, fehlende Cover nachholen und Angaben ergänzen, für die Endpaper keine Spalte hat.",
  "settings.public.title": "Öffentlicher Katalog",
  "settings.public.summary":
    "Der Bibliotheksmodus, und ob Lesende ohne Konto in diesem Katalog suchen dürfen. Beides ist aus, bis es eingeschaltet wird.",
  "settings.public.modeTitle": "Bibliotheksmodus",
  "settings.public.modeLabel": "Diese Bibliothek als Bibliothek katalogisieren",
  "settings.public.modeHint":
    "Zeigt Signatur, Schlagwörter und die Herkunft jeder Aufnahme und blendet Besitz und Lesestatus aus. Veröffentlicht wird dadurch nichts.",
  "settings.public.modeRepublishes":
    "Das Veröffentlichen ist bereits eingeschaltet. Wird dies wieder eingeschaltet, ist der Katalog sofort erneut öffentlich.",
  "settings.public.publishTitle": "Veröffentlichen",
  "settings.public.publishLabel": "Alle dürfen in diesem Katalog suchen",
  "settings.public.publishHint":
    "Suche und ein Datensatz je Buch, lesbar ohne Konto. Sonst nichts.",
  "settings.public.publishNeedsMode":
    "Zuerst den Bibliotheksmodus einschalten. Ohne ihn lässt sich kein Katalog veröffentlichen.",
  "settings.public.liveNotice": "Dieser Katalog ist veröffentlicht.",
  "settings.public.liveLink": "Ansehen, was Besuchende sehen",
  "settings.public.indexingLabel": "Suchmaschinen dürfen ihn indexieren",
  "settings.public.indexingHint":
    "Standardmäßig aus. Einen Katalog zu veröffentlichen und eine Suchmaschine einzuladen, ihn zu durchsuchen, sind zwei verschiedene Entscheidungen.",
  "settings.public.confirmTitle": "Diesen Katalog veröffentlichen?",
  "settings.public.confirmBody":
    "Alle, die diesen Server erreichen, können darin suchen und je Buch einen Datensatz lesen, ohne Konto und ohne Passwort.",
  "settings.public.confirmShown":
    "Sichtbar: Titel, Autorin oder Autor, Verlag, Jahr, ISBN, Sprache, Seitenzahl, Ausgabeform, Reihe, Beschreibung, Inhalt, Schlagwörter und Klassifikationen.",
  "settings.public.confirmWithheld":
    "Nicht sichtbar: wem ein Buch gehört, ob es verliehen wird, wer es gelesen hat, wo es steht, was es gekostet hat, und sämtliche Notizen der Mitglieder.",
  "settings.public.confirmPrivate":
    "Private Bücher bleiben privat, und alles im Papierkorb ebenso.",
  "settings.public.confirmIndexing":
    "Suchmaschinen wird gesagt, dass sie fernbleiben sollen, bis sie eigens zugelassen werden.",
  "settings.public.confirmAction": "Veröffentlichen",
  "news.heading": "Neues aus der Bibliothek",
  "news.title": "Neuigkeiten",
  "news.explain":
    "Neuigkeiten erscheinen im öffentlichen Katalog, die neuesten zuerst, zehn auf einmal. Mit dem Häkchen erscheint eine Meldung auch am Lesepult.",
  "news.titleLabel": "Überschrift",
  "news.bodyLabel": "Text",
  "news.onLectern": "Auch am Lesepult",
  "news.alsoOnLectern": "auch am Lesepult",
  "news.publish": "Neuigkeit veröffentlichen",
  "news.none": "Noch keine Neuigkeiten.",
  "settings.protocols.title": "Protokolle für andere Bibliotheken",
  "settings.protocols.sruLabel": "Diesen Katalog über SRU anbieten",
  "settings.protocols.sruHint":
    "Die Software einer anderen Bibliothek kann den veröffentlichten Katalog unter /sru durchsuchen und seine Datensätze als MARCXML lesen. Die Software sieht genau das, was ein Besucher sieht.",
  "settings.protocols.sruNeedsPublishing":
    "Zuerst den Katalog veröffentlichen. SRU bietet nur einen veröffentlichten Katalog an.",
  "settings.protocols.oaiLabel":
    "Aggregatoren diesen Katalog über OAI-PMH einsammeln lassen",
  "settings.protocols.oaiHint":
    "Ein Verbundkatalog oder Aggregator kann die veröffentlichten Datensätze unter /oai einsammeln. Er sieht dieselben Datensätze wie ein Besucher, dazu den Tag, an dem sich jeder zuletzt geändert hat, und welche den Katalog verlassen haben.",
  "settings.protocols.oaiNeedsPublishing":
    "Zuerst den Katalog veröffentlichen. OAI-PMH bietet nur einen veröffentlichten Katalog an.",
  "settings.protocols.oaiNeedsAddress":
    "Zuerst unten eine Kontaktadresse eintragen. OAI-PMH zeigt sie jedem Aggregator.",
  "settings.protocols.oaiAddressLabel": "Kontaktadresse des Katalogs",
  "settings.protocols.oaiAddressHint":
    "Jeder Aggregator sieht diese Adresse. Am besten eine Funktionsadresse, keine persönliche.",
  "settings.protocols.oaiAddressSave": "Adresse speichern",
  "settings.availability.label":
    "Zeigen, ob ein Buch im Regal steht oder ausgeliehen ist",
  "settings.availability.hint":
    "Jede veröffentlichte Aufnahme sagt, ob das Buch im Regal steht oder ausgeliehen ist. Wer es hat und wann es zurückkommt, sieht ein Besucher nie.",
  "settings.availability.confirmShown":
    "Außerdem sichtbar: ob ein Buch im Regal steht oder ausgeliehen ist, nie wer es hat oder wann es zurückkommt.",
  "settings.numbers.label": "Die Bibliothek in Zahlen veröffentlichen",
  "settings.numbers.hint":
    "Eine öffentliche Seite zeigt für jedes abgeschlossene Jahr die Summen der Jahresstatistik: Ausleihen, Verlängerungen, aktive Nutzer, Besuche, Zugänge, Abgänge und Bestand. Nie einen Titel, eine Person oder Geld und nie das laufende Jahr.",
  "settings.numbers.confirmShown":
    "Außerdem sichtbar: für jedes abgeschlossene Jahr die Summen der Jahresstatistik, nie ein Titel, eine Person oder Geld.",
  "settings.numbers.link": "Die Bibliothek in Zahlen öffnen",
  "settings.newArrivals.label": "Neu im Regal zeigen",
  "settings.newArrivals.hint":
    "Eine öffentliche Seite listet ohne Datum die zuletzt aufgenommenen Titel, die neuesten zuerst. Darunter ist nur, was der Katalog ohnehin zeigt.",
  "settings.lending.title": "Ausleihe",
  "settings.lending.summary":
    "Erinnerungen an überfällige Bücher, und wohin sie gehen.",
  "settings.data.title": "Daten und Konten",
  "settings.data.summary":
    "Die ganze Bibliothek sichern und zurückspielen, und Konten, um sie wie ein gewöhnliches Mitglied zu sehen.",
  "settings.devices.title": "Geräte",
  "settings.devices.summary":
    "Die mit der Bibliothek verbundenen Telefone und Computer, wann jedes zuletzt gesehen wurde, und welche Drucker jedes hat.",
  "settings.about.summary":
    "Welche Version läuft, wo der Quelltext liegt und wie sich das Projekt unterstützen lässt.",

  // ── Eigenes Konto ───────────────────────────────────────────────────────
  "account.email.title": "E-Mail-Adresse",
  "account.email.hint":
    "Hierhin ginge eine persönlich adressierte Erinnerung. Verschickt wird noch nichts: Erinnerungen an überfällige Bücher gehen an das Postfach des Haushalts.",
  "account.email.yours": "Eigene Adresse",
  "account.email.placeholder": "name@example.org",
  "account.email.none": "Nicht hinterlegt.",
  "account.email.noneFromDirectory":
    "Nicht hinterlegt. Das Verzeichnis liefert keine Adresse, sie kann hier eingetragen werden.",
  "account.email.fromDirectory":
    "Diese Adresse stammt aus dem Verzeichnis. Sie wird dort geändert.",
  "account.email.directoryRefused":
    "Diese Adresse gehört dem Verzeichnis und wurde hier nicht geändert.",
  "account.email.couldNotSave": "Die Adresse konnte nicht gespeichert werden.",
  "account.reports.title": "Berichte per Mail",
  "account.reports.hint":
    "Berichte über die Kennzahlen der Bibliothek, an die Adresse oben, so wie die Bibliothek sie kennt: bestätigt, oder so übernommen, wo Konten keine Bestätigung brauchen oder ein Verzeichnis die Adresse liefert. Gezählt werden Personen, genannt wird keine.",
  "account.reports.monthly": "Monatsbericht",
  "account.reports.monthlyHint":
    "Ab dem 1.: der abgeschlossene Monat neben dem Vormonat und dem Vorjahr, überfällige Ausleihen, Gebühren, die meistgeliehenen Titel und der Zustand des Systems.",
  "account.reports.weekly": "Wochenbericht",
  "account.reports.weeklyHint":
    "Ab Montag: Ausleihen und Rückgaben der Woche sowie die jetzt bereitliegenden Abholungen, wartenden Vormerkungen und überfälligen Ausleihen.",
  "account.reports.yearly": "Jahresbericht",
  "account.reports.yearlyHint":
    "Ab dem 2. Januar: das abgeschlossene Jahr neben dem Vorjahr, mit einer Tabellendatei im Anhang.",
  "account.reports.couldNotSave":
    "Die Berichte konnten nicht gespeichert werden.",
  "account.members.title": "Adressen der Mitglieder",
  "account.members.hint":
    "Damit sich die fehlende oder falsch getippte Adresse finden lässt, wenn Erinnerungen nirgends ankommen.",

  // ── What has been done to your own account ──────────────────────────────
  "account.security.title": "Verlauf des eigenen Kontos",
  "account.security.hint":
    "Eine Zurücksetzung des Passworts muss eine Administratorin freigeben, und das Konto hält fest, wer das war.",
  "account.security.noReset":
    "Für dieses Konto wurde keine Zurücksetzung freigegeben.",
  "account.security.reset":
    "Das Passwort wurde am {date} zurückgesetzt, freigegeben von {name}.",
  "account.security.resetUnknown":
    "Das Passwort wurde am {date} zurückgesetzt.",
  "account.security.confirmedBy":
    "Eine Adresse dieses Kontos wurde von {name} bestätigt.",
  "account.security.confirmedByEmail":
    "Eine Adresse dieses Kontos wurde mit einem Code bestätigt, der an sie gesendet wurde.",
  "account.security.notAsked":
    "Dieses Konto wurde nie um eine Bestätigung der Adresse gebeten.",
  "account.security.directory":
    "Dieses Konto wird von einem Verzeichnis angemeldet, es gibt hier keine Adresse zu bestätigen.",

  // ── KOReader sync ───────────────────────────────────────────────────────
  "kosync.title": "KOReader-Synchronisierung",
  "kosync.hint":
    "KOReader auf dem E-Reader kann die Leseposition zwischen Geräten abgleichen und das Lesen hier festhalten. In KOReader unter Fortschrittssynchronisierung einen eigenen Server wählen und sich mit diesen Angaben anmelden.",
  "kosync.server": "Server",
  "kosync.username": "Benutzername",
  "kosync.password": "Passwort",
  "kosync.none": "Noch kein Synchronisierungspasswort.",
  "kosync.since": "Das Synchronisierungspasswort wurde am {date} erstellt.",
  "kosync.shownOnce":
    "Das Passwort jetzt kopieren: Es wird nur dieses eine Mal angezeigt. Ein neues meldet jedes Gerät mit dem alten ab.",
  "kosync.mint": "Synchronisierungspasswort erstellen",
  "kosync.remint": "Neues Synchronisierungspasswort erstellen",
  "kosync.revoke": "Alle Geräte abmelden",
  "kosync.waiting":
    "Dokumente ohne Buch: {count}. Das Buch öffnen und sie dort verknüpfen.",
  "kosync.couldNotSave":
    "Das Synchronisierungspasswort konnte nicht geändert werden.",
  "kosync.book.title": "KOReader",
  "kosync.book.linked": "Mit diesem Buch verknüpft",
  "kosync.book.waiting": "Warten auf ein Buch",
  "kosync.book.link": "Dieses Buch",
  "kosync.book.unlink": "Lösen",
  "kosync.book.document": "{name}, {percent} % auf {device}, {date}",
  "kosync.book.unnamed": "Ein Dokument",
  "kosync.book.couldNotSave":
    "Die Verknüpfung konnte nicht gespeichert werden.",

  // ── Readwise ──────────────────────────────────────────────────────────────
  "readwise.title": "Readwise-Markierungen",
  "readwise.hint":
    "Endpaper kann die eigenen Markierungen einmal am Tag aus Readwise holen. Jede kommt privat an, beim Buch, zu dem sie gehört. Nur das Token und die eigenen Verweise von Readwise werden an Readwise gesendet; nichts aus der Bibliothek geht zurück. Das Token steht unter readwise.io/access_token.",
  "readwise.token": "Readwise-Zugriffstoken",
  "readwise.save": "Token speichern",
  "readwise.replace": "Token ersetzen",
  "readwise.remove": "Token entfernen",
  "readwise.sync": "Jetzt holen",
  "readwise.none": "Es ist kein Readwise-Token gespeichert.",
  "readwise.notYet":
    "Ein Token ist gespeichert. Markierungen werden einmal am Tag geholt, oder jetzt mit dem Knopf.",
  "readwise.lastRun": "Zuletzt geholt am {date}: {outcome}",
  "readwise.outcome.synced": "alles ist angekommen.",
  "readwise.outcome.incomplete":
    "nur ein Teil ist angekommen. Der Rest kommt beim nächsten Holen.",
  "readwise.outcome.tokenRefused":
    "Readwise hat das Token abgelehnt. Ein neues speichern.",
  "readwise.outcome.rateLimited":
    "Readwise bat zu warten. Das nächste Holen versucht es erneut.",
  "readwise.outcome.unavailable": "Readwise war nicht erreichbar.",
  "readwise.outcome.unreadable":
    "das gespeicherte Token kann hier nicht mehr gelesen werden. Es erneut speichern.",
  "readwise.pulled":
    "Neu: {created}. Geändert: {updated}. Entfernt: {deleted}.",
  "readwise.waiting":
    "Bücher in Readwise ohne genau ein passendes Buch hier: {count}. Die Markierungen dazu kommen, sobald genau ein Buch in der Bibliothek passt, über die ASIN oder Titel und Autor.",
  "readwise.waitingBook": "{title}, {author}",
  "readwise.couldNotSave": "Das Token konnte nicht gespeichert werden.",
  "readwise.couldNotSync": "Die Markierungen konnten nicht geholt werden.",

  "theme.hint": "Wird im Konto gespeichert und gilt auf allen Geräten.",
  "theme.light": "Hell",
  "theme.dark": "Dunkel",
  "theme.system": "Systemeinstellung",
  "theme.systemHint":
    "Übernimmt, was auf diesem Handy oder Rechner eingestellt ist.",
  "theme.wallpaperOff":
    "Das Hintergrundmuster ist aus, weil das System mehr Kontrast verlangt.",
  "theme.summary": "{palette}, {mode}, {wallpaper}",
  "theme.change": "Farbwelt, hell oder dunkel und ein Hintergrundmuster wählen",

  "appearance.title": "Farbschema und Hintergrund",
  "appearance.intro": "Alles hier gilt sofort und wird im Konto gespeichert.",
  "appearance.preview": "Die Bibliothek in dieser Darstellung",
  "appearance.previewEmpty":
    "Auf diesem Gerät sind gerade keine Bücher geladen, also gibt es nichts Echtes zum Ansehen. Kurz in die Bibliothek wechseln und zurückkommen.",
  "appearance.mode": "Hell und dunkel",
  "appearance.palette": "Farbwelt",
  "appearance.paletteName.morocco": "Maroquin",
  "appearance.paletteName.emerald": "Smaragdgrün",
  "appearance.paletteName.mauveine": "Mauvein",
  "appearance.paletteName.cyanotype": "Cyanotypie",
  "appearance.attribution": "Farben von {source}.",
  "appearance.attributionOwn": "Eigene Farben dieses Projekts.",
  "appearance.constructedLight":
    "{palette} veröffentlicht keine helle Variante. Diese ist hier aus veröffentlichten Farben gebaut.",
  "appearance.constructedDark":
    "{palette} veröffentlicht keine dunkle Variante. Diese ist hier aus veröffentlichten Farben gebaut.",
  "appearance.wallpaper": "Hintergrundmuster",
  "appearance.wallpaperNone": "Keins",
  "appearance.wallpaperNoneHint": "Eine schlichte Seite.",
  "appearance.wallpaperSurprise": "Überrasch mich",
  "appearance.wallpaperSurpriseHint": "Bei jedem Besuch ein anderes.",
  "appearance.family.morris": "William Morris",
  "appearance.family.papers": "Buntpapiere",
  "appearance.family.ornament": "Andere Traditionen",
  "appearance.licences": "Woher das alles stammt",
  "appearance.licencesPalettes":
    "Die Farbwelten unten stehen unter der MIT-Lizenz, ihre Werte stammen aus dem jeweils eigenen Repository. Keines dieser Projekte unterstützt dieses hier.",
  "appearance.licencesMorris":
    "Die Morris-Musternamen bezeichnen die historischen Entwürfe, denen die Zeichnungen folgen. Dieses Projekt steht in keiner Verbindung zu Morris & Co und wird von dort nicht unterstützt.",
  "appearance.licencesSoftware":
    "Endpaper baut auf quelloffener Software anderer auf und liefert deren Lizenzen mit:",
  "appearance.licencesThirdParty": "Hinweise zu Software von Dritten",
  "appearance.licencesEngine": "Die Texterkennung zum Lesen gedruckter ISBN",
  "settings.language": "Sprache",
  "settings.languageHint": "Gilt nur auf diesem Gerät.",
  "settings.defaultLanguage": "Standardsprache für neue Besucher",
  "settings.language.en": "Englisch",
  "settings.language.de": "Deutsch",

  "settings.googleBooks": "Google Books",
  "settings.googleBooksEnable": "Zusätzliche Buchangaben aktivieren",
  "settings.googleBooksHint":
    "Fügt bei jedem Buch eine Schaltfläche hinzu, die Seitenzahl, Sprache und Kategorien ergänzt.",
  "settings.apiKey": "API-Schlüssel",
  "settings.apiKeyPlaceholder":
    "Neuen Schlüssel einfügen, um den gespeicherten zu ersetzen",
  "settings.apiKeySet": "Ein Schlüssel ist gespeichert ({preview}).",
  "settings.apiKeyMissing": "Noch kein Schlüssel gespeichert.",
  "settings.apiKeyClear": "Gespeicherten Schlüssel entfernen",
  "settings.apiKeyFromEnv":
    "Dieser Schlüssel kommt aus der Serverkonfiguration und lässt sich hier weder ändern noch anzeigen. GOOGLE_BOOKS_API_KEY wird dort geändert, wo die App bereitgestellt wird.",
  "settings.apiKeyHelp": "Wie bekomme ich einen Schlüssel?",
  "settings.apiKeyHint":
    "Einen in der Google Cloud Console anlegen und dafür die Books API aktivieren. Der Schlüssel wird nach dem Speichern nicht mehr angezeigt.",

  "settings.catalogueLogins": "Katalogzugänge",
  "settings.catalogueLoginsHint":
    "Manche Nationalbibliotheken antworten nur mit Zugangsdaten. Ein Zugang wird verschlüsselt gespeichert und ausschließlich an diesen Katalog gesendet. Nicht alle bieten eine verschlüsselte Verbindung an, deshalb bitte nur Zugangsdaten hinterlegen, die ausschließlich den Katalog öffnen.",
  "settings.credentialUsername": "Benutzername",
  "settings.credentialPassword": "Passwort",
  "settings.credentialSet": "Ein Zugang ist gespeichert ({preview}).",
  "settings.credentialMissing": "Kein Zugang gespeichert.",
  "settings.credentialSave": "Zugang speichern",
  "settings.credentialClear": "Gespeicherten Zugang entfernen",
  "settings.credentialFromEnv":
    "Dieser Zugang stammt aus der Serverkonfiguration und lässt sich hier weder ändern noch anzeigen. {variable} dort ändern, wo die App bereitgestellt wird.",
  "settings.credentialUnreadable":
    "Für diesen Katalog ist ein Zugang gespeichert, der sich nicht lesen lässt. Siehe den Verschlüsselungsschlüssel weiter unten.",
  "settings.credentialFromEnvBroken":
    "{variable} enthält keinen Benutzernamen und kein Passwort, getrennt durch einen Doppelpunkt, deshalb wird kein Zugang gesendet.",
  "settings.credentialShipped":
    "Dieser Katalog veröffentlicht einen Zugang für alle, und Endpaper verwendet ihn. Hat diese Bibliothek hier ein eigenes Konto, lässt es sich über die Schaltfläche neben dieser Zeile eintragen und wird dann stattdessen verwendet.",
  "settings.credentialUseOwn": "Eigenen Zugang dieser Bibliothek verwenden",

  "settings.credentialKey": "Verschlüsselungsschlüssel",
  "settings.credentialKeyHint":
    "Katalogzugänge und die Geheimnisse in diesen Einstellungen (der Google-Books-Schlüssel, das Webhook-Geheimnis, das Mail-Passwort und das Telegram-Bot-Token) werden mit diesem Schlüssel verschlüsselt. Er wird nie in die Datenbank geschrieben, deshalb enthält eine Sicherung nur Geheimnisse, die ohne ihn niemand lesen kann.",
  "settings.credentialKeyCost":
    "Geht dieser Schlüssel verloren oder wird er ersetzt, muss jeder hier gespeicherte Katalogzugang und jedes Einstellungsgeheimnis erneut eingegeben werden. Für das Wiederherstellen einer Sicherung auf einem anderen Gerät wird die Wiederherstellungsphrase gebraucht.",
  "settings.credentialKeyMissing":
    "Noch kein Verschlüsselungsschlüssel, deshalb lässt sich weder ein Zugang noch ein Einstellungsgeheimnis speichern.",
  "settings.credentialKeyPresent":
    "Ein Schlüssel liegt vor, verwahrt in {location}.",
  "settings.credentialKeyLocationEnv": "der Serverkonfiguration",
  "settings.credentialKeyLocationKeychain": "dem Schlüsselbund dieses Geräts",
  "settings.credentialKeyLocationFile": "einer Datei auf diesem Gerät",
  "settings.credentialKeyUnreadable":
    "{count} gespeicherte Zugänge lassen sich derzeit nicht lesen. Die Wiederherstellungsphrase eingeben oder die Zugänge entfernen.",
  "settings.credentialKeyUnreadableOne":
    "1 gespeicherter Zugang lässt sich derzeit nicht lesen. Die Wiederherstellungsphrase eingeben oder den Zugang entfernen.",
  "settings.credentialKeyUnreadableSettings":
    "{count} Einstellungsgeheimnisse lassen sich derzeit nicht lesen. Die Wiederherstellungsphrase eingeben oder jedes dort erneut eingeben, wo es eingestellt wird.",
  "settings.credentialKeyUnreadableSettingsOne":
    "1 Einstellungsgeheimnis lässt sich derzeit nicht lesen. Die Wiederherstellungsphrase eingeben oder es dort erneut eingeben, wo es eingestellt wird.",
  "settings.secretUnreadable":
    "Unter einem anderen Verschlüsselungsschlüssel gespeichert und nicht lesbar. Erneut eingeben oder die Wiederherstellungsphrase eingeben.",
  "settings.credentialKeyForget": "Diesen Schlüssel verwerfen",
  "settings.credentialKeyForgetHint":
    "Nur wenn die Wiederherstellungsphrase verloren ist. Jeder unter diesem Schlüssel gespeicherte Zugang und jedes Einstellungsgeheimnis muss danach erneut eingegeben werden.",
  "settings.credentialKeyCreate": "Verschlüsselungsschlüssel erstellen",
  "settings.credentialKeyShownOnce":
    "Diese 24 Wörter jetzt notieren und sicher verwahren. Die Wörter sind der Schlüssel, deshalb werden sie nur dieses eine Mal angezeigt.",
  "settings.credentialKeyPhraseTitle": "Die Wiederherstellungsphrase",
  "settings.credentialKeyDone": "Ist notiert",
  "settings.credentialKeyRestore": "Wiederherstellungsphrase eingeben",
  "settings.credentialKeyRestoreHint":
    "Die 24 Wörter in der notierten Reihenfolge eintippen. Groß- und Kleinschreibung sowie zusätzliche Leerzeichen spielen keine Rolle, ein falsches Wort wird abgelehnt statt übernommen.",
  "settings.credentialKeyRestoreSave": "Diese Phrase verwenden",
  "settings.credentialAdd": "Zugang hinzufügen für",
  "settings.credentialAddChoose": "Katalog auswählen",
  "settings.credentialChange": "Zugang ändern",
  "settings.credentialNeedsKeyFirst":
    "Zuerst unten einen Verschlüsselungsschlüssel erstellen, dann lässt sich ein Zugang speichern.",
  "settings.credentialKeyDismissConfirm":
    "Diese Wörter werden nicht erneut angezeigt. Sind sie notiert?",

  "settings.testAccounts": "Testkonten",
  "settings.testAccountsHint":
    "Konten mit einem selbst gewählten Passwort, um die Bibliothek so zu sehen, wie ein gewöhnliches Mitglied sie sieht. Diese Konten sind nie Administratoren und werden auf der Anmeldeseite nicht angeboten.",
  "settings.testAccountsReturnProxy":
    "Zum Zurückkehren im Menü den Eintrag Zurück zu meinem Konto wählen.",
  "settings.testAccountsReturnToken":
    "Zum Zurückkehren wieder mit dem eigenen Konto anmelden.",
  "settings.testAccountsEmpty": "Noch keine Testkonten.",
  "settings.testAccountsCreate": "Testkonto anlegen",
  "settings.testAccountsCreateFailed":
    "Das Konto konnte nicht angelegt werden.",
  "settings.testAccountsPasswordPlaceholder": "Passwort, mindestens 8 Zeichen",
  "settings.testAccountsAddress": "E-Mail-Adresse für dieses Konto, optional",
  "settings.testAccountsAddressPlaceholder": "E-Mail-Adresse (optional)",
  "settings.testAccountsAddressHint":
    "Verschickt wird noch nichts. Erinnerungen an überfällige Bücher gehen an das Postfach des Haushalts.",
  "settings.testAccountsSwitch": "Wechseln",
  "settings.testAccountsSwitchTo": "Zu {name} wechseln",
  "settings.testAccountsSwitchFailed":
    "Zu diesem Konto konnte nicht gewechselt werden.",
  "settings.testAccountsPasswordFor": "Passwort für {name}",

  // ── Account recovery and confirmation, the admin's half ─────────────────
  "settings.openToOutsiders":
    "Konten stehen Menschen außerhalb des Haushalts offen",
  "settings.openToOutsidersHint":
    "Eingeschaltet muss ein neues Konto seine Adresse bestätigen, bevor es sich anmelden kann. Für die bereits vorhandenen Konten ändert sich nichts.",
  "settings.resetRequests": "Anfragen zum Zurücksetzen",
  "settings.resetRequestsHint":
    "Ein Mitglied bittet darum, wieder hineinzukommen. Eine Freigabe erzeugt einen Code zum Vorlesen, der nur einmal sichtbar ist. Hier lässt sich keine Zurücksetzung anstoßen, das kann nur das Mitglied selbst.",
  "settings.resetRequestsEmpty": "Niemand wartet.",
  "settings.resetRequestsFailed": "Die Anfrage ließ sich nicht bearbeiten.",
  "settings.resetRequestsAsked": "Gefragt am {date}",
  "settings.resetRequestsApprovedBy": "Freigegeben von {name}",
  "settings.resetRequestsApprove": "Freigeben",
  "settings.resetRequestsApproveFor": "Zurücksetzung für {name} freigeben",
  "settings.resetRequestsDecline": "Ablehnen",
  "settings.resetRequestsDeclineFor": "Zurücksetzung für {name} ablehnen",
  "settings.resetRequestsCodeExpires": "Der Code gilt bis {time}.",
  "settings.resetRequestsCodeFor":
    "{name} diesen Code vorlesen. Er ist einmal sichtbar und gilt bis {time}.",
  "settings.stations": "Scanstationen",
  "settings.stationsHint":
    "Ein Telefon oder einen zweiten Schreibtisch als Scanstation anbinden. Die Station handelt als das gewählte Mitglied, kann nur die Scanseite benutzen, und jedes Buch, das sie hinzufügt, ist öffentlich.",
  "settings.stationsEmpty": "Noch keine Stationen.",
  "settings.stationsFailed": "Diese Station konnte nicht geändert werden.",
  "settings.stationsMember": "Handelt als",
  "settings.stationsLabel": "Name der Station",
  "settings.stationsLabelPlaceholder": "Regaltelefon",
  "settings.stationsShow": "Code anzeigen",
  "settings.stationsConfirm":
    "Der Code bindet ein Gerät als {name} an, nur für die Scanseite, bis zum Widerruf, bis eine Wiederherstellung es beendet oder 30 Tage vergangen sind. Nur diesem Gerät zeigen, nie auf einem öffentlich sichtbaren Bildschirm.",
  "settings.stationsConfirmShow": "Code anzeigen",
  "settings.stationsCancel": "Abbrechen",
  "settings.stationsQr": "Code, der {name} anbindet",
  "settings.stationsScan":
    "Mit der Kamera der Station scannen. Er bindet die Station als {name} an, gilt einmal und bis {time}.",
  "settings.stationsPending": "Wartet darauf, dass der Code gescannt wird",
  "settings.stationsEnrolled": "Angebunden am {date}, handelt als {name}",
  "settings.stationsEnded":
    "Durch eine Wiederherstellung oder durch Zeitablauf beendet. Für eine erneute Nutzung einen neuen Code zeigen.",
  "settings.stationsRevoke": "Widerrufen",
  "settings.stationsRevokeFor": "{name} widerrufen",
  "settings.stationsKind": "Was der Code anbindet",
  "settings.stationsKindStation": "Scanstation",
  "settings.stationsKindLectern": "Lesepult für Besucher",
  "settings.stationsLecternConfirm":
    "Der Code bindet einen Computer als Lesepult an. Es zeigt allen, die davor stehen, den Katalog im Haus und sonst nichts, bis zum Widerruf, bis eine Wiederherstellung es beendet oder 90 Tage vergangen sind. Nur diesem Computer zeigen, nie auf einem öffentlich sichtbaren Bildschirm.",
  "settings.stationsLecternScan":
    "Diese Adresse am Lesepult öffnen oder den Code mit seiner Kamera scannen. Er gilt einmal und bis {time}.",
  "settings.stationsLecternEnrolled":
    "Lesepult, angebunden am {date}, Zugang bis {end}",
  "settings.devicesUnderProxy":
    "Solange ein Proxy die Anmeldung für diese Bibliothek übernimmt, lässt sich kein Gerät anbinden; hier steht daher nichts.",
  "settings.devicesTitle": "Ein Gerät bittet um Anbindung",
  "settings.devicesHint":
    "Ein Gerät, das einen Admin gerufen hat, zeigt einen Code. Hier eingegeben zeigt er, als was sich das Gerät ausgibt, bevor es angebunden wird.",
  "settings.devicesCode": "Der Code, den das Gerät zeigt",
  "settings.devicesFind": "Gerät suchen",
  "settings.devicesFailed": "Das Gerät konnte nicht angebunden werden.",
  "settings.devicesApproved": "{name} ist angebunden.",
  "settings.devicesAskedStation":
    "Möchte eine Scanstation werden, angefragt von {address}, gültig bis {time}.",
  "settings.devicesAskedLectern":
    "Möchte ein Lesepult werden, angefragt von {address}, gültig bis {time}.",
  "settings.devicesApprove": "Dieses Gerät anbinden",
  "settings.devicesOnline": "Gerade online",
  "settings.devicesLastSeen": "Zuletzt gesehen {ago}",
  "settings.devicesNeverSeen": "Seit der Anbindung nicht gesehen",
  "settings.devicesPrinterChip": "{name}, {load}",
  "settings.devicesWriteFailed": "Das Gerät konnte nicht geändert werden.",
  "settings.devicesName": "Name",
  "settings.devicesRename": "Umbenennen",
  "settings.devicesReported": "Was es meldet",
  "settings.devicesReportedNever": "Es hat sich noch nicht gemeldet.",
  "settings.devicesReportedAt": "Gemeldet {ago}",
  "settings.devicesBrowser": "Browser: {browser}",
  "settings.devicesBrowserUnknown": "Browser: nicht angegeben",
  "settings.devicesCameras": "Kameras: {count}",
  "settings.devicesCamerasUnknown": "Kameras: nicht angegeben",
  "settings.devicesWedge": "Scannereingabe zuletzt {ago}",
  "settings.devicesWedgeNever": "Keine Scannereingabe gesehen",
  "settings.devicesUsb": "USB-Drucker: {printers}",
  "settings.devicesUsbNone": "USB-Drucker: keiner gefunden",
  "settings.devicesUsbUnknown": "USB-Drucker: nicht angegeben",
  "settings.devicesPrinters": "Drucker",
  "settings.devicesPrintersNone": "Kein Drucker angegeben.",
  "settings.devicesPrinterName": "Name des Druckers",
  "settings.devicesPrinterLoad": "Eingelegt",
  "settings.devicesPaper": "Papier {size}",
  "settings.devicesDeclare": "Drucker angeben",
  "settings.devicesRemove": "Entfernen",
  "settings.devicesRemoveFor": "{name} entfernen",
  "landing.title": "Wie wird dieses Gerät genutzt?",
  "landing.hint": "Anmelden oder dieses Gerät für die Bibliothek einrichten.",
  "landing.staff": "Anmeldung für das Personal",
  "landing.staffHint": "Mit einem Konto dieser Bibliothek anmelden.",
  "landing.station": "Dies ist eine Scanstation",
  "landing.stationHint":
    "Ein Telefon oder Tablet an den Regalen oder am Tresen, zum Scannen von Büchern.",
  "landing.lectern": "Dies ist ein Lesepult",
  "landing.lecternHint":
    "Ein Computer, an dem Besucher den Katalog durchsuchen.",
  "landing.needsAdmin": "Ein Admin bindet es an",
  "landing.stationSteps":
    "Oder ein Admin vor Ort öffnet Einstellungen, Daten und Konten, und zeigt dort einen Code für eine Scanstation. Diesen Code mit der Kamera dieses Geräts scannen. Er gilt einmal und nur wenige Minuten.",
  "landing.lecternSteps":
    "Oder ein Admin vor Ort öffnet Einstellungen, Daten und Konten, und zeigt dort einen Code für ein Lesepult. Die Adresse, die er enthält, an diesem Computer öffnen. Er gilt einmal und nur wenige Minuten.",
  "landing.askHint":
    "Ein Admin kann dieses Gerät von überall anbinden: Es zeigt einen Code, den der Admin unter Einstellungen, Daten und Konten eingibt.",
  "landing.askLabel": "Ein Name für dieses Gerät",
  "landing.ask": "Einen Admin rufen",
  "landing.asking": "Wird angefragt",
  "landing.askWaiting":
    "Diesen Code einem Admin geben. Die Seite geht von selbst weiter, sobald das Gerät angebunden ist.",
  "landing.askCode": "Code {code}",
  "landing.askAgain": "Erneut anfragen",
  "landing.askLapsed":
    "Kein Admin hat das Gerät rechtzeitig angebunden. Für einen neuen Code erneut anfragen.",
  "landing.askBusy":
    "Gerade fragen zu viele Geräte an. Später erneut versuchen.",
  "landing.askNotHttps":
    "Ein Gerät kann nur um Anbindung bitten, wenn die Bibliothek über HTTPS erreichbar ist.",
  "landing.askUnderProxy":
    "Geräte werden nicht angebunden, solange ein Proxy die Anmeldung für diese Bibliothek übernimmt.",
  "landing.askFailed":
    "Die Anfrage an einen Admin ist fehlgeschlagen. Erneut versuchen.",
  "landing.back": "Zurück zur Auswahl",
  "landing.otherWays": "Dieses Gerät anders nutzen",
  "station.joining": "Dieses Gerät wird als Scanstation angebunden",
  "station.noCode":
    "Diese Adresse enthält keinen Code. Den Code scannen, den ein Admin zeigt.",
  "station.notHttps":
    "Eine Scanstation braucht eine Bibliothek, die über HTTPS erreichbar ist.",
  "station.underProxy":
    "Scanstationen gibt es nicht, solange ein Proxy die Anmeldung für diese Bibliothek übernimmt.",
  "station.refused":
    "Dieser Code bindet keine Station an. Ein Admin kann einen neuen zeigen.",
  "station.banner": "Scanstation: {label}",
  "station.leave": "Diese Station verlassen",
  "station.leaveFailed": "Verlassen fehlgeschlagen. Bitte erneut versuchen.",
  "station.ended":
    "Diese Station funktioniert nicht mehr. Ein Admin kann sie erneut anbinden.",
  "station.signInInstead": "Selbst anmelden",
  "station.modes": "Was diese Station zeigt",
  "station.scanning": "Scannen",
  "station.catalogue": "Katalog",
  "station.pickups": "Abholungen",
  "station.findUsbPrinter": "USB-Drucker suchen",
  "lectern.joining": "Dieser Computer wird als Lesepult angebunden",
  "lectern.noCode":
    "Diese Adresse enthält keinen Code. Die Adresse öffnen, die ein Admin zeigt.",
  "lectern.notHttps":
    "Ein Lesepult braucht eine Bibliothek, die über HTTPS erreichbar ist.",
  "lectern.underProxy":
    "Lesepulte gibt es nicht, solange ein Proxy die Anmeldung für diese Bibliothek übernimmt.",
  "lectern.refused":
    "Dieser Code bindet kein Lesepult an. Ein Admin kann einen neuen zeigen.",
  "lectern.notJoined":
    "Dieser Computer ist kein Lesepult. Ein Admin bindet ihn in den Einstellungen an.",
  "lectern.passEnded":
    "Der Zugang dieses Lesepults ist abgelaufen. Das Personal kann ihn erneuern.",
  "lectern.pass": "{label}, Zugang bis {date}",
  "lectern.welcome": "Willkommensbildschirm",
  "lectern.myCard": "Mein Ausweis",
  "lectern.patronForgot": "Passwort vergessen? Bitte an der Theke fragen.",
  "lectern.patronIdle":
    "Die Anmeldung endet nach {seconds} Sekunden ohne Nutzung und {minutes} Minuten nach dem Anmelden.",
  "lectern.stillThere": "Noch da?",
  "lectern.stillThereText": "Die Anmeldung endet in {seconds} Sekunden.",
  "lectern.stillHere": "Weiter angemeldet bleiben",
  "lectern.ask.open": "Diesen Titel bestellen",
  "lectern.ask.cardLabel": "Ausweisnummer",
  "lectern.ask.send": "Senden",
  "lectern.ask.sending": "Wird gesendet...",
  "lectern.ask.sent":
    "Danke. Wer den Ausweis besitzt, erfährt per Mail, was aus der Bestellung wurde.",
  "lectern.ask.mistyped":
    "Das ist keine Ausweisnummer. Bitte die Nummer prüfen.",
  "lectern.ask.tooMany":
    "Dieses Lesepult nimmt gerade keine Bestellungen an. Bitte an der Ausleihe fragen.",
  "lectern.ask.failed":
    "Die Bestellung ist nicht angekommen. Bitte an der Ausleihe fragen.",
  "refusedRequests.line": "{date}: {why}",
  "refusedRequests.card_expired": "der Ausweis war abgelaufen",
  "refusedRequests.patron_blocked": "der Ausweis war für Ausleihen gesperrt",
  "refusedRequests.fee_blocked": "auf dem Ausweis waren Gebühren offen",
  "refusedRequests.request_limit":
    "die Grenze offener Bestellungen war erreicht",
  "refusedRequests.already_requested": "der Titel war schon bestellt",
  "refusedRequests.already_has_it":
    "der Titel war auf diesen Ausweis schon ausgeliehen",
  "refusedRequests.not_holdable": "der Titel wird nicht verliehen",
  "refusedRequests.no_copy_in": "kein Exemplar konnte zurückgelegt werden",
  "refusedRequests.unseen": "Ein nicht sichtbarer Titel",
  "catalogueFilters.label": "Katalog eingrenzen",
  "catalogueFilters.anyTag": "Alle Schlagwörter",
  "catalogueFilters.anyFormat": "Alle Formate",
  "catalogueFilters.anySeries": "Alle Reihen",
  "catalogueFilters.anyLanguage": "Alle Sprachen",
  "visit.search": "Im Katalog suchen...",
  "visit.searchLabel": "Im Katalog suchen",
  "visit.copyIn": "Nur Titel, die gerade im Regal stehen",
  "visit.copiesIn": "{in} von {copies} da",
  "visit.noCopies": "Kein Exemplar im Regal",
  "visit.places": "Standort: {places}",
  "visit.callNumbers": "Signatur: {numbers}",
  "visit.closedTitle": "Hier ist kein Katalog",
  "visit.closedHint":
    "Der Katalog im Haus antwortet nur, solange der Bibliotheksmodus an ist.",
  "settings.verification": "Kontobestätigung",
  "settings.verificationHint":
    "Ein Konto zu bestätigen heißt, dass die hinterlegte Adresse dieser Person gehört. Das wird mit dem eigenen Namen festgehalten.",
  "settings.verificationConfirm": "Bestätigen",
  "settings.verificationConfirmFor": "Konto {name} bestätigen",
  "settings.verificationFailed": "Das Konto ließ sich nicht bestätigen.",
  "settings.verificationWaiting": "Wartet auf Bestätigung",
  "settings.verificationNoAddress":
    "Keine Adresse, es kann kein Code gesendet werden.",
  "settings.verificationElsewhere":
    "Wird von einem Verzeichnis angemeldet, hier gibt es nichts zu bestätigen.",
  "settings.verificationBySomebody": "Bestätigt von {name}",
  "settings.verificationByEmail": "Bestätigt durch einen Code an eine Adresse",
  "settings.verificationNotAsked": "Bestätigt, weil niemand gefragt wurde",

  // ── Erinnerungen an überfällige Bücher ──────────────────────────────────
  "settings.overdue": "Erinnerungen an überfällige Bücher",
  "settings.overdueEnable": "Erinnerung an einen Webhook senden",
  "settings.overdueHint":
    "Endpaper schaut stündlich nach und sendet über jeden eingeschalteten Kanal eine Nachricht mit den Ausleihen, die angemahnt werden. Gibt es nichts anzumahnen, wird nichts gesendet.",
  "settings.overduePrivacyNote":
    "Private Bücher werden über keinen Kanal mitgesendet. Jeder Kanal hier landet an einem Ort ohne ein einzelnes Konto dahinter, dort wäre ein privater Titel für alle lesbar, die mitlesen. Überfällige private Bücher erscheinen weiterhin in der Ausleihliste ihrer Besitzerin oder ihres Besitzers.",
  "settings.overdueUrl": "Webhook Adresse",
  "settings.overdueUrlPlaceholder": "https://example.org/hooks/books",
  "settings.overdueSecret": "Signaturgeheimnis",
  "settings.overdueSecretPlaceholder":
    "Neues Geheimnis einfügen, um das gespeicherte zu ersetzen",
  "settings.overdueSecretShow": "Signaturgeheimnis anzeigen",
  "settings.overdueSecretHide": "Signaturgeheimnis verbergen",
  "settings.overdueSecretSet": "Ein Geheimnis ist gespeichert ({preview}).",
  "settings.overdueSecretMissing":
    "Kein Geheimnis gespeichert. Mit einem kann die Gegenstelle prüfen, ob die Nachricht wirklich von hier kommt.",
  "settings.overdueSecretClear": "Gespeichertes Geheimnis entfernen",
  "settings.overdueDays": "Tage zwischen zwei Erinnerungen zur selben Ausleihe",
  "settings.overdueDaysHint":
    "Eine Ausleihe wird erst wieder angemahnt, wenn so viele Tage seit der letzten Erinnerung vergangen sind.",
  "settings.overdueUrlSave": "Adresse speichern",
  "settings.overdueSecretSave": "Geheimnis speichern",
  "settings.overdueDaysSave": "Abstand speichern",
  "settings.overdueInboxLine":
    "Zahlen der Ausleihtheke in die Erinnerung aufnehmen",
  "settings.overdueInboxLineHint":
    "Solange etwas zu holen oder zu bedienen ist, nennt die Erinnerung die Anzahl von beidem, und ändern sich die beiden Zahlen, gehen sie auch für sich allein an die Kanäle der Erinnerung: nur Zahlen, nie ein Titel.",
  "settings.overdueSendNow": "Jetzt senden",
  "settings.overdueSending": "Wird gesendet...",
  "settings.overdueSent": "Gesendet, mit {count} Ausleihen.",
  "settings.overdueNothingSent": "Es wurde nichts gesendet.",
  "settings.overdueNotSentDisabled":
    "Es wurde nichts gesendet: Die Erinnerungen sind ausgeschaltet.",
  "settings.overdueNotSentNoUrl":
    "Es wurde nichts gesendet: Es ist keine Webhook Adresse gespeichert.",
  "settings.overdueNotSentNothingDue":
    "Es wurde nichts gesendet: Es ist nichts überfällig.",
  "settings.overdueNotSentUnreachable":
    "Der Webhook war nicht erreichbar, es wurde nichts gesendet. Die Ausleihen werden beim nächsten Versuch erneut angemahnt.",
  "settings.overdueSkippedPrivate":
    "{count} private Bücher wurden ausgelassen.",
  "settings.overdueNotSentMisconfigured":
    "Es wurde nichts gesendet: Ein Kanal ist eingeschaltet und seine Einstellungen sind unbrauchbar. Welcher, steht unten.",
  "settings.overdueNotSentInAppOnly":
    "Nach außen wurde nichts gesendet: Der Hinweis in der App ist der einzige eingeschaltete Kanal, und alle Mitglieder lesen ihn in der Bibliothek.",
  "settings.overdueNotSentUnexpected":
    "Es wurde nichts gesendet: Ein Kanal ist auf eine Weise fehlgeschlagen, mit der die App nicht gerechnet hat. Welcher, steht unten, und das Serverprotokoll nennt die Ursache.",
  "settings.overdueSenderInApp": "In der App",
  "settings.overdueSenderWebhook": "Webhook",
  "settings.overdueSenderEmail": "E-Mail",
  "settings.overdueSenderTelegram": "Telegram",
  "settings.overdueSenderSent": "{sender}: gesendet.",
  "settings.overdueSenderFailed": "{sender}: {detail}",
  "settings.overdueRowDisabled": "ausgeschaltet.",
  "settings.overdueRowNoUrl": "keine Adresse gespeichert.",
  "settings.overdueRowNothingDue": "nichts zu senden.",
  "settings.overdueRowUnreachable":
    "nicht erreichbar. Es wird erneut versucht.",
  "settings.overdueRowMisconfigured": "die Einstellungen sind unbrauchbar.",
  "settings.overdueRowInAppOnly": "nach außen nichts zu senden.",
  "settings.overdueRowUnexpected":
    "auf unerwartete Weise fehlgeschlagen. Das Serverprotokoll nennt die Ursache.",
  "settings.overdueRowNothingSent": "nichts gesendet.",

  // ── Die eigene Mahnung an Benutzer:innen (#24) ──────────────────────────
  "settings.overdueSenderPatronMail": "E-Mail an Benutzer:innen",
  "settings.overdueSenderPickupReady": "E-Mail: liegt zur Abholung bereit",
  "settings.overdueSenderPickupLapsing": "E-Mail: geht bald zurück ins Regal",
  "settings.overdueSenderDueSoon": "E-Mail: bald fällig",
  "settings.overdueSenderExpiry": "E-Mail: Anmeldung läuft ab",
  "settings.overdueSenderAutoRenewal": "E-Mail: automatische Verlängerung",
  "settings.overdueNotSentNoAddress":
    "Es wurde nichts gesendet: Für eine überfällige Ausleihe hat die Benutzerin oder der Benutzer keine brauchbare E-Mail-Adresse. Trag eine ein oder schalte die E-Mail an Benutzer:innen aus.",
  "settings.overdueRowNoAddress":
    "für eine Benachrichtigung fehlt eine brauchbare E-Mail-Adresse.",
  "settings.patronMail": "E-Mail an Benutzer:innen",
  "settings.patronMailEnable":
    "Benutzer:innen per E-Mail an die eigenen überfälligen Ausleihen erinnern",
  "settings.patronMailHint":
    "Eine Nachricht an jede Benutzerin und jeden Benutzer, an die Adresse aus dem eigenen Eintrag, mit nur den Ausleihen dieser Person. Gesendet wird über den Mailserver oben, und jede Ausleihe wird höchstens einmal pro Erinnerungsabstand angemahnt. Der erste Lauf schreibt an alle mit einer überfälligen Ausleihe, gleich wie lange sie schon überfällig ist. Das Einschalten des Bibliotheksmodus schaltet diese und die E-Mail an den Haushalt einmalig ein, sofern keine von beiden schon eigens eingestellt wurde; das Ausschalten ändert keine von beiden.",
  "settings.public.modeTurnsOnNotices":
    "Beim ersten Einschalten werden auch die Mahn-E-Mails an jede Benutzerin und jeden Benutzer und an den Haushalt eingeschaltet, sofern sie nicht schon eigens eingestellt wurden. Beide stehen unter Ausleihe.",
  "settings.pickupMailEnable":
    "Benutzer:innen per E-Mail benachrichtigen, wenn ein zurückgelegtes Exemplar bereitliegt",
  "settings.pickupMailHint":
    "Eine Nachricht, einmalig, an die Adresse aus dem eigenen Eintrag, mit jedem Exemplar, das an der Ausleihe bereitliegt, und dem letzten Abholtag. Auch ein privates Buch wird genannt, da das Exemplar nur für diese Person zurückgelegt ist, aber nie das eines anderen Menschen. Gesendet wird über den Mailserver oben. Wer keine brauchbare Adresse hat, erfährt es nicht, und das wird hier gemeldet. Der Bibliotheksmodus schaltet dies nicht ein. Derselbe Schalter sendet eine Erinnerung, bevor ein Exemplar zurück ins Regal geht, an alle, die schon von der Bereitstellung wissen.",
  "settings.pickupLapsingDays":
    "Tage vor dem Rückstellen eines Exemplars, an denen erinnert wird",
  "settings.pickupLapsingDaysHint":
    "Ging die Bereitstellungs-E-Mail erst innerhalb dieser Tage vor dem letzten Abholtag hinaus, folgt keine Erinnerung mehr, da jene E-Mail den Tag schon nannte.",
  "settings.dueSoonMailEnable":
    "Benutzer:innen per E-Mail erinnern, bevor Ausleihen fällig werden",
  "settings.dueSoonMailHint":
    "Eine Nachricht an jede Person, an die Adresse aus dem eigenen Eintrag, mit jeder bald fälligen Ausleihe und deren Fälligkeitsdatum. Jede Ausleihe wird einmal genannt; nach einer Verlängerung erneut mit dem neuen Datum. Auch ein privates Buch wird genannt, da die Person es in Händen hat, aber nie das eines anderen Menschen. Nie für eine Lesesaal-Ausleihe. Gesendet wird über den Mailserver oben. Der Bibliotheksmodus schaltet dies nicht ein.",
  "settings.dueSoonDays":
    "Tage vor dem Fälligkeitsdatum, an denen erinnert wird",
  "settings.dueSoonDaysHint":
    "Eine schon überfällige Ausleihe bleibt der Mahn-E-Mail überlassen. Eine Ausleihe mit kürzerer Leihfrist wird binnen einer Stunde nach der Ausgabe gemeldet.",
  "settings.expiryMailEnable":
    "Benutzer:innen per E-Mail erinnern, bevor die Anmeldung abläuft",
  "settings.expiryMailHint":
    "Eine Nachricht an jede Person, an die Adresse aus dem eigenen Eintrag, 30 Tage vor dem Ende der Anmeldung. Wer keine Adresse im Eintrag hat, wird übergangen. Jedes Ende wird einmal genannt; nach einer Verlängerung das neue Ende, sobald es naht. Gesendet wird über den Mailserver oben. Der Bibliotheksmodus schaltet dies nicht ein.",
  "settings.daysSave": "Tage speichern",
  "settings.holds.title": "Vormerkungen",
  "settings.holds.pauseMaxDays": "Längste Pause einer Vormerkung, in Tagen",
  "settings.holds.pauseMaxDaysHint":
    "Eine Vormerkung lässt sich höchstens so viele Tage im Voraus pausieren, von der Person selbst oder für sie an der Ausleihe. Eine pausierte Vormerkung behält den Platz in der Warteschlange, eine lange Pause hält also alle dahinter auf.",
  "settings.reshelving.title": "Rückgaben",
  "settings.reshelving.hours":
    "Stunden, die ein zurückgegebenes Exemplar auf dem Weg ins Regal ist",
  "settings.reshelving.hoursHint":
    "So viele Stunden nach einer Rückgabe zeigt die Ausleihe, dass das Exemplar noch auf dem Weg ins Regal ist, statt es als im Regal zu zeigen. Ausleihen und für eine Vormerkung zurücklegen lässt es sich trotzdem. Bei 0 steht ein zurückgegebenes Exemplar sofort im Regal.",
  "settings.reshelving.save": "Stunden speichern",
  "settings.patronMailPrivacyNote":
    "Diese geht an die Person, die das Buch hat, und nennt deshalb auch ein privates Buch, das sie ausgeliehen hat, aber nie die Ausleihe eines anderen Menschen. Fehlt einer Benutzerin oder einem Benutzer die E-Mail-Adresse, wird das hier gemeldet statt übergangen.",

  // ── Erinnerungen in der App, und ob ein Kanal funktioniert ──────────────
  "settings.inApp": "In der App",
  "settings.inAppEnable": "Überfällige Ausleihen in der App anzeigen",
  "settings.inAppHint":
    "Ein Hinweis auf der Bibliotheksseite und die Seite mit den überfälligen Ausleihen, auf die er verweist. Wird er ausgeschaltet, bleibt diese Seite leer, alle anderen Kanäle laufen weiter. Dies ist der einzige Kanal, für den nichts eingerichtet werden muss, deshalb ist er von Anfang an eingeschaltet.",
  "settings.inAppPrivacyNote":
    "Dieser Kanal hat eine Leserin oder einen Leser, deshalb gilt der Hinweis oben für ihn nicht: Jede Person sieht die überfälligen Ausleihen, die sie verliehen oder ausgeliehen hat, einschließlich ihrer eigenen privaten Bücher, und niemals die anderer. Im Bibliotheksmodus sieht jede Person stattdessen alle überfälligen Ausleihen der Bibliothek, und weiterhin nie ein privates Buch, das jemand anderes angelegt hat.",
  "settings.senderHealthNotYet":
    "Noch nicht gelaufen. Diese gehen stündlich raus, und nur wenn es etwas zu senden gibt.",
  "settings.senderHealthWorking": "Funktioniert. Zuletzt gelaufen am {when}.",
  "settings.senderHealthFailedOnce":
    "Der letzte Versuch ist fehlgeschlagen: {detail} Es wird erneut versucht.",
  "settings.senderHealthBroken":
    "Funktioniert seit dem {since} nicht mehr. Der letzte Versuch war am {when}: {detail}",

  // ── Erinnerungen per Mail und Chat ──────────────────────────────────────
  "settings.senders": "Erinnerungen per Mail und Chat",
  "settings.sendersHint":
    "Dieselbe Erinnerung über Kanäle, die ein Haushalt ohnehin hat. Jeder wird einzeln eingeschaltet, und jeder eingeschaltete bekommt dieselbe Nachricht.",
  "settings.sendersPrivacyNote":
    "Beide landen in einem Postfach oder einem Chat, den mehrere Menschen lesen. Private Bücher bleiben dort genauso außen vor wie beim Webhook.",

  "settings.mail": "E-Mail",
  "settings.mailEnable": "Erinnerung per E-Mail senden",
  "settings.mailHint":
    "Eine Nachricht an das Postfach des Haushalts, mit denselben Ausleihen.",
  "settings.mailServer": "Mailserver",
  "settings.mailServerPlaceholder": "smtp.example.org",
  "settings.mailPort": "Port",
  "settings.mailUsername": "Mail Benutzername",
  "settings.mailUsernamePlaceholder":
    "Leer lassen, wenn der Server keine Anmeldung braucht",
  "settings.mailPassword": "Mail Passwort",
  "settings.mailPasswordPlaceholder":
    "Neues Passwort einfügen, um das gespeicherte zu ersetzen",
  "settings.mailPasswordShow": "Mailpasswort anzeigen",
  "settings.mailPasswordHide": "Mailpasswort verbergen",
  "settings.mailPasswordSet": "Ein Passwort ist gespeichert ({preview}).",
  "settings.mailPasswordMissing": "Kein Passwort gespeichert.",
  "settings.mailPasswordSave": "Passwort speichern",
  "settings.mailPasswordClear": "Gespeichertes Passwort entfernen",
  "settings.mailSecurity": "Verschlüsselung",
  "settings.mailSecurityStartTls": "STARTTLS",
  "settings.mailSecurityTls": "TLS",
  "settings.mailSecurityNone": "Keine",
  "settings.mailSecurityHint":
    "Zertifikate und Hostnamen werden immer geprüft, und nichts hier kann das abschalten. Ein Passwort ohne Verschlüsselung wird abgelehnt, denn es ginge im Klartext über das Netz.",
  "settings.mailFrom": "Absenderadresse",
  "settings.mailFromPlaceholder": "library@example.org",
  "settings.mailTo": "Erinnerungen senden an",
  "settings.mailToPlaceholder": "house@example.org",
  "settings.mailToHint":
    "Eine Adresse, oder mehrere durch Kommas getrennt. Höchstens zehn.",
  "settings.mailSave": "Mail Einstellungen speichern",
  "settings.mailFromEnv":
    "Diese Installation setzt {fields} in ihrer Umgebung, diese Felder sind hier deshalb fest.",

  "settings.telegram": "Telegram",
  "settings.telegramEnable": "Erinnerung an einen Telegram Chat senden",
  "settings.telegramHint":
    "Eine Nachricht an einen Chat, nicht an jede Person einzeln. Ein Bot kann niemandem schreiben, der ihm nicht zuerst geschrieben hat, deshalb würde ein Versand pro Person für alle stillschweigend fehlschlagen, die diesen Schritt auslassen.",
  "settings.telegramToken": "Bot Token",
  "settings.telegramTokenPlaceholder":
    "Neues Token einfügen, um das gespeicherte zu ersetzen",
  "settings.telegramTokenShow": "Bot Token anzeigen",
  "settings.telegramTokenHide": "Bot Token verbergen",
  "settings.telegramTokenSet": "Ein Token ist gespeichert ({preview}).",
  "settings.telegramTokenMissing":
    "Kein Token gespeichert. Mit @BotFather einen Bot anlegen und das Token einfügen, das er nennt.",
  "settings.telegramTokenSave": "Token speichern",
  "settings.telegramTokenClear": "Gespeichertes Token entfernen",
  "settings.telegramChat": "Chat Id",
  "settings.telegramChatPlaceholder": "-1001234567890",
  "settings.telegramChatHint":
    "Die Nummer der Gruppe, in die der Bot aufgenommen wurde, oder ein @Name für einen öffentlichen Kanal.",
  "settings.telegramChatSave": "Chat Id speichern",
  "settings.telegramFromEnv":
    "Diese Installation setzt das in ihrer Umgebung, hier ist es deshalb fest.",

  "settings.goodreads": "Goodreads",
  "settings.goodreadsEnable": "Goodreads Links anzeigen",
  "settings.goodreadsHint":
    "Fügt neben jedem Titel einen Link hinzu, der bei Goodreads sucht.",
  "settings.openAccess.title": "Open Access",
  "settings.openAccess.addressLabel": "Kontaktadresse für Unpaywall",
  "settings.openAccess.addressHint":
    "Unpaywall verlangt sie von jedem Aufrufer, und sie verlässt diesen Server mit jeder Suche, ob ein Mitglied sie auf einer Buchseite startet oder ein Lauf über die Bibliothek. Besser eine Funktionsadresse als die einer Person. Leer heißt: Nur Crossref wird gefragt.",
  "settings.openAccess.addressSave": "Adresse speichern",
  "settings.linkResolver.title": "Linkresolver der Bibliothek",
  "settings.linkResolver.addressLabel": "Adresse des Linkresolvers (OpenURL)",
  "settings.linkResolver.addressHint":
    'Jede Buchseite verlinkt dann darauf als "In meiner Bibliothek finden" und übergibt Titel, ISBN und DOI des Buchs. Eine Adresse mit http oder https. Leer bedeutet: kein solcher Link.',
  "settings.linkResolver.addressSave": "Adresse speichern",
  "settings.openAccessRun.title":
    "Freie Onlineausgaben für die ganze Bibliothek",
  "settings.openAccessRun.hint":
    "Fragt Crossref und dann Unpaywall nach jedem sichtbaren Buch im Bestand mit ISBN und ohne DOI, ein Buch pro Sekunde. Der Lauf arbeitet auf dem Server weiter, während anderes erledigt wird. Ein Neustart des Servers beendet ihn und verwirft seine Angebote; danach wird er hier neu gestartet.",
  "settings.openAccessRun.start": "Lauf starten",
  "settings.openAccessRun.stop": "Lauf anhalten",
  "settings.openAccessRun.state.running": "Läuft",
  "settings.openAccessRun.state.stopping": "Wird angehalten",
  "settings.openAccessRun.state.finished": "Abgeschlossen",
  "settings.openAccessRun.state.stopped": "Angehalten",
  "settings.openAccessRun.state.failed": "Vorzeitig beendet",
  "settings.openAccessRun.progress":
    "{done} von {total} Büchern abgefragt, {failed} von einem Dienst abgelehnt.",
  "settings.openAccessRun.none": "Keine Angebote zu prüfen.",
  "settings.openAccessRun.keepDoi": "DOIs übernehmen",
  "settings.openAccessRun.keepLink": "Links übernehmen",
  "settings.openAccessRun.keep": "Übernehmen",
  "settings.openAccessRun.keepSelected": "Auswahl übernehmen",
  "settings.openAccessRun.selectAll": "Alle Angebote auswählen",
  "settings.openAccessRun.select": "{title} auswählen",
  "settings.openAccessRun.noCopy": "Keine freie Ausgabe bekannt",
  "settings.openAccessRun.accepted":
    "{kept} übernommen, {notKept} nicht übernommen.",
  "settings.openAccessRun.failed":
    "Der Lauf konnte nicht gestartet oder geändert werden.",

  // ── Bewertung und Lesedaten ─────────────────────────────────────────────
  "rating.label": "Eigene Bewertung",
  "rating.clear": "Bewertung entfernen",
  "rating.setTo": "Mit {stars} von 5 bewerten",
  "rating.unrated": "Nicht bewertet",
  "rating.averageLabel": "Durchschnittliche Bewertung",

  "reading.started": "Begonnen am {date}",
  "reading.finished": "Beendet am {date}",
  "reading.finishedThisYear": "Dieses Jahr beendet",

  // ── Lesefortschritt ─────────────────────────────────────────────────────
  "progress.label": "Lesefortschritt",
  "progress.none": "Noch nichts erfasst.",
  "progress.onPage": "Seite {page}",
  "progress.onPageOf": "Seite {page} von {total}",
  "progress.atPercent": "{percent}% gelesen",
  "progress.unit": "Seite oder Prozent erfassen",
  "progress.unitPage": "Seite",
  "progress.unitPercent": "Prozent",
  "progress.pagePlaceholder": "Erreichte Seite",
  "progress.percentPlaceholder": "Gelesene Prozent",
  "progress.minutes": "Gelesene Minuten",
  "progress.minutesPlaceholder": "Minuten",
  "progress.minutesRead": "{minutes} Min.",
  "progress.record": "Fortschritt erfassen",
  "progress.removeEntry": "Diesen Eintrag entfernen",

  // ── Reihe ───────────────────────────────────────────────────────────────
  "series.label": "Reihe",
  "series.title": "Reihen",
  "series.placeholder": "Name der Reihe",
  "series.numberPlaceholder": "Nr.",
  "series.partOf": "{name}, Band {index}",
  "series.partOfUnnumbered": "Teil von {name}",
  "series.bookCount": "{count} Bücher",
  "series.missing": "Fehlt: {numbers}",
  "series.complete": "Keine Lücken",
  "series.none": "Noch keine Reihen",
  "series.noneHint":
    "Bei einem Buch eine Reihe eintragen, dann erscheint sie hier",
  "series.viewAll": "Ganze Reihe ansehen",
  "series.couldNotLoad": "Die Reihen konnten nicht geladen werden.",

  // ── Standort ────────────────────────────────────────────────────────────
  "location.label": "Wo es steht",
  "location.placeholder": "Wohnzimmer Regal 3",
  "location.unset": "Nicht erfasst",
  "location.filterAll": "Überall",
  "location.hint": "Freier Text. So, wie man es auch sagen würde.",
  "location.carriedOver":
    "Bleibt für das nächste Buch stehen, damit ein ganzes Regal nur einmal getippt wird.",
  "location.batchLabel": "Regal für alles aus diesem Durchgang",

  // ── Vom letzten Buch übernommen ───────────────────────────────────────
  "carry.heading": "Vom letzten Buch übernommen",
  "carry.hint":
    "Alles beginnt wie beim zuletzt hinzugefügten Buch und lässt sich für dieses Buch ändern oder leeren.",
  "carry.privateNotice":
    "Dieses Buch ist zunächst privat, weil das zuletzt hinzugefügte Buch privat war. Niemand sonst sieht es.",
  "carry.makePublic": "Für alle sichtbar machen",
  "carry.clearDate": "Leeren",

  // ── Sammlungen ──────────────────────────────────────────────────────────
  "collections.title": "Sammlungen",
  "collections.label": "Sammlung",
  "collections.none": "In keiner Sammlung",
  "collections.filterAll": "Alle Sammlungen",
  "collections.filterUnfiled": "In keiner Sammlung",
  "collections.bookCount": "{count} Bücher",
  "collections.empty": "Noch keine Sammlungen",
  "collections.emptyHint":
    "Eine Sammlung teilt das Regal auf: gedruckt und digital, behalten und verkauft, Mein und Dein. Ein Buch liegt in genau einer Sammlung, also die wichtigste Aufteilung wählen; für alles andere gibt es Schlagwörter.",
  "collections.explain":
    "Eine Sammlung gruppiert Bücher. Sie versteckt keines: wer ein Buch sehen kann, hängt weiterhin davon ab, ob es privat ist. Eine Sammlung selbst erscheint in der Liste, wenn sie ein sichtbares Buch enthält, wenn ein sichtbares Buch daraus im Papierkorb liegt oder wenn sie leer ist.",
  "collections.newName": "Name",
  "collections.newPlaceholder": "E-Books",
  "collections.create": "Sammlung anlegen",
  "collections.creating": "Wird angelegt...",
  "collections.rename": "Umbenennen",
  "collections.renamePrompt": "Wie soll diese Sammlung heißen?",
  "collections.prefix": "Signaturpräfix",
  "collections.prefixPrompt":
    "Mit welchem Präfix soll jede Signatur in dieser Sammlung beginnen? Leer lassen für keines.",
  "collections.prefixShown": "Signaturen beginnen mit {prefix}",
  "collections.delete": "Löschen",
  "collections.deleteConfirm":
    '"{name}" löschen? Die {count} Bücher darin bleiben in der Bibliothek, dann ohne Sammlung.',
  "collections.deleteRestrictedConfirm":
    '"{name}" löschen? Die {count} Bücher darin bleiben in der Bibliothek, dann ohne Sammlung, und alle Mitglieder sehen dann jene, die nicht privat sind.',
  "collections.browse": "Diese Bücher anzeigen",
  "collections.reserved": "Nicht ausleihbar",
  "collections.markReserved": "Als nicht ausleihbar markieren",
  "collections.markOpen": "Wieder ausleihbar machen",
  "collections.restricted": "Nur für Admins",
  "collections.markRestricted": "Nur für Admins sichtbar machen",
  "collections.markUnrestricted": "Für alle Mitglieder sichtbar machen",
  "collections.approval": "Ausleihe nur mit Freigabe durch Admins",
  "collections.readingRoom": "Lesesaal: Ausleihe nur für den Tag",
  "collections.markApproval": "Ausleihe an Freigabe durch Admins binden",
  "collections.markReadingRoom": "Nur im Lesesaal ausleihen",
  "collections.unrestrictConfirm":
    '"{name}" für alle Mitglieder sichtbar machen? Jedes Exemplar darin, das nicht privat ist, wird dann für alle sichtbar.',
  "collections.couldNotLoad": "Die Sammlungen konnten nicht geladen werden.",
  "collections.saving": "Wird einsortiert...",
  "collections.movesTo":
    "Exemplare wandern {count} Tage nach dem Hinzufügen nach {name}",
  "collections.movesToHidden": "eine andere Sammlung",
  "collections.setMoves": "Exemplare von selbst weiterstellen",
  "collections.stopMoves": "Nicht mehr weiterstellen",
  "collections.movesAfterDays": "Tage nach dem Hinzufügen",
  "collections.movesToCollection": "Weiter nach",
  "collections.refusedMovesToItself":
    "Eine Sammlung kann Exemplare nicht zu sich selbst weiterstellen.",
  "collections.refusedMovesToRestricted":
    "Exemplare können nicht von selbst in eine Sammlung wandern, die nur Admins sehen.",
  "collections.refusedMovesInALoop":
    "Die Exemplare jener Sammlung wandern hierher zurück, also gingen dieselben Exemplare ewig im Kreis.",
  "collections.refusedMovedTo":
    "Die Exemplare einer anderen Sammlung wandern in diese. Zuerst jene Regel beenden.",
  "collections.refusedMovesFromRestricted":
    "Exemplare können nicht von selbst aus einer Sammlung wandern, die nur Admins sehen.",
  "collections.refusedMovesOn":
    "Die Exemplare dieser Sammlung wandern von selbst weiter. Zuerst diese Regel beenden.",

  // ── Benutzer:innen ──────────────────────────────────────────────────────
  // Die Wörter einer Bibliothek: Benutzer:in, Anmeldung, Neuanmeldung,
  // Benutzerkonto suchen. Nie "Kunde".
  "patrons.title": "Benutzer:innen",
  "patrons.explain":
    "Die Menschen, die hier ausleihen, ohne ein Konto in dieser Bibliothek zu haben. Mitglieder finden sie hier am Schalter und legen sie dort an; ändern können sie nur Admins.",
  "patrons.search": "Benutzerkonto suchen",
  "patrons.searchPlaceholder": "Name, E-Mail oder Ausweisnummer",
  "patrons.searchHint":
    "Benutzer:innen lassen sich über Name, E-Mail oder Ausweisnummer finden.",
  "patrons.noMatch": "Kein Benutzerkonto passt zu dieser Suche.",
  "patrons.contactNotice.sent":
    "{name} hat per Mail erfahren, welche Kontaktdaten sich geändert haben, nie die neuen Angaben.",
  "patrons.contactNotice.noMail":
    "Gespeichert. Keine Benachrichtigung an {name}: Mail ist nicht eingerichtet.",
  "patrons.contactNotice.noAddress":
    "Gespeichert. Keine Benachrichtigung an {name}: Im Datensatz steht keine E-Mail-Adresse.",
  "patrons.capped":
    "Die ersten {count} Treffer. Eine genauere Suche findet den Rest.",
  "patrons.couldNotLoad": "Die Suche nach Benutzer:innen ist fehlgeschlagen.",
  "patrons.couldNotSave": "Das Benutzerkonto konnte nicht gespeichert werden.",
  "patrons.couldNotDelete": "Das Benutzerkonto konnte nicht gelöscht werden.",
  "patrons.new": "Neuanmeldung",
  "patrons.newTitle": "Neuanmeldung",
  "patrons.editTitle": "{name} bearbeiten",
  "patrons.register": "Neu anmelden",
  "patrons.registering": "Wird angemeldet...",
  "patrons.surname": "Nachname",
  "patrons.givenNames": "Vornamen",
  "patrons.preferredName": "Rufname",
  "patrons.preferredNameHint":
    "Der Name, mit dem die Person angesprochen werden möchte. Ausweis und Benachrichtigungen tragen den angemeldeten Namen.",
  "patrons.extraFields": "Weitere Angaben",
  "patrons.extraFieldValue": "{name}: {value}",
  "patrons.refused.fieldUnavailable":
    "Eine der weiteren Angaben gibt es nicht mehr. Bitte das Formular schließen und neu öffnen.",
  "patrons.refused.possibleDuplicate":
    "Diese Person ist vielleicht schon angemeldet. Bitte erst im Verzeichnis suchen, oder erneut anmelden, um trotzdem anzumelden.",
  "patrons.cardNumber": "Ausweisnummer",
  "patrons.cardNumberHint":
    "Buchstaben und Ziffern, verbunden höchstens durch Punkt, Schrägstrich oder Bindestrich. Buchstaben werden groß gespeichert.",
  "patrons.cardNumberIssuedHint":
    "Bleibt das Feld leer, wird eine Nummer vergeben. Ein Ausweis aus einem anderen System: Buchstaben und Ziffern, verbunden höchstens durch Punkt, Schrägstrich oder Bindestrich.",
  "patrons.refused.cardCopyShaped":
    "Diese Ausweisnummer sieht aus wie die Nummer eines Exemplars oder eine ISBN, ein Scanner hielte sie für ein Buch. Wähl eine andere.",
  "patrons.contact": "Kontakt",
  "patrons.email": "E-Mail",
  "patrons.phone": "Telefon",
  "patrons.address": "Adresse",
  "patrons.street": "Straße",
  "patrons.houseNumber": "Hausnummer",
  "patrons.postcode": "Postleitzahl",
  "patrons.city": "Ort",
  "patrons.forgetsReturnedLoans": "Zurückgegebene Ausleihen vergessen",
  "patrons.forgetsReturnedLoansHint":
    "Jede Ausleihe verliert bei der Rückgabe den Namen; bereits zurückgegebene beim Speichern. Auf der eigenen Karte lässt sich das ebenso einstellen.",
  "patrons.mails.heading": "Hinweismails",
  "patrons.mails.pickup":
    "Ein zurückgelegtes Exemplar liegt bereit und verfällt bald",
  "patrons.mails.dueSoon": "Eine Ausleihe ist bald fällig",
  "patrons.mails.expiry": "Die Anmeldung endet bald",
  "patrons.mails.autoRenewal":
    "Ausleihen automatisch verlängern, wo die Bedingungen der Kategorie es vorsehen",
  "patrons.expiresOn": "Anmeldung gültig bis",
  "patrons.fees": "Gebühren",
  "patrons.category": "Kategorie",
  "patrons.noCategory": "Keine Kategorie",
  "patrons.feeExempt": "Keine Gebühren",
  "patrons.feeExemptHint":
    "Für diese Person fallen keine Mahngebühren an, was auch immer die Regeln sagen.",
  "patrons.refused.categoryUnavailable":
    "Diese Kategorie ist stillgelegt oder existiert nicht mehr. Bitte eine andere wählen.",
  "patrons.card": "Ausweis {number}",
  "patrons.expiredOn": "Anmeldung abgelaufen am {date}",
  "patrons.validUntil": "Angemeldet bis {date}",
  "patrons.noExpiry": "Ohne Ablaufdatum",
  "patrons.batch.open": "Kategorie oder Ablaufdatum ändern",
  "patrons.batch.title": "Ausgewählte Benutzer:innen ändern ({count})",
  "patrons.batch.explain":
    "Jede Änderung gilt für alle ausgewählten Benutzer:innen. Ein unverändert gelassenes Feld ändert nichts.",
  "patrons.batch.keep": "Unverändert lassen",
  "patrons.batch.setExpiry": "Neues Datum setzen",
  "patrons.batch.newExpiry": "Neues Ablaufdatum",
  "patrons.batch.apply": "Anwenden",
  "patrons.batch.applying": "Wird angewendet...",
  "patrons.batch.couldNotApply":
    "Die Benutzer:innen konnten nicht geändert werden.",
  "patrons.batch.done":
    "Geändert: {updated}. Schon so: {unchanged}. Nicht mehr angemeldet: {skipped}.",
  "patrons.import.open": "Benutzer:innen importieren",
  "patrons.import.title": "Benutzer:innen aus einem anderen System importieren",
  "patrons.import.explain":
    "Eine CSV-Datei mit Kopfzeile und einer Spalte für den Nachnamen, etwa ein Benutzerexport aus Koha. Eine Zeile, deren Ausweisnummer schon vergeben ist oder die das Anmeldeformular ablehnen würde, steht hier; alle anderen werden importiert. Eine Zeile ohne Ausweisnummer bekommt eine, und dieselbe Datei importiert sie beim nächsten Mal noch einmal. Der Import verschickt keine Mail und legt kein Konto an.",
  "patrons.import.codes.title": "Kategoriecodes in dieser Datei",
  "patrons.import.codes.explain":
    "Für jeden Code die Kategorie wählen, die seine Zeilen bekommen. Ein Code, der hier der Name einer Kategorie ist, ist schon gewählt; die Codes aus Koha, etwa PT oder J, sind das meist nicht. Ein Code, der nicht importiert wird, lehnt seine Zeilen ab; sie stehen nach dem Import in der Liste. Eine Zeile ohne Code wird ohne Kategorie importiert.",
  "patrons.import.codes.code": "Code",
  "patrons.import.codes.rows": "Zeilen",
  "patrons.import.codes.categoryFor": "Kategorie für {code}",
  "patrons.import.codes.notImported": "Nicht importiert",
  "patrons.import.file": "CSV-Datei",
  "patrons.import.start": "Importieren",
  "patrons.import.importing": "Wird importiert...",
  "patrons.import.couldNot": "Die Datei konnte nicht importiert werden.",
  "patrons.import.done":
    "Importiert: {imported}. Neue Ausweisnummern: {issued}. Abgelehnt: {refused}.",
  "patrons.import.row": "Zeile",
  "patrons.import.reason": "Grund",
  "patrons.import.reason.invalid": "Das Formular würde sie ablehnen: {fields}",
  "patrons.import.reason.taken": "Eine andere Person trägt diese Ausweisnummer",
  "patrons.import.reason.withdrawn":
    "Diese Ausweisnummer gehörte zu einem ersetzten Ausweis",
  "patrons.import.reason.copyShaped":
    "Liest sich wie eine Exemplarnummer oder eine ISBN",
  "patrons.import.reason.repeated":
    "Eine frühere Zeile trägt diese Ausweisnummer",
  "patrons.import.reason.unmappedCategory":
    "Für den Code {code} wurde keine Kategorie gewählt: eine wählen und die Datei erneut senden",
  "patrons.import.duplicates":
    "Importiert, aber vielleicht schon angemeldet oder in einer früheren Zeile, mit gleichem Namen oder gleicher E-Mail-Adresse: Zeilen {rows}.",
  "patrons.import.ignored": "Nicht gelesene Spalten: {columns}.",
  "patrons.import.refused.empty": "Die Datei ist leer.",
  "patrons.import.refused.noTable":
    "Die Datei ließ sich nicht als Tabelle lesen.",
  "patrons.import.refused.noSurname":
    "Die Datei hat keine Spalte für den Nachnamen, daher kann niemand daraus angemeldet werden.",
  "patrons.import.refused.tooManyRows":
    "Ein Import nimmt höchstens {count} Benutzer:innen auf, und die Datei enthält mehr. Bitte teilen und jeden Teil einzeln importieren.",
  "patrons.import.refused.tooLarge":
    "Die Datei ist zu groß für einen Import. Bitte teilen und jeden Teil einzeln importieren.",
  "patrons.desk.explain":
    "Benutzer:innen am Schalter finden: über den Namen, die ganze Ausweisnummer oder deren letzte vier Zeichen.",
  "patrons.desk.searchPlaceholder": "Name oder Ausweisnummer",
  "patrons.desk.searchHint":
    "Benutzer:innen lassen sich über den Namen, die ganze Ausweisnummer oder deren letzte vier Zeichen finden.",
  "patrons.desk.more":
    "Es passen mehr Benutzer:innen, als angezeigt werden. Eine genauere Suche findet sie.",
  "patrons.desk.cardTail": "Ausweis endet auf {digits}",
  "patrons.cardFeeDue": "Jahresgebühr fällig",
  "patrons.deleteConfirm":
    "{name} löschen? Der Eintrag wird gelöscht, und das lässt sich nicht rückgängig machen. Die Ausleihen behalten, wann jedes Buch ausgeliehen und zurückgegeben wurde, nennen die Person aber nicht mehr. Ein Buch, das diese Person noch ausgeliehen hat, bleibt als ausgeliehen verzeichnet, dann ohne Entleiher:in.",

  // ── Bibliotheksausweise ─────────────────────────────────────────────────
  "cards.title": "Bibliotheksausweise drucken",
  "cards.print": "Ausweis drucken",
  "cards.select": "{name} auswählen",
  "cards.selected": "Ausgewählt: {count}",
  "cards.printSelected": "Die Ausweise drucken",
  "cards.clearSelection": "Auswahl aufheben",
  "cards.planning": "Ausweise werden angeordnet...",
  "cards.summary": "Zu druckende Ausweise: {count}. Bögen: {pages}.",
  "cards.skipped": "Nicht mehr angemeldet: {count}.",
  "cards.refusedTitle": "Kein Ausweis für diese ({count})",
  "cards.refusal.doesNotFit": "Passt nicht auf einen Ausweis dieses Bogens",
  "cards.refusal.cannotDraw":
    "Name enthält Zeichen, die die Schrift des Ausweises nicht drucken kann",
  "cards.planFailed": "Die Ausweise konnten nicht angeordnet werden.",
  "cards.stock": "Ausweisbogen",
  "cards.startAt": "Beginnen bei Ausweis",
  "cards.startAtOutOfRange": "Dieser Bogen hat die Ausweise 1 bis {count}.",
  "cards.sheetsFailed": "Die Ausweisbögen konnten nicht geladen werden.",
  "cards.noLibraryName":
    "Ein Ausweis trägt den Namen der Bibliothek, und es ist keiner eingetragen.",
  "cards.setLibraryName": "Namen der Bibliothek eintragen",
  "cards.validUntil": "Gültig bis",
  "cards.replace": "Verlorenen Ausweis ersetzen",
  "cards.replaceConfirm":
    "Den Ausweis von {name} ersetzen? Ausweis {number} leiht sofort und endgültig nichts mehr aus, und eine neue Nummer wird vergeben. Ausleihen und Anfragen bleiben.",
  "cards.couldNotReplace": "Der Ausweis konnte nicht ersetzt werden.",
  "cards.registered": "{name} ist angemeldet, mit Ausweis {number}.",
  "cards.replaced":
    "{name} hat einen neuen Ausweis, {number}. Der alte leiht nichts mehr aus: Wird er abgegeben, bleibt er hier.",
  "cards.printNow": "Ausweis drucken",
  "cards.notNow": "Nicht jetzt",

  // "Zugang" und nicht "Konto": "Benutzerkonto" heißt hier schon der Eintrag
  // im Register, und der Zugang ist das, womit sich die Person selbst anmeldet.
  "patronAccount.title": "Zugang",
  "patronAccount.none": "Kein Zugang",
  "patronAccount.invitedByMail": "Eingeladen bis {date}, per Mail",
  "patronAccount.invitedBySlip": "Eingeladen bis {date}, per Zettel",
  "patronAccount.holds": "Zugang {username}",
  "patronAccount.lastSignIn": "zuletzt angemeldet am {date}",
  "patronAccount.neverSignedIn": "noch nie angemeldet",
  "patronAccount.inviteByMail": "Per Mail einladen",
  "patronAccount.printSlip": "Einladungszettel drucken",
  "patronAccount.close": "Zugang schließen",
  "patronAccount.withdraw": "Einladung zurückziehen",
  "patronAccount.closeConfirm":
    "Den Zugang von {name} schließen? Die Person kann sich dann nicht mehr anmelden. Eintrag und Ausleihen bleiben, und eine neue Einladung ist jederzeit möglich.",
  "patronAccount.withdrawConfirm":
    "Die Einladung an {name} zurückziehen? Der Code, den die Person hat, gilt dann nicht mehr.",
  "patronAccount.mailed":
    "Die Einladung ist unterwegs. Den Code gibt es nur im Postfach der Person.",
  "patronAccount.couldNotInvite": "Die Einladung ist fehlgeschlagen.",
  "patronAccount.couldNotClose": "Der Zugang konnte nicht geschlossen werden.",
  "patronAccount.resetByMail": "Zurücksetzen per Mail",
  "patronAccount.printResetSlip": "Zettel zum Zurücksetzen drucken",
  "patronAccount.resetMailed":
    "Der Code zum Zurücksetzen ist unterwegs. Es gibt ihn nur im Postfach der Person.",
  "patronAccount.couldNotReset": "Das Zurücksetzen ist fehlgeschlagen.",
  "patronAccount.notOffered":
    "Zugänge für Benutzer:innen brauchen den Bibliotheksmodus, eine sichere (https) Adresse und die eigene Anmeldung dieser App.",
  "patronGuarantor.title": "Bürgschaft",
  "patronGuarantor.by": "Bürgschaft übernimmt {name}",
  "patronGuarantor.answersFor": "Bürgt für {names}",
  "patronGuarantor.none": "Keine Bürgschaft",
  "patronGuarantor.name": "Bürgschaft eintragen",
  "patronGuarantor.card": "Ausweisnummer der bürgenden Person",
  "patronGuarantor.clear": "Bürgschaft aufheben",
  "patronGuarantor.clearConfirm":
    "Die Bürgschaft von {name} für {patron} aufheben? Benachrichtigungen gehen dann wieder an {patron}.",
  "patronGuarantor.couldNotSet":
    "Die Bürgschaft konnte nicht eingetragen werden.",
  "patronGuarantor.couldNotClear":
    "Die Bürgschaft konnte nicht aufgehoben werden.",
  "patronGuarantor.refused.unknown": "Diese Ausweisnummer gehört niemandem.",
  "patronGuarantor.refused.own": "Niemand kann für sich selbst bürgen.",
  "patronGuarantor.refused.hasGuarantor":
    "Für die Person mit diesem Ausweis bürgt selbst jemand; sie kann darum nicht bürgen.",
  "patronGuarantor.refused.guaranteesOthers":
    "Diese Person bürgt für andere und kann darum keine Bürgschaft erhalten.",
  "patronGuarantor.refused.withdrawn":
    "Dieser Ausweis wurde ersetzt; es gilt nur der aktuelle.",
  "patronFees.title": "Gebühren",
  "patronFees.show": "Gebühren zeigen",
  "patronFees.hide": "Gebühren ausblenden",
  "patronFees.couldNotLoad": "Die Gebühren konnten nicht geladen werden.",
  "patronFees.notInUse": "Gebühren sind nicht in Gebrauch.",
  "patronFees.owed": "Offen: {amount}",
  "patronFees.nothingOwed": "Nichts offen",
  "patronGuaranteed.title": "Eigene Bürgschaften",
  "patronGuaranteed.nothing": "Nichts entliehen und nichts offen.",
  "patronGuaranteed.fee": "{what}: {amount} offen",
  "patronFees.overdue": "Verspätete Rückgabe von {title}",
  "patronFees.overdueUntitled": "Verspätete Rückgabe",
  "patronFees.withheldTitle": "einem nicht angezeigten Exemplar",
  "patronFees.days": "Tage zu spät: {late}, berechnet: {charged}",
  "patronFees.left": "{owed} von {amount} offen",
  "patronFees.takePayment": "Zahlung annehmen",
  "patronFees.waive": "Erlassen",
  "patronFees.addCharge": "Gebühr hinzufügen",
  "patronFees.receipts": "Quittungen",
  "patronFees.receiptLine": "Nr. {id}, {date}: {total}, {method}",
  "patronFees.receiptLineAtLectern": "Nr. {id}, {date}: {method}",
  "patronFees.voided": "storniert",
  "patronFees.print": "Drucken",
  "patronFees.void": "Stornieren",
  "patronFees.method.cash": "Bar",
  "patronFees.method.card": "Karte",
  "patronFees.method.transfer": "Überweisung",
  "patronFees.method.other": "Anders",
  "patronFees.payTitle": "Zahlung von {name} annehmen",
  "patronFees.amount": "Betrag ({currency})",
  "patronFees.paidBy": "Bezahlt mit",
  "patronFees.pay": "Bezahlen",
  "patronFees.paying": "Wird bezahlt…",
  "patronFees.badAmount":
    "Nötig ist ein Betrag über null, mit nicht mehr Nachkommastellen, als die Währung hat.",
  "patronFees.reason": "Grund",
  "patronFees.waiveTitle": "Gebühr erlassen",
  "patronFees.waiveAmount":
    "Zu erlassender Betrag ({currency}); leer erlässt den ganzen Rest",
  "patronFees.chargeTitle": "Gebühr für {name} hinzufügen",
  "patronFees.voidTitle": "Quittung Nr. {id} stornieren",
  "patronFees.voidExplain": "Was die Quittung bezahlt hat, ist wieder offen.",
  "patronFees.saving": "Wird gespeichert…",
  "patronFees.couldNotPay": "Die Zahlung konnte nicht angenommen werden.",
  "patronFees.couldNotSave": "Konnte nicht gespeichert werden.",
  "patronFees.dueBack": "{amount} zurückzuzahlen",
  "patronFees.refundDue":
    "Eine Erstattung steht aus. Bitte an der Theke fragen.",
  "patronFees.giveRefund": "Erstatten",
  "patronFees.refunds": "Erstattungen",
  "patronFees.refundLine": "{date}: {amount} erstattet, {method}",
  "patronFees.refundLineAtLectern": "{date}: erstattet, {method}",
  "patronFees.refundTitle": "Erstattung an {name}",
  "patronFees.refundedAs": "Erstattet als",
  "patronFees.refunding": "Wird erstattet…",
  "patronFees.couldNotRefund": "Die Erstattung ist nicht gelungen.",
  "patronFees.voidRefundTitle": "Erstattung stornieren",
  "patronFees.voidRefundExplain":
    "Was die Erstattung zurückgezahlt hat, ist wieder zurückzuzahlen.",
  "patronFees.refused.overpaid": "Das ist mehr, als offen ist.",
  "patronFees.refused.overwaived":
    "Das ist mehr, als von dieser Gebühr offen ist.",
  "patronFees.refused.feeSettled": "Von dieser Gebühr ist nichts mehr offen.",
  "patronFees.refused.feesNotInForce": "Gebühren sind nicht eingeschaltet.",
  "patronFees.refused.receiptVoided": "Diese Quittung ist schon storniert.",
  "patronFees.refused.anonymised": "Das nennt keine Person mehr.",
  "patronFees.refused.mixedCurrencies":
    "Diese Gebühren sind in mehr als einer Währung. Jede Währung einzeln annehmen.",
  "patronFees.refused.feeNotOwed":
    "Eine dieser Gebühren ist nicht mehr offen. Bitte schließen und die Rechnung erneut ansehen.",
  "patronFees.refused.requestKeyTaken":
    "Diese Zahlung ließ sich nicht zuordnen. Bitte schließen und die Zahlung erneut annehmen.",
  "patronFees.refused.overRefund": "Das ist mehr, als zurückzuzahlen ist.",
  "patronFees.refused.notRefundable":
    "Diese Gebühr gehört nicht zu dieser Person.",
  "patronFees.refused.refundVoided": "Diese Erstattung ist schon storniert.",
  "patronFees.refused.refunded":
    "Eine Erstattung hat zurückgezahlt, was diese Quittung bezahlt hat. Zuerst die Erstattung stornieren.",
  "patronReceipt.dialogTitle": "Quittung",
  "patronReceipt.number": "Quittung Nr. {id}",
  "patronReceipt.taken": "{date}, angenommen von {user}",
  "patronReceipt.patron": "{name}, Ausweis {card}",
  "patronReceipt.due": "Fällig {date}",
  "patronReceipt.returned": "zurück {date}",
  "patronReceipt.lost": "verloren {date}",
  "patronReceipt.withheldTitle": "einem hier nicht angezeigten Exemplar",
  "patronFees.handCharge": "Gebühr: {reason}",
  "patronFees.manual": "Gebühr von Hand",
  "patronFees.cardFee": "Jahresgebühr für den Ausweis",
  "patronFees.replacement": "Ersatz für ein verlorenes Exemplar",
  "patronFees.processing": "Bearbeitung eines verlorenen Exemplars",
  "patronFees.replacementOf": "Ersatz von {title}",
  "patronFees.processingOf": "Bearbeitung von {title}",
  "patronReceipt.total": "Summe",
  "patronReceipt.method": "Bezahlt mit: {method}",
  "patronReceipt.voided": "Storniert am {date}",
  "patronReceipt.print": "Drucken",
  "payForAnother.open": "Für diese Person bezahlen",
  "payForAnother.title": "Für diese Person bezahlen",
  "payForAnother.explain":
    "Für die zahlende Person sichtbar: nur die Summe, ohne Titel, Daten oder Ausweis.",
  "payForAnother.lateItems": "Verspätete Medien: {count}",
  "payForAnother.named": "Die zahlende Person möchte genannt werden",
  "payForAnother.payerName": "Name der zahlenden Person",
  "payForAnother.nameNeeded":
    "Ein Name fehlt. Bitte eintragen oder das Häkchen entfernen.",
  "payForAnother.back": "Zurück zur Akte",
  "payForAnother.paidFor": "Bezahlt für {payee}",
  "payForAnother.from": "Von {payer}",
  "paidByOthers.title": "Von anderen an der Theke bezahlt",
  "paidByOthers.line":
    "{date}: {amount} von einer anderen Person an der Theke bezahlt",
  "paidByOthers.lineNamed": "{date}: {amount} von {payer} an der Theke bezahlt",
  "patronSlip.dialogTitle": "Einladungszettel",
  "patronSlip.showsOnce":
    "Dieser Code wird nur einmal gezeigt. Den Zettel deshalb jetzt drucken: Wird dieses Fenster geschlossen, ist er weg, und ein neuer Zettel macht diesen Code ungültig.",
  "patronSlip.print": "Drucken",
  "patronSlip.heading": "Ein eigener Zugang zur Bibliothek",
  "patronSlip.explain":
    "Mit diesem Code lassen sich ein eigener Benutzername und ein eigenes Passwort wählen.",
  "patronSlip.code": "Persönlicher Code",
  "patronSlip.validUntil": "Gültig bis {date}, einmal.",
  "patronSlip.goTo": "Einzugeben unter dieser Adresse:",
  "patronSlip.askTheDesk": "Wo er einzugeben ist, verrät die Theke.",
  "patronSlip.resetDialogTitle": "Zettel zum Zurücksetzen",
  "patronSlip.resetHeading": "Ein neues Passwort für den Bibliothekszugang",
  "patronSlip.resetExplain":
    "Mit diesem Code lässt sich ein neues Passwort wählen.",

  "patronJoin.title": "Eigenen Zugang zur Bibliothek eröffnen",
  "patronJoin.explain":
    "Bitte den Code aus der Einladung eingeben und dann einen Benutzernamen und ein Passwort wählen.",
  "patronJoin.code": "Einladungscode",
  "patronJoin.username": "Benutzername",
  "patronJoin.usernameHint":
    "3 bis 32 Buchstaben oder Ziffern, dazwischen ein Punkt, ein Unterstrich oder ein Bindestrich. Er lässt sich später nicht ändern.",
  "patronJoin.password": "Passwort",
  "patronJoin.passwordHint":
    "Mindestens {count} Zeichen. Kein gängiges Passwort, nicht der eigene Benutzername und nicht die eigene Ausweisnummer.",
  "patronJoin.passwordAgain": "Passwort wiederholen",
  "patronJoin.mismatch": "Die beiden Passwörter sind verschieden.",
  "patronJoin.submit": "Zugang eröffnen",
  "patronJoin.submitting": "Wird eröffnet...",
  "patronJoin.done": "Der Zugang {username} ist eröffnet.",
  "patronJoin.badCode":
    "Dieser Code eröffnet keinen Zugang. Vielleicht ist er abgelaufen oder schon benutzt; an der Theke gibt es einen neuen.",
  "patronJoin.taken":
    "Dieser Benutzername ist vergeben. Bitte einen anderen wählen.",
  "patronJoin.tooCommon":
    "Dieses Passwort gehört zu den gängigsten. Bitte ein anderes wählen.",
  "patronJoin.isUsername":
    "Das Passwort darf nicht der eigene Benutzername sein.",
  "patronJoin.isCardNumber":
    "Das Passwort darf nicht die eigene Ausweisnummer sein.",
  "patronJoin.notOffered": "Diese Bibliothek bietet keine Zugänge an.",
  "patronJoin.couldNotJoin": "Der Zugang konnte nicht eröffnet werden.",

  "patron.title": "Bibliothekszugang",
  "patron.explain":
    "Anmeldung mit dem Benutzernamen und dem Passwort, die beim Eröffnen des Zugangs gewählt wurden.",
  "patron.username": "Benutzername",
  "patron.password": "Passwort",
  "patron.signIn": "Anmelden",
  "patron.signingIn": "Wird angemeldet...",
  "patron.forgot": "Passwort vergessen?",
  "patron.notRecognised": "Benutzername oder Passwort nicht erkannt.",
  "patron.tooMany":
    "Zu viele Versuche. Später erneut versuchen oder an der Theke fragen.",
  "patron.notOffered": "Diese Bibliothek bietet keine Zugänge an.",
  "patron.locked":
    "Dieser Zugang wurde nach langer Zeit ohne Nutzung gesperrt. Bitte an der Theke fragen.",
  "patron.couldNotSignIn": "Die Anmeldung ist fehlgeschlagen.",
  "patron.hello": "Hallo, {name}",
  "patron.helloNoName": "Hallo",
  "patron.passwordSetInvite":
    "Passwort beim Eröffnen des Zugangs gewählt, am {date}.",
  "patron.passwordSetMail": "Passwort per Mail zurückgesetzt am {date}.",
  "patron.passwordSetDesk": "Passwort an der Theke gesetzt am {date}.",
  "patron.passwordSetSelf": "Passwort geändert am {date}.",
  "patron.validUntil": "Ausweis gültig bis {date}.",
  "patron.couldNotLoad": "Der Zugang konnte nicht geladen werden.",
  "patron.recordName": "Name im Datensatz: {name}",
  "patron.cardEnding": "Ausweis endet auf {digits}",

  // ── Der Ausweis auf dem Telefon und die Rückgabetermine, nur zu Hause ───
  "patron.libraryCard.title": "Bibliotheksausweis",
  "patron.libraryCard.hint": "An der Theke anstelle des Ausweises vorzeigen.",
  "patron.libraryCard.bars": "Strichcode der Ausweisnummer {number}",
  "patron.libraryCard.couldNotLoad": "Der Ausweis konnte nicht geladen werden.",
  "patron.dueFeed.title": "Rückgabetermine im Kalender",
  "patron.dueFeed.explain":
    "Eine private Adresse zum Abonnieren in einer Kalender-App, mit dem Rückgabedatum jeder Ausleihe.",
  "patron.dueFeed.make": "Adresse erstellen",
  "patron.dueFeed.address": "Kalenderadresse",
  "patron.dueFeed.private":
    "Diese Adresse wird nur einmal angezeigt. Privat halten: Wer sie hat, sieht die ausgeliehenen Titel, ebenso der Kalenderdienst, der sie erhält.",
  "patron.dueFeed.paste":
    "Diese Adresse, beginnend mit https, dort einfügen, wo die Kalender-App einen Kalender per Adresse abonniert.",
  "patron.dueFeed.copy": "Adresse kopieren",
  "patron.dueFeed.copied": "Kopiert.",
  "patron.dueFeed.subscribe": "In einer Kalender-App öffnen",
  "patron.dueFeed.on": "Eine Kalenderadresse ist in Gebrauch.",
  "patron.dueFeed.renewHint":
    "Eine neue Adresse beendet die bisherige; Beenden stoppt sie ohne neue.",
  "patron.dueFeed.renew": "Neue Adresse erstellen",
  "patron.dueFeed.stop": "Beenden",
  "patron.dueFeed.couldNotLoad":
    "Die Kalenderadresse konnte nicht geladen werden.",
  "patron.dueFeed.couldNotChange":
    "Ändern fehlgeschlagen. Bitte erneut versuchen.",

  // ── Die eigenen Kontaktdaten, nur zu Hause ──────────────────────────────
  "patron.contact.title": "Kontaktdaten",
  "patron.contact.email": "E-Mail: {email}",
  "patron.contact.phone": "Telefon",
  "patron.contact.street": "Straße",
  "patron.contact.houseNumber": "Hausnummer",
  "patron.contact.postcode": "Postleitzahl",
  "patron.contact.city": "Ort",
  "patron.contact.none": "keine",
  "patron.contact.edit": "Telefon und Adresse ändern",
  "patron.contact.couldNotLoad":
    "Die Kontaktdaten konnten nicht geladen werden.",
  "patron.contact.couldNotSave":
    "Speichern fehlgeschlagen. Bitte erneut versuchen.",
  "patron.contact.emailAtDesk":
    "Die Bibliothek kann keine E-Mails senden, daher ändert die Theke die E-Mail-Adresse.",
  "patron.contact.newEmail": "Neue E-Mail-Adresse",
  "patron.contact.password": "Aktuelles Passwort",
  "patron.contact.sendCode": "Code senden",
  "patron.contact.waiting":
    "Ein Code ging an {email}. Die Adresse ändert sich, sobald der Code eingegeben ist.",
  "patron.contact.code": "Code",
  "patron.contact.confirm": "Bestätigen",
  "patron.contact.wrongPassword": "Das aktuelle Passwort stimmt nicht.",
  "patron.contact.addressRefused":
    "Der Mailserver der Bibliothek nimmt diese Adresse nicht an.",
  "patron.contact.wrongCode":
    "Dieser Code bestätigt keine Adresse. Bitte einen neuen anfordern.",
  "patron.contact.tooMany": "Zu viele Versuche. Bitte später erneut versuchen.",
  "patron.idle": "Diese Seite meldet nach {count} Minuten ohne Nutzung ab.",
  "patron.signOut": "Abmelden",
  "patron.signingOut": "Wird abgemeldet...",

  "patron.fees.couldNotLoad": "Die Gebühren konnten nicht geladen werden.",
  "patron.fees.blocked":
    "Auf dem Ausweis sind Gebühren offen. Bitte an der Theke fragen.",
  "patron.fees.manual": "Eine Gebühr von der Theke",
  "patron.fees.charged": "Berechnet am {date}: {amount}",
  "patron.fees.chargedOn": "Berechnet am {date}",
  "patron.fees.paid": "{amount} bezahlt",
  "patron.fees.waived": "{amount} erlassen",
  "patron.fees.left": "{amount} offen",
  "patron.fees.settled": "Beglichen",
  "patron.fees.late": "Überfällig, noch ausgeliehen",
  "patron.fees.soFar": "Bisher angefallen: {amount}",
  "patron.fees.soFarExplain":
    "Die Gebühr wird bei der Rückgabe oder Verlängerung berechnet und kann bis dahin wachsen.",

  "patron.loans.title": "Ausgeliehen",
  // Ticket 851: die geltende Sperre mit der Nachricht des Personals, nie dem Grund.
  "patron.blocked.until": "Ausleihen gesperrt bis einschließlich {date}.",
  "patron.blocked.untilLifted":
    "Ausleihen gesperrt, bis die Bibliothek die Sperre der Karte aufhebt.",
  "patron.blocked.overdue":
    "Ausleihen gesperrt, solange Medien überfällig sind. Die Rückgabe hebt die Sperre auf.",
  "patron.blocked.message": "Von der Bibliothek: {message}",
  "patron.limits.both":
    "Ausleihen: bis zu {loans}. Anfragen: bis zu {requests}.",
  "patron.limits.loans": "Ausleihen: bis zu {loans}.",
  "patron.limits.requests": "Anfragen: bis zu {requests}.",
  "patron.loans.none": "Nichts ausgeliehen.",
  "patron.loans.couldNotLoad": "Die Ausleihen konnten nicht geladen werden.",
  "patron.loans.removed": "Ein entferntes Medium",
  "patron.loans.due": "Fällig am {date}",
  "patron.loans.noDue": "Ohne Fälligkeitsdatum",
  "patron.loans.overdue": "Überfällig",
  "patron.loans.renewalsLeft": "Verbleibende Verlängerungen: {count}",
  "patron.loans.renewableFrom": "Verlängerbar ab {date}.",
  "patron.loans.atHardDueDate":
    "Fällig am letzten Tag, bis zu dem Ausleihen laufen dürfen, daher nicht verlängerbar.",
  "patron.loans.claimed": "Am {date} als zurückgegeben gemeldet.",
  "patron.loans.renew": "Verlängern",
  "patron.loans.renewing": "Wird verlängert...",
  "patron.loans.renewTitle": "{title} verlängern",
  "patron.loans.refused.renewalsExhausted":
    "Diese Ausleihe wurde so oft verlängert, wie die Bibliothek es erlaubt.",
  "patron.loans.refused.tooSoon":
    "Diese Ausleihe kann noch nicht verlängert werden. Bitte näher am Rückgabedatum noch einmal versuchen.",
  "patron.loans.refused.readingRoom":
    "Dies wurde für den Tag im Lesesaal ausgeliehen und wird nicht verlängert.",
  "patron.loans.refused.noLoanPeriod":
    "Ausleihen haben hier kein Fälligkeitsdatum, eine Verlängerung entfällt also.",
  "patron.loans.refused.renewedJustNow":
    "Diese Ausleihe wurde gerade erst verlängert.",
  "patron.loans.refused.claimedReturned":
    "Diese Ausleihe ist als zurückgegeben gemeldet und kann deshalb nicht verlängert werden. Bitte an der Theke fragen.",
  "patron.loans.refused.feeBlocked":
    "Auf dem Ausweis sind Gebühren offen. Bitte an der Theke fragen.",
  "patron.loans.refused.wanted":
    "Jemand wartet auf diesen Titel, deshalb kann diese Ausleihe nicht verlängert werden. Bitte bis zum Rückgabedatum zurückbringen.",
  "patron.loans.refused.gone":
    "Diese Ausleihe steht nicht mehr auf der Karte. Vielleicht wurde sie schon zurückgegeben.",
  "patron.loans.refused.other":
    "Die Verlängerung ist nicht gelungen. Bitte an der Theke fragen.",
  "patron.refused.title": "Nicht angenommen",
  "patron.refused.hint":
    "Bestellungen mit diesem Ausweis an einem Lesepult, die nicht angenommen werden konnten.",
  "patron.history.title": "Frühere Ausleihen",
  "patron.history.none": "Noch nichts zurückgegeben.",
  "patron.history.forgotten":
    "Zurückgegebene Ausleihen werden bei der Rückgabe vergessen.",
  "patron.history.dates":
    "Ausgeliehen am {loaned}, zurückgegeben am {returned}",
  "patron.history.lost": "Ausgeliehen am {loaned}, verloren am {lost}",
  "patron.history.kept":
    "Die Bibliothek bewahrt zurückgegebene Ausleihen {count} Tage auf.",
  "patron.history.more": "Die letzten {shown} von {total}.",
  "patron.forget.label": "Zurückgegebene Ausleihen vergessen",
  "patron.forget.explain":
    "Jede Ausleihe verschwindet bei der Rückgabe von dieser Karte, bereits zurückgegebene sofort. Die Bibliothek zählt sie weiter, ohne Namen.",
  "patron.forget.confirm":
    "{count} zurückgegebene Ausleihen jetzt vergessen? Die Namen verschwinden endgültig von dieser Karte.",
  "patron.forget.couldNotSave": "Die Einstellung konnte nicht geändert werden.",
  "patron.mails.heading": "Mails an mich",
  "patron.mails.pickup":
    "Wenn ein bestelltes Exemplar bereitliegt, und bevor es zurückgeht",
  "patron.mails.dueSoon": "Einige Tage bevor eine Ausleihe fällig ist",
  "patron.mails.expiry": "Bevor meine Anmeldung endet",
  "patron.mails.autoRenewal":
    "Meine Ausleihen am Tag vor der Rückgabe automatisch verlängern und mir sagen, was verlängert wurde",
  "patron.mails.explain":
    "Mahnungen und Mails zum Konto lassen sich hier nicht abschalten. Ob diese Mails überhaupt verschickt werden, entscheidet die Bibliothek.",
  "patron.mails.couldNotSave":
    "Die Auswahl der Mails konnte nicht geändert werden.",
  "patron.waiting.title": "Vorgemerkt",
  "patron.waiting.none": "Nichts vorgemerkt.",
  "patron.waiting.couldNotLoad":
    "Die Vormerkungen konnten nicht geladen werden.",
  "patron.waiting.position": "Platz {position} in der Warteschlange",
  "patron.waiting.since": "Vorgemerkt seit {date}",
  "patron.waiting.notWantedAfter": "Nicht mehr gewünscht nach {date}",
  "patron.waiting.suspendedUntil":
    "Pausiert bis {date}. Der Platz bleibt erhalten.",
  "patron.waiting.changeDates": "Pausieren oder Enddatum setzen",
  "patron.waiting.changeDatesFor":
    "Vormerkung für {title} pausieren oder Enddatum setzen",
  "patron.waiting.datesFor": "Daten für {title}",
  "patron.waiting.pauseUntil": "Pausiert bis",
  "patron.waiting.wantedUntil": "Nicht mehr gewünscht nach",
  "patron.waiting.datesHint":
    "Ein leeres Datum gilt als keines. Während der Pause bleibt der Platz in der Warteschlange erhalten, und das Exemplar geht an die nächste Person.",
  "patron.waiting.datePast":
    "Das Datum darf nicht in der Vergangenheit liegen.",
  "patron.waiting.pauseAfterEnd":
    "Die Pause darf nicht über das Datum für nicht mehr gewünscht hinausgehen.",
  "patron.waiting.pauseTooLong":
    "Die Pause ist länger, als die Bibliothek erlaubt. Bitte einen früheren Tag wählen.",
  "patron.waiting.couldNotSave":
    "Die Daten konnten nicht gespeichert werden. Bitte erneut versuchen.",
  "patron.waiting.leave": "Warteschlange verlassen",
  "patron.waiting.leaveTitle": "Warteschlange für {title} verlassen",
  "patron.waiting.leaveAgain": "Zum Verlassen erneut tippen",
  "patron.waiting.leaveSure":
    "Zum Verlassen der Warteschlange für {title} erneut tippen",
  "patron.waiting.leaving": "Wird verlassen...",
  "patron.waiting.couldNotLeave":
    "Die Warteschlange konnte nicht verlassen werden. Bitte erneut versuchen.",
  "patron.list.title": "Eigene Liste",
  "patron.list.none":
    "Noch keine Titel auf der Liste. Ein Titel kommt über seinen Eintrag im Katalog dazu.",
  "patron.list.couldNotLoad": "Die Liste konnte nicht geladen werden.",
  "patron.list.kept": "Auf der Liste seit {date}",
  "patron.list.remove": "Entfernen",
  "patron.list.removeTitle": "{title} von der Liste entfernen",
  "patron.list.removing": "Wird entfernt...",
  "patron.list.couldNotRemove":
    "Der Titel konnte nicht entfernt werden. Bitte erneut versuchen.",
  "patron.suggestions.title": "Einen Titel vorschlagen",
  "patron.suggestions.titleField": "Titel",
  "patron.suggestions.authorField": "Autor",
  "patron.suggestions.noteField": "Hinweis für die Bibliothek",
  "patron.suggestions.send": "Vorschlagen",
  "patron.suggestions.sent":
    "Vielen Dank. Die Bibliothek sieht sich den Vorschlag an.",
  "patron.suggestions.tooMany":
    "In dieser Stunde wurden schon mehrere Vorschläge geschickt. Bitte später erneut versuchen.",
  "patron.suggestions.couldNotSend":
    "Der Vorschlag konnte nicht gesendet werden. Bitte erneut versuchen.",
  "patron.suggestions.couldNotLoad":
    "Die eigenen Vorschläge konnten nicht geladen werden.",
  "patron.suggestions.sentOn": "Vorgeschlagen am {date}.",
  "patron.suggestions.decidedOn": "Entschieden am {date}.",
  "patron.suggestions.stateSuggested":
    "Die Bibliothek hat noch nicht entschieden.",
  "patron.suggestions.stateAccepted":
    "Angenommen; die Bibliothek bestellt ihn.",
  "patron.suggestions.stateOrdered": "Bestellt.",
  "patron.suggestions.stateDeclined": "Abgelehnt.",

  "patronReset.title": "Neues Passwort setzen",
  "patronReset.requestExplain":
    "Benutzername oder die im Register hinterlegte Mailadresse eingeben; ein Code für ein neues Passwort geht dann an diese Adresse.",
  "patronReset.name": "Benutzername oder Mailadresse",
  "patronReset.ask": "Code anfordern",
  "patronReset.asking": "Wird gesendet...",
  "patronReset.answer":
    "Falls ein Zugang passt, ist ein Code an seine Mailadresse unterwegs. Keine Mailadresse hinterlegt? Die Theke hilft weiter.",
  "patronReset.haveCode": "Ein Code ist schon da",
  "patronReset.resetExplain":
    "Bitte den Code aus der Mail oder vom Zettel der Theke eingeben und dann ein neues Passwort wählen.",
  "patronReset.code": "Code zum Zurücksetzen",
  "patronReset.password": "Neues Passwort",
  "patronReset.set": "Passwort setzen",
  "patronReset.setting": "Wird gesetzt...",
  "patronReset.done":
    "Das neue Passwort gilt. Jedes Gerät, das mit diesem Zugang angemeldet war, ist abgemeldet.",
  "patronReset.toSignIn": "Anmelden",
  "patronReset.askForCode": "Einen Code anfordern",
  "patronReset.backToSignIn": "Zurück zur Anmeldung",
  "patronReset.badCode":
    "Dieser Code setzt kein Passwort. Vielleicht ist er abgelaufen oder schon benutzt; ein neuer lässt sich anfordern.",
  "patronReset.tooMany":
    "Zu viele Versuche. Später erneut versuchen oder an der Theke fragen.",
  "patronReset.notOffered": "Diese Bibliothek bietet keine Zugänge an.",
  "patronReset.couldNotAsk": "Die Anfrage ist fehlgeschlagen.",
  "patronReset.couldNotSet": "Das Passwort konnte nicht gesetzt werden.",

  // ── Ausleihe an angemeldete Personen ────────────────────────────────────
  "loans.borrowerPatron": "Eine angemeldete Person",
  "loans.patronExisting": "Bereits angemeldet",
  "loans.patronNew": "Neuanmeldung",
  "loans.patronFindTitle": "Angemeldete Person suchen",
  "loans.patronChange": "Andere Person wählen",
  "loans.badgePatron": "Verliehen an eine angemeldete Person",
  "loans.loanedToPatronBy": "Verliehen an eine angemeldete Person von {by}",
  "loans.badgeNamedPatron": "Verliehen an {name}, Ausweis {card}",
  "loans.loanedToNamedPatronBy":
    "Verliehen an {name}, Ausweis {card}, von {by}",
  "patrons.openLoans": "Ausgeliehene Bücher",
  "patrons.outSince": "Ausgeliehen seit {date}",

  "patronRecord.open": "Mitarbeiterakte",
  "patronRecord.openFor": "Mitarbeiterakte von {name} öffnen",
  "patronRecord.title": "Mitarbeiterakte: {name}",
  "patronRecord.couldNotLoad": "Die Akte konnte nicht geladen werden.",
  "patronRecord.category": "Kategorie: {name}",
  "patronRecord.feeExempt": "Von Gebühren befreit",
  "patronRecord.hasAccount": "Hat ein eigenes Konto",
  "patronRecord.noAccount": "Kein eigenes Konto",
  "patronRecord.nothingOut": "Keine Bücher ausgeliehen",
  "patronRecord.unseenCopy": "Ein nicht sichtbares Exemplar",
  "patronRecord.due": "Fällig am {date}",
  "patronRecord.changeDue": "Rückgabedatum ändern",
  "patronRecord.newDue": "Neues Rückgabedatum",
  "patronRecord.dueRefused":
    "Dieses Datum liegt vor heute oder nach dem festen Rückgabedatum der Kategorie.",
  "patronRecord.couldNotChangeDue":
    "Das Rückgabedatum konnte nicht geändert werden.",
  "patronRecord.overdue": "Überfällig",
  "patronRecord.refusedRequests": "Am Lesepult bestellt, nicht angenommen",
  "patronRecord.messages": "An die Person versandte E-Mails",
  "patronRecord.messageLine": "{date} {time}: {what}",
  "patronRecord.messageKind.contactChanged": "Kontaktdaten geändert",
  "patronRecord.messageKind.emailChanged": "E-Mail-Adresse geändert",
  "patronRecord.messageKind.emailCode": "Code für eine neue E-Mail-Adresse",
  "patronRecord.messageKind.typedRequest": "Am Lesepult eingegebene Bestellung",
  "patronRecord.messageKind.overdueLetter": "Mahnschreiben per Post",
  "patronRecord.messagesMore":
    "Nur die letzten {count} E-Mails sind aufgeführt. Weitere sind gespeichert.",
  "patronRecord.history": "Beendete Ausleihen",
  "patronRecord.noHistory": "Es sind keine beendeten Ausleihen gespeichert.",
  "patronRecord.returned": "Ausgeliehen {out}, zurück {back}",
  "patronRecord.lost": "Ausgeliehen {out}, verloren {lost}",
  "patronRecord.historyMore":
    "Nur die letzten {count} beendeten Ausleihen sind aufgeführt. Weitere sind gespeichert.",
  "patronRecord.blocksLending":
    "Der offene Betrag ist so hoch, dass bis zu einer Zahlung keine weitere Ausleihe möglich ist.",
  "patronRecord.feeLine": "{what}: {owed}",
  "patronRecord.export": "Für eine Auskunftsanfrage exportieren",
  "patronRecord.exporting": "Wird exportiert...",
  "patronRecord.exportExplain":
    "Kontakt, Konto, Anmeldungen, Ausleihen, Gebühren, Zahlungen, Anfragen, versandte E-Mails und Mitarbeiternotizen als eine JSON-Datei, die auch nennt, was sie auslässt und warum.",
  "patronRecord.couldNotExport": "Die Akte konnte nicht exportiert werden.",
  "patronRecord.renew": "Um ein Jahr verlängern",
  "patronRecord.renewing": "Wird verlängert...",
  "patronRecord.couldNotRenew": "Die Anmeldung konnte nicht verlängert werden.",
  "patronRecord.renewRefused.noExpiry":
    "Diese Anmeldung hat kein Ende, das sich verlängern ließe.",
  "patronRecord.renewRefused.cardFeeCharges":
    "Diese Person verlängert durch die Jahresgebühr für den Ausweis.",
  "patronRecord.renewRefused.cardFeeOpen":
    "Die Ausweisgebühr dieser Person ist berechnet und noch offen. Wird sie bezahlt, verlängert sich die Anmeldung.",
  "patronRecord.renewRefused.notDue":
    "Eine Anmeldung wird ab 30 Tagen vor dem Ende verlängert.",
  "patronRecord.renewRefused.moved":
    "Das Ende der Anmeldung hat sich inzwischen geändert. Die Akte zeigt jetzt das neue.",
  "recordDesk.title": "Ausleihtheke",
  "recordDesk.scan": "Exemplar oder Ausweis scannen",
  "recordDesk.returned": "Zurückgegeben.",
  "recordDesk.lent": "Ausgeliehen.",
  "recordDesk.pickupCancelled":
    "Die Zurücklegung für die andere Person ist storniert. Eine Vormerkung, die sie erfüllt hat, behält ihren Platz in der Warteschlange für diesen Titel.",
  "recordDesk.lendAndCancel":
    "Trotzdem ausleihen und die Zurücklegung stornieren",
  "recordDesk.askAnAdminHeld":
    "Nur ein Admin kann ein für eine andere Person zurückgelegtes Exemplar ausleihen.",
  "recordDesk.refused.lentToAnother":
    "Dieses Exemplar ist an eine andere Person ausgeliehen. Zuerst an der Ausleihtheke zurückgeben.",
  "recordDesk.refused.lost":
    "Dieses Exemplar ist als verloren erfasst. Bitte an der Ausleihtheke zurückscannen, dort wird es als gefunden erfasst.",
  "recordDesk.fee.title": "Gebühr berechnet",
  "recordDesk.fee.charged":
    "Für diese Rückgabe wurden {amount} berechnet. Insgesamt offen: {owed}.",
  "recordDesk.fee.collected": "Jetzt kassiert",
  "recordDesk.fee.leaveOpen": "Offen lassen",
  "recordDesk.phone.open": "Mit dem Handy scannen",
  "recordDesk.phone.title": "Mit dem Handy scannen",
  "recordDesk.phone.qr": "Haltecode für diese Person",
  "recordDesk.phone.worksOnce":
    "Diesen Code an der Ausleihtheke mit einem Handy oder einer Station scannen. Er gilt einmal, bis {time}.",
  "recordDesk.phone.failed":
    "Der Code konnte nicht erstellt werden. Bitte erneut versuchen.",
  "patronNotes.title": "Mitarbeiternotizen",
  "patronNotes.mayAsk": "Die Person kann verlangen, dies zu lesen.",
  "patronNotes.add": "Notiz hinzufügen",
  "patronNotes.edit": "Notiz bearbeiten",
  "patronNotes.none": "Keine Notizen.",
  "patronNotes.byline": "{writer}, {date}",
  "patronNotes.edited": "Bearbeitet am {date}",
  "patronNotes.deleteConfirm":
    "Diese Notiz löschen? Das lässt sich nicht rückgängig machen.",
  "patronNotes.couldNotSave": "Die Notiz konnte nicht gespeichert werden.",
  // Ticket 851 (Q390): der Grund ist für das Personal, die Nachricht liest die Person bei der Anmeldung.
  "patronBlocks.title": "Sperren",
  "patronBlocks.none": "Keine Sperren.",
  "patronBlocks.inForce.until":
    "Für Ausleihen gesperrt bis einschließlich {date}.",
  "patronBlocks.inForce.untilLifted":
    "Für Ausleihen gesperrt, bis die Sperre aufgehoben wird.",
  "patronBlocks.inForce.overdue":
    "Für Ausleihen gesperrt, solange Ausleihen überfällig sind.",
  "patronBlocks.kind.manual": "Sperre",
  "patronBlocks.kind.suspension": "Ausleihsperre wegen Verspätung",
  "patronBlocks.lateBy": "Tage verspätet: {days}, fällig am {date}",
  "patronBlocks.declaredLost": "Als verloren gemeldet",
  "patronBlocks.through": "bis einschließlich {date}",
  "patronBlocks.untilLifted": "bis zur Aufhebung",
  "patronBlocks.ended": "Abgelaufen",
  "patronBlocks.patronReads": "Die Person liest: {message}",
  "patronBlocks.byline": "{placer}, {date}",
  "patronBlocks.lift": "Aufheben",
  "patronBlocks.remove": "Entfernen",
  "patronBlocks.liftConfirm":
    "Diese Sperre aufheben? Die Sperre endet sofort und bleibt im Datensatz.",
  "patronBlocks.lifted": "Aufgehoben von {lifter}, {date}",
  "patronBlocks.liftedOn": "Aufgehoben am {date}",
  "patronBlocks.removeConfirm": "Diese Sperre aus dem Datensatz löschen?",
  "patronBlocks.add": "Ausleihen sperren",
  "patronBlocks.reason": "Grund, für das Personal",
  "patronBlocks.message":
    "Nachricht, die die Person bei der Anmeldung liest (optional)",
  "patronBlocks.endsOn": "Letzter Tag (leer für eine Sperre bis zur Aufhebung)",
  "patronBlocks.place": "Sperre setzen",
  "patronBlocks.couldNotSave": "Die Sperre konnte nicht gespeichert werden.",

  // ── Autorinnen und Autoren ──────────────────────────────────────────────
  "authors.title": "Autorinnen und Autoren",
  "authors.label": "Autor",
  "authors.explain":
    "Alle, die auf dem Regal genannt sind. Die Namen stammen aus den Büchern selbst, deshalb kann eine Person doppelt auftauchen: die Schreibweisen lassen sich zusammenführen, die Bücher bleiben unverändert.",
  "authors.search": "Namen durchsuchen",
  "authors.searchPlaceholder": "Name",
  "authors.bookCount": "{count} Bücher",
  "authors.none": "Noch niemand erfasst",
  "authors.noneHint": "Ein Buch mit Autorenangabe anlegen, dann steht es hier",
  "authors.noMatches": "Kein Name passt dazu",
  "authors.couldNotLoad": "Die Namen konnten nicht geladen werden.",
  "authors.alsoSpelled": "Auch geschrieben: {spellings}",
  "authors.mergedFrom": "Zusammengeführt aus: {spelling}",
  "authors.undo": "Zusammenführung rückgängig machen",
  "authors.browse": "Diese Bücher anzeigen",
  "authors.wikipediaOn": "Über {name} auf Wikipedia lesen",
  "authors.wikipediaInOther": "Über {name} auf Wikipedia lesen, auf {language}",
  "authors.wikidataItem": "{name} auf Wikidata nachschlagen",
  "authors.select": "{name} auswählen",
  "authors.selectedCount": "{count} ausgewählt",
  "authors.keepNamed": "{name} behalten",
  "authors.suggestionsTitle": "Vermutlich dieselbe Person",
  "authors.suggestionsExplain":
    "Alle herausnehmen, die nicht dazugehören, und dann den Namen wählen, der bleiben soll. An den Büchern ändert sich nichts, und über die Karte lässt es sich wieder rückgängig machen.",
  "authors.keepThis": "Diesen Namen behalten",
  "authors.merging": "Wird zusammengeführt...",
  "authors.otherName": "Oder ein Name, den keiner von ihnen trägt",
  "authors.renameName": "Stattdessen dieser Name",
  "authors.rename": "Umbenennen",
  "authors.renameConfirm": '"{from}" in "{name}" umbenennen?',
  "authors.otherNamePlaceholder": "Ursula K. Le Guin",
  "authors.mergeIntoOther": "Unter diesem Namen zusammenführen",
  "authors.confirm": '{count} Schreibweisen zu "{name}" zusammenführen?',
  "authors.foldedInto": 'Dieser Name heißt bereits "{name}", dorthin ging es.',
  "authors.reasonIdentity": "derselbe Normdatensatz",
  "authors.reasonSpelling": "derselbe Name, anders getrennt",
  "authors.reasonInitials": "eine Abkürzung gegen einen ausgeschriebenen Namen",
  "authors.reasonFragment": "Teil eines längeren Namens",
  "authors.wouldKeep": "Unter {name} zusammenführen",
  "authors.heldBack":
    "Beim Zusammenführen aller bleibt diese Gruppe unberührt: eine bereits getroffene Zusammenführung betrifft sie. Über die Schaltflächen darunter lässt sie sich einzeln zusammenführen.",
  "authors.foldAll": "Ausgewählte Gruppen zusammenführen",
  "authors.batchExplain":
    "{count} Gruppen ausgewählt, insgesamt {spellings} Schreibweisen. Kein Buch wird geändert, und jede Zusammenführung lässt sich über die Person rückgängig machen.",
  "authors.batchHeldBackCount":
    "{count} weitere bleiben außen vor: eine bereits getroffene Zusammenführung betrifft sie.",
  "authors.batchWithdrawnCount":
    "{count} weitere bleiben draußen, bis der Name, unter dem sie zusammengeführt würden, wieder ausgewählt ist.",
  "authors.batchConfirm":
    "{count} Gruppen mit insgesamt {spellings} Schreibweisen zusammenführen?",
  "authors.include": "{name} einbeziehen",

  // ── Doppelte Einträge ───────────────────────────────────────────────────
  "duplicates.title": "Mögliche Doppelte",
  "duplicates.none": "Keine Doppelten gefunden",
  "duplicates.noneHint":
    "Nichts in der Bibliothek sieht nach demselben Buch aus",
  "duplicates.explain":
    "Diese Einträge sehen nach demselben Buch aus. Den auswählen, der bleiben soll, die anderen gehen darin auf.",
  "duplicates.keepThis": "Diesen behalten",
  "duplicates.merging": "Wird zusammengeführt...",
  "duplicates.merged": "Zu einem Eintrag zusammengeführt.",
  "duplicates.confirm":
    '{count} Einträge in "{title}" zusammenführen? Das lässt sich nicht rückgängig machen.',
  "duplicates.capped":
    "{shown} von {total} Gruppen werden angezeigt. Nach dem Zusammenführen erscheinen die nächsten.",
  // Klammern wie bei `fallback.keepAllForNow`: "1 weitere Einträge" wäre
  // falsch, und der kleinste Wert hier ist eins.
  "duplicates.moreInGroup":
    "Weitere Einträge in dieser Gruppe, für einen zweiten Durchgang ({count})",
  "duplicates.notYours":
    "Nicht selbst hinzugefügt. Dieser Eintrag kann behalten werden, aber mit einem anderen zusammenführen kann ihn nur das Mitglied, das ihn hinzugefügt hat, oder ein Admin.",
  "duplicates.couldNotLoad": "Die Prüfung auf Doppelte ist fehlgeschlagen.",
  "duplicates.onLoan":
    "Verliehen. Dieser Eintrag kann behalten werden, mit einem anderen zusammengeführt aber erst nach der Rückgabe.",
  "duplicates.refused.onLoan":
    "Ein Exemplar wurde verliehen, während diese Seite offen war, daher wurde nichts zusammengeführt. Es ist unten markiert: dieses behalten oder erst zurückbuchen.",
  "duplicates.moveTo": "Dieses Exemplar verschieben zu",
  "duplicates.move": "Verschieben",
  // Das Gegenstück zu `duplicates.moveConfirm` in en.ts (Q235).
  "duplicates.moveConfirm":
    'Dieses Exemplar zu "{title}" verschieben? Nur dieses Exemplar wird verschoben. Ist es das letzte Exemplar seines Titels, wird dieser Titel entfernt, und wer darauf wartet oder ihn auf einer Liste hat, wird zu "{title}" verschoben.',
  "duplicates.moved": "Exemplar verschoben.",
  "duplicates.refused.privateTitle":
    "Dieser Titel ist privat, und dieses Exemplar würde ihn jemandem zeigen, der ihn jetzt nicht sieht. Es wurde nichts verschoben.",
  "duplicates.refused.setBook":
    "Ein lizenziertes E-Book eines Anbieters teilt nie einen Titel mit einem anderen Exemplar. Es wurde nichts verschoben.",

  // ── Sammelaktionen ──────────────────────────────────────────────────────
  "bulk.more": "Weitere Aktionen",
  "bulk.addTag": "Schlagwort hinzufügen",
  "bulk.removeTag": "Schlagwort entfernen",
  "bulk.setStatus": "Lesestatus setzen",
  "bulk.setLocation": "Standort setzen",
  "bulk.setCollection": "In eine Sammlung legen",
  "bulk.clearCollection": "Aus jeder Sammlung nehmen",
  "bulk.delete": "Löschen",
  "bulk.deleteConfirm":
    "{count} Bücher in den Papierkorb verschieben? Ein verliehenes Exemplar bleibt, wo es ist.",
  "bulk.deleteResult":
    "{updated} in den Papierkorb verschoben, {unchanged} wegen Ausleihe geblieben, {skipped} übersprungen.",
  "bulk.chooseTag": "Schlagwort auswählen",
  "bulk.locationPrompt": "Wo stehen diese Bücher?",
  "bulk.apply": "Anwenden",
  "bulk.setCondition": "Zustand setzen",
  "bulk.setLending": "Verleih setzen",
  "bulk.setFormat": "Format setzen",
  "bulk.setPurchaseSource": "Bezugsquelle setzen",
  "bulk.purchaseSourcePrompt": "Wo wurden diese Bücher gekauft?",
  "bulk.setPurchasedAt": "Kaufdatum setzen",
  "bulk.fromList": "Aus einer Liste auswählen",
  "bulk.listLabel": "Gescannte oder eingefügte Codes",
  "bulk.listHint":
    "Etiketten, bisherige Nummern oder ISBNs, eine pro Zeile. Jede fügt die Exemplare, die sie bezeichnet, der Auswahl hinzu.",
  "bulk.listTooLong": "Höchstens {max} Codes auf einmal.",
  "bulk.listSelect": "Zur Auswahl hinzufügen",
  "bulk.listResult": "Von der Liste bezeichnete Exemplare: {count}.",
  "bulk.listUnknown": "Nicht gefunden: {codes}",

  // ── Schnellerfassung ────────────────────────────────────────────────────
  "rapid.title": "Schnellmodus",
  "rapid.start": "Mehrere scannen",
  "rapid.stop": "Scannen beenden",
  "rapid.explain":
    "Einfach weiterscannen. Jedes Buch wird nachgeschlagen und gesammelt, bestätigt wird am Ende alles zusammen.",
  "rapid.queued": "{count} in der Liste",
  "rapid.listed": "Wartet auf das Nachschlagen: {isbn}",
  "rapid.lookingUp": "Wird nachgeschlagen...",
  "rapid.reading": "{name} wird gelesen...",
  "rapid.notFound": "Nicht gefunden: {isbn}",
  "rapid.notReached": "Kataloge nicht erreicht: {isbn}",
  "rapid.duplicate": "Schon gescannt",
  "rapid.alreadyInLibrary": "Schon in der Bibliothek",
  "rapid.reviewTitle": "{count} Bücher prüfen",
  "rapid.addAll": "Alle hinzufügen",
  "rapid.adding": "Wird hinzugefügt...",
  "rapid.progress": "{done} von {total}",
  "rapid.stopAdding": "Anhalten",
  "rapid.discard": "Verwerfen",
  "rapid.added": "{count} hinzugefügt. {failed} stehen unten, mit dem Grund.",
  "rapid.addedStopped":
    "Angehalten. {count} hinzugefügt, {failed} nicht. Alles Übrige steht weiterhin in der Liste.",
  "rapid.unreferenced":
    "Bei {count} davon wurde nicht gespeichert, wo die Datei liegt. Den Ordner noch einmal auswählen speichert es.",
  "rapid.alreadyHeld":
    "{count} waren schon in der Bibliothek und wurden nicht noch einmal hinzugefügt. Wo die Dateien liegen, wurde gespeichert, außer wo der Ort schon bei einem anderen Buch gespeichert war.",
  "rapid.atCeiling":
    "{count} waren schon in der Bibliothek und haben bereits so viele Dateiorte, wie ein Buch haben kann. Wo einige der Dateien liegen, wurde deshalb nicht gespeichert.",
  "rapid.filesLeft":
    "Dateien, deren Ort schon bei einem anderen Buch der Bibliothek gespeichert ist und die deshalb dort blieben: {count}.",
  "rapid.inYourLibrary":
    "Schon in der Bibliothek. Hinzufügen speichert nur, wo die Datei liegt, und legt kein Buch an.",
  "rapid.removeFromQueue": "{label} aus der Liste entfernen",
  "rapid.subjects": "Schlagwörter aus der Datei: {count}. Anzeigen.",
  "rapid.removeSubject": "Das Schlagwort {subject} von {label} entfernen",
  "rapid.nothingScanned": "Noch nichts gescannt",

  // ── Bücher aus ihren Dateien hinzufügen ─────────────────────────────────
  "isbnList.title": "Aus einer ISBN-Liste hinzufügen",
  "isbnList.explain":
    "ISBNs einfügen oder eine Textdatei mit ISBNs wählen, getrennt durch Zeilen, Leerzeichen oder Kommas; eine ISBN-Liste darf die Einträge, die in der Liste auf das Nachschlagen warten, auf bis zu {limit} bringen, gewählte und noch nicht nachgeschlagene Dateien eingeschlossen. Jede wird im selben Tempo wie gewählte Dateien in den Katalogen nachgeschlagen, und die Bücher warten in der Liste auf eine Prüfung, bevor etwas hinzugefügt wird.",
  "isbnList.pasteLabel": "ISBNs",
  "isbnList.submit": "Nachschlagen",
  "isbnList.fileLabel": "Oder eine Text- oder CSV-Datei wählen",
  "isbnList.queued": "Zum Nachschlagen eingereihte ISBNs: {count}",
  "isbnList.invalid":
    "Keine ISBNs, weil die Prüfziffer nicht stimmt, daher nicht nachgeschlagen: {count}",
  "isbnList.repeated": "Mehrfach geschrieben, einmal eingereiht: {count}",
  "isbnList.ignored":
    "Wörter und Zahlen, die nicht wie eine ISBN aussehen, übergangen: {count}",
  "isbnList.tooMany":
    "Diese Liste enthält {count} ISBNs, eine Liste darf {limit} enthalten. Teile sie und gib sie in Teilen ein.",
  "isbnList.invalidMore": "Und {count} weitere, nicht angezeigt.",
  "isbnList.noRoom":
    "Diese Liste enthält {count} ISBNs, und jetzt können noch {room} hinzukommen: was in der Liste auf das Nachschlagen wartet, gewählte Dateien eingeschlossen, darf bis zu {limit} erreichen. Gib weniger ein, oder den Rest, sobald die Liste nachgeschlagen ist.",
  "isbnList.fileTooLarge": "Diese Datei ist zu groß für eine ISBN-Liste.",
  "isbnList.fileUnreadable": "Diese Datei konnte nicht gelesen werden.",

  "file.title": "Aus einer Datei hinzufügen",
  "file.explain":
    "Buchdateien oder einen ganzen Ordner auswählen, dann liest Endpaper heraus, was in den Dateien steht. Was eine Datei nicht sagt, wird über den Dateinamen gesucht, und eine Datei, die eine ISBN nennt, lässt sich darüber nachschlagen wie ein gescannter Barcode. Die Dateien werden hier im Browser gelesen und niemals hochgeladen. Bei einem Ordner wird für ein Buch aus einer einzigen Datei auch deren Name samt der Ordner darüber und ein Fingerabdruck der Datei beim Buch gespeichert, damit die Datei wiederzufinden ist, und alle, die das Buch sehen, sehen auch das. Der Fingerabdruck wird hier aus bis zu 12 KiB der Datei berechnet. Auch die Schlagwörter aus der Datei werden beim Buch gespeichert: bei einem einzelnen Buch lassen sie sich vorher entfernen, bei einem ganzen Ordner geht das hinterher nur noch, indem das Buch entfernt wird. Ein Ordner, in dem oben die metadata.db einer Calibre-Bibliothek liegt, wird stattdessen über diesen Index gelesen: ein Buch für jedes Buch der Bibliothek, mit jeder seiner Dateien. Lässt sich der Index nicht lesen, wird der Ordner Datei für Datei gelesen, und diese Seite sagt das. Wird ein Ordner erneut gewählt, werden die aus jedem Ordner dieses Namens gespeicherten Dateien geprüft, gleich wer sie gespeichert hat: eine noch vorhandene gilt als gefunden, die nicht gefundenen werden aufgeführt, jeweils mit dem Buch verknüpft, und erst auf Knopfdruck als fehlend markiert. Ein Ordner, der keine davon enthält, gilt als anderer Ordner mit demselben Namen.",
  "file.indexUnread":
    "Dieser Ordner enthält eine metadata.db, die sich nicht als Index einer Calibre-Bibliothek lesen ließ. Deshalb wurden die Dateien einzeln gelesen, und ein Buch in mehreren Formaten kann für jede Datei einmal erscheinen. So liest sich eine Bibliothek, in die gerade geschrieben wurde: eine Kopie des Bibliotheksordners wählen, die angelegt wurde, während Calibre und alles andere, was hineinschreibt, geschlossen war.",
  "file.unindexed":
    "Buchdateien in diesem Ordner, die der Index der Bibliothek nicht nennt, wurden ausgelassen ({count}). Einzeln wählen, um sie hinzuzufügen.",
  "file.pickLabel": "Buchdateien",
  "file.readingFiles": "Die ausgewählten Dateien werden gelesen...",
  "file.notAnEpub": "Keine EPUB-Datei.",
  "file.notAMobi": "Keine Kindle- oder Mobipocket-Datei.",
  "file.notAnFb2": "Keine FictionBook-Datei.",
  "file.notAComic": "Kein Comic-Archiv.",
  "file.notAPdf": "Keine PDF-Datei.",
  "file.damaged": "Diese Datei ist beschädigt und ließ sich nicht öffnen.",
  "file.protected":
    "Diese Datei ist geschützt, die Metadaten lassen sich nicht lesen.",
  "file.tooLarge": "Diese Datei ist zu groß, um sie hier zu lesen.",
  "file.unsupported":
    "Diese Datei liegt in einem Format vor, das Endpaper nicht öffnen kann.",
  "file.noInflate":
    "Dieser Browser ist zu alt, um komprimierte Buchdateien zu lesen.",
  "file.noTitle": "Diese Datei enthält keinen Titel.",
  "file.unreadable": "Diese Datei ließ sich nicht lesen.",

  // ── Rückfall auf Dateiname und Ordner ───────────────────────────────────
  "fallback.skipped":
    "{count} übersprungen, weil Endpaper kein Format davon liest.",
  "fallback.lookUp": "{count} in den Katalogen nachschlagen",
  "fallback.pace":
    "Die Dateinamen, jede ISBN, die eine Datei nennt, Titel und Autor aus den Tags eines Hörbuchs (ohne Tags der Name seines Ordners), die ISBN jedes gescannten Barcodes, der keinen Katalog erreicht hat, und jede ISBN aus einer Liste gehen an die Kataloge, in denen Endpaper sucht, die Dateien selbst nicht. Zeitlich gestreckt, damit ein einzelner Ordner nicht das ganze Budget einer Bibliothek auf einmal verbraucht. Ungefähr {minutes} min.",
  "fallback.paceAgain":
    "Dieselben Dateinamen, Hörbuchtags und Hörbuchordnernamen gehen ein zweites Mal an dieselben Kataloge, die Dateien selbst weiterhin nicht. Genauso zeitlich gestreckt. Ungefähr {minutes} min.",
  "fallback.stop": "Suche beenden",
  "fallback.progress": "{done} von {total} gefragt",
  "fallback.searching": "Die Kataloge werden gefragt...",
  "fallback.fromTheName": "Aus dem Dateinamen",
  "fallback.notInCatalogues":
    "In keinem Katalog gefunden, bleibt unter dem Dateinamen.",
  "fallback.lookupFailed":
    "Die Kataloge waren nicht erreichbar, bleibt unter dem Dateinamen.",
  "fallback.notInCataloguesAsStated":
    "In keinem Katalog gefunden, bleibt so, wie die Datei es beschreibt.",
  "fallback.lookupFailedAsStated":
    "Die Kataloge waren nicht erreichbar, bleibt so, wie die Datei es beschreibt.",
  "fallback.keptTheName": "Bleibt unter dem Dateinamen.",
  "fallback.keptForNow":
    "Bleibt vorerst unter dem Dateinamen und lässt sich erneut suchen.",
  "fallback.aboutEbooks":
    "Die meisten Kataloge führen gedruckte Bücher. Ein Buch, das nur als Datei existiert, steht deshalb oft in keinem davon. Nichts ist fehlgeschlagen: solche Bücher werden mit dem Namen übernommen, den die Datei hatte, oder so, wie die Datei sie beschreibt, und lassen sich danach bearbeiten.",
  "fallback.matches": "Mögliche Treffer: {count}",
  "fallback.stillToDecide":
    "{count} noch zu entscheiden. Alle hinzufügen lässt diese in der Liste.",
  "fallback.keepAllForNow": "Diese Dateinamen vorerst behalten ({count})",
  "fallback.keepAllNote":
    "Nichts wird verworfen: diese Zeilen behalten ihre Dateinamen und werden von Alle hinzufügen übernommen. Die Kataloge lassen sich danach erneut fragen, ein zweiter Durchlauf verbraucht dieses Budget unter Umständen noch einmal.",
  "fallback.keptForNowCount":
    "Bleiben vorerst unter ihren Dateinamen ({count}). Alle hinzufügen übernimmt sie.",
  "fallback.lookUpAgain":
    "Die Kataloge erneut zu diesen Dateinamen fragen ({count})",
  "fallback.use": "Übernehmen",
  "fallback.useFor": "Den Eintrag {record} für {label} übernehmen",
  "fallback.keep": "Diesen Dateinamen behalten, nicht mehr fragen",
  "fallback.keepFor": "Den Dateinamen {label} behalten, nicht mehr fragen",
  "fallback.pickFolderLabel": "Ein ganzer Ordner mit Büchern",

  // ── Hörbücher, bei denen ein Buch aus vielen Dateien besteht ────────────
  "audio.grouped": "{count} Dateien, als ein Hörbuch. Anzeigen.",
  "audio.split": "Stattdessen als einzelne Bücher übernehmen",
  "audio.splitFor":
    "Die Dateien von {label} stattdessen als einzelne Bücher übernehmen",
  "audio.noTags": "Diese Audiodatei enthält keine Tags.",
  "audio.unreadable":
    "Die Tags dieser Audiodatei konnten nicht gelesen werden.",

  // ── Rückgabefristen ─────────────────────────────────────────────────────
  "loans.dueDate": "Zurück bis",
  "loans.dueOn": "Fällig am {date}",
  "loans.readingRoom": "Lesesaal",
  "loans.readingRoomBackBy": "Lesesaal, zurück bis {time}",
  "loans.backBy": "Zurück bis {time}",
  "loans.readingRoomDue":
    "Ausleihe für den Tag im Lesesaal: fällig zur Schließzeit.",
  "loans.noDueDate": "Kein Datum",
  "loans.overdue": "Überfällig",
  "loans.overdueSince": "Überfällig seit {date}",
  "loans.overdueByDaysSince": "{days} Tage überfällig, seit {date}",
  "loans.overdueByOneDaySince": "1 Tag überfällig, seit {date}",
  // "Seit ... ausgeliehen" rather than a word-for-word "Out for": German puts
  // the participle last, so the English order does not survive translation.
  "loans.outFor": "Seit {days} Tagen ausgeliehen",
  "loans.outForOne": "Seit 1 Tag ausgeliehen",
  "loans.overdueOnly": "Nur überfällige",
  "loans.overdueBanner": "{count} Ausleihen sollten angemahnt werden.",
  "loans.chaseThem": "Anzeigen",

  // ── Die Seite mit den überfälligen Ausleihen ────────────────────────────
  "overdue.title": "Überfällig",
  "overdue.couldNotLoad":
    "Die überfälligen Ausleihen konnten nicht geladen werden.",
  "overdue.none": "Nichts ist überfällig",
  "overdue.noneHint":
    "Jedes ausgeliehene Buch ist noch innerhalb seiner Frist.",
  "overdue.switchedOff": "Die Erinnerung in der App ist ausgeschaltet",
  "overdue.switchedOffHint":
    "Ein Administrator kann sie unter Ausleihe wieder einschalten. Betroffen ist nur diese Seite: Kanäle, die nach außen verschicken, laufen weiter, und die Ausleihen selbst stehen weiterhin auf der Ausleihseite.",
  "overdue.capped":
    "Es werden die {shown} am längsten überfälligen von {total} angezeigt.",
  "overdue.deliveryTitle": "Erinnerungskanäle",
  "overdue.deliveryNote":
    "Endpaper hält fest, was jeder Kanal bei seinem letzten Lauf getan hat. Es hält nicht fest, welche Erinnerung wen erreicht hat: diese Zeilen beschreiben also den Kanal und keine einzelne Ausleihe darunter.",
  "overdue.deliveryNone":
    "Kein Kanal verschickt diese Erinnerungen irgendwohin.",
  "overdue.deliveryUnreadable":
    "Der Kanalbericht konnte nicht gelesen werden. Diese Seite sagt daher nichts darüber aus, ob Erinnerungen verschickt werden.",

  // ── Das Exemplar ────────────────────────────────────────────────────────
  "copy.title": "Dieses Exemplar",
  "copy.hint": "Was an diesem Exemplar hängt, nicht was das Buch ist.",
  "copy.format": "Ausgabe",
  "copy.format.unset": "Nicht erfasst",
  "copy.format.hardcover": "Gebunden",
  "copy.format.paperback": "Taschenbuch",
  "copy.format.ebook": "E-Book",
  "copy.format.audiobook": "Hörbuch",
  "copy.format.comic": "Comic",
  "copy.format.other": "Sonstiges",
  "copy.condition": "Zustand",
  "copy.condition.unset": "Nicht erfasst",
  "copy.condition.new": "Wie neu",
  "copy.condition.good": "Gut",
  "copy.condition.fair": "Gebraucht",
  "copy.condition.poor": "Stark gebraucht",
  "copy.condition.ex_library": "Aus einer Bibliothek",
  "copy.condition.damaged": "Beschädigt",
  "copy.price": "Bezahlter Preis",
  "copy.priceInvalid":
    "Einen Preis wie 12,99 eintragen, oder das Feld leer lassen.",
  "copy.currency": "Währung",
  "copy.purchasedAt": "Gekauft am",
  "copy.purchaseSource": "Gekauft bei",
  "copy.acquisition": "Erworben durch",
  "copy.acquisition.unset": "Nicht erfasst",
  "copy.acquisition.bought": "Kauf",
  "copy.acquisition.donated": "Schenkung",
  "copy.acquisition.exchanged": "Tausch",
  "copy.acquisition.deposit": "Depositum",
  "copy.acquisition.other": "Sonstiges",
  "copy.save": "Angaben zum Exemplar speichern",
  "copy.purchaseSourcePlaceholder": "Der Buchladen um die Ecke",
  "copy.callNumber": "Eigene Signatur dieses Exemplars",
  "copy.callNumberPlaceholder": "Leer lassen für die Signatur des Titels",
  "copy.volume": "Band oder Teil",
  "copy.volumePlaceholder": "Bd. 3, CD 2",
  "copy.alert": "Hinweis beim Scannen",
  "copy.alertPlaceholder": "Prüfen, ob die Karte in der Tasche ist",
  "copy.alertHint":
    "Wird allen gezeigt, die das Exemplar scannen, an einer Station auch Ausleihenden. Nichts über eine Person schreiben.",
  "copy.materials": "Beilagen",
  "copy.materialsPlaceholder": "1 CD, 1 Karte",
  "copy.existingNumber": "Bisherige Nummer",
  "copy.existingNumberHint":
    "Die Nummer, die schon in diesem Exemplar steht oder gestempelt ist. Ein Scan findet das Exemplar auch darüber.",
  "copy.existingNumberShape":
    "Nur Buchstaben und Ziffern, dazwischen ein Punkt, ein Schrägstrich oder ein Bindestrich.",
  "copy.existingNumberMisread":
    "Diese Nummer liest sich wie eine Zugangsnummer, eine Ausweisnummer oder eine ISBN, ein Scan würde sie falsch lesen.",
  "copy.existingNumberTaken": "Ein anderes Exemplar trägt diese Nummer schon.",

  // ── Zugangsnummern ──────────────────────────────────────────────────────
  "accession.label": "Zugangsnummer",
  "accession.pencil":
    "Bis ein Etikett gedruckt ist, die Nummer mit Bleistift in den Einband schreiben.",
  "accession.lastSeen": "Zuletzt bei einer Inventur gesehen am {date}",
  "accession.assign": "Zugangsnummern vergeben",

  // ── Etiketten drucken ───────────────────────────────────────────────────
  "labels.print": "Etiketten drucken",
  "labels.printOne": "Etikett drucken",
  "labels.title": "Etiketten drucken",
  "labels.kind": "Etikett",
  "labels.kind.spine": "Rückenschild",
  "labels.kind.item": "Exemplaretikett mit Strichcode",
  "labels.scheme": "Klassifikation",
  "labels.stock": "Etikettenbogen",
  "labels.stockOption": "{name}: {count} pro Bogen, {width} mal {height} mm",
  "labels.startAt": "Beginnen bei Etikett",
  "labels.startAtHint":
    "Gezählt von links oben quer über den Bogen, so kann ein angebrochener Bogen noch einmal durchlaufen.",
  "labels.startAtOutOfRange": "Dieser Bogen hat die Etiketten 1 bis {count}.",
  "labels.authorMark": "Autorenkürzel unter der Signatur",
  "labels.callNumber": "Signatur über dem Strichcode",
  "labels.location": "Standort",
  "labels.planning": "Der Bogen wird angeordnet...",
  "labels.summary": "Zu druckende Etiketten: {count}. Bögen: {pages}.",
  "labels.skipped": "Nicht gefunden: {count}.",
  "labels.refusedTitle": "Kein Etikett für diese ({count})",
  "labels.refusal.notOwned": "Nicht im Besitz",
  "labels.refusal.withdrawn": "Ausgesondert",
  "labels.refusal.lost": "Verloren",
  "labels.refusal.noCallNumber": "Keine Nummer in dieser Klassifikation",
  "labels.refusal.noAccession": "Noch keine Zugangsnummer",
  "labels.refusal.doesNotFit": "Zu lang für dieses Etikett",
  "labels.refusal.cannotDraw":
    "Enthält Zeichen, die die Etikettenschrift nicht drucken kann",
  "labels.assignFailed": "Die Zugangsnummern konnten nicht vergeben werden.",
  "labels.download": "PDF herunterladen",
  "labels.printFailed": "Das PDF konnte nicht erstellt werden.",
  "labels.sendToPrinter": "An den Etikettendrucker senden",
  "labels.sentToPrinter": "Für den Drucker eingereiht: {count}.",
  "labels.sendFailed": "Der Auftrag konnte nicht eingereiht werden.",
  "labels.planFailed": "Der Bogen konnte nicht angeordnet werden.",
  "labels.sheetsFailed": "Die Etikettenbögen konnten nicht geladen werden.",
  "labels.tooMany":
    "Zu viele Anfragen. Bitte in {seconds} Sekunden erneut versuchen.",
  "labels.profile": "Drucker",
  "labels.noProfile": "Kein Druckerprofil",
  "labels.filterLabel": "Etiketten",
  "labels.filterAll": "Etiketten: alle",
  "labels.filterNoSpine": "Noch kein Rückenschild",
  "labels.filterNoItem": "Noch kein Exemplaretikett",
  "labels.confirmTitle": "Welche Etiketten sind aus dem Drucker gekommen?",
  "labels.confirmHint":
    "Nimm den Haken bei allen weg, die sich verklemmt haben oder nicht gedruckt wurden. Nur die angehakten Exemplare werden markiert.",
  "labels.printedOne": "{title}, Bogen {page}, Etikett {slot}",
  "labels.markPrinted": "{count} als gedruckt markieren",
  "labels.markedPrinted": "Als gedruckt markiert: {count}.",
  "labels.notMarked": "Nicht markiert: {count}.",
  "labels.confirmFailed":
    "Die Etiketten konnten nicht als gedruckt markiert werden.",
  "labelSetup.title": "Etikettenbögen und Drucker",
  "labelSetup.explain":
    "Eigene Bögen neben den eingebauten, und wie weit jeder Drucker einen Bogen verfehlt. Beides wird jedem Mitglied angeboten, das Etiketten druckt.",
  "labelSetup.stocksTitle": "Etikettenbögen",
  "labelSetup.stockSummary":
    "{count} pro Bogen, {width} mal {height} mm, {symbology}",
  "labelSetup.builtIn": "Eingebaut",
  "labelSetup.name": "Name",
  "labelSetup.symbology": "Strichcode",
  "labelSetup.pageWidth": "Seitenbreite (mm)",
  "labelSetup.pageHeight": "Seitenhöhe (mm)",
  "labelSetup.columns": "Etiketten nebeneinander",
  "labelSetup.rows": "Etiketten untereinander",
  "labelSetup.labelWidth": "Etikettenbreite (mm)",
  "labelSetup.labelHeight": "Etikettenhöhe (mm)",
  "labelSetup.left": "Linker Rand (mm)",
  "labelSetup.top": "Oberer Rand (mm)",
  "labelSetup.pitchAcross": "Abstand waagerecht (mm)",
  "labelSetup.pitchDown": "Abstand senkrecht (mm)",
  "labelSetup.cornerRadius": "Eckenradius (mm)",
  "labelSetup.addStock": "Bogen hinzufügen",
  "labelSetup.profilesTitle": "Druckerprofile",
  "labelSetup.profilesExplain":
    "Druck eine Kalibrierseite, miss, wie weit die Umrisse von den gestanzten Etiketten abweichen, und trag das hier ein. Bis zu 5 mm in jede Richtung.",
  "labelSetup.noProfiles": "Noch kein Druckerprofil.",
  "labelSetup.profileSummary": "{right} mm nach rechts, {down} mm nach unten",
  "labelSetup.right": "Rechts (mm)",
  "labelSetup.down": "Unten (mm)",
  "labelSetup.addProfile": "Drucker hinzufügen",
  "labelSetup.calibrationTitle": "Kalibrierseite",
  "labelSetup.calibrationExplain":
    "Ein Bogen mit dem Umriss jedes Etiketts und einem Kreuz an jeder Ecke. Druck ihn auf den Bogen selbst.",
  "labelSetup.calibrate": "Kalibrierseite herunterladen",
  "libraryProfile.title": "Name und Öffnungszeiten",
  "libraryProfile.explain":
    "Wer diese Adresse erreicht, kann Name und Öffnungszeiten lesen, solange der Bibliotheksmodus an ist: Das Lesepult zeigt sie, bevor sich jemand anmeldet.",
  "libraryProfile.name": "Name der Bibliothek",
  "libraryProfile.nameHint": "Steht oben auf jedem Bibliotheksausweis.",
  "libraryProfile.timeZone": "Zeitzone der Bibliothek",
  "libraryProfile.timeZoneHint":
    "Öffnungszeiten, Fälligkeiten und Verzugstage gelten in dieser Zone. Vom Server übernommen; zu korrigieren, wenn die Bibliothek anderswo liegt.",
  "libraryProfile.showHours": "Öffnungszeiten veröffentlichen",
  "libraryProfile.showHoursHint":
    "Ist das aus, werden nirgends Öffnungszeiten gezeigt und Speichern entfernt die Tabelle. Ist es an, nimmt jeder Tag bis zu zwei Zeiträume; ein Tag ohne ist geschlossen.",
  "libraryProfile.addSpan": "Zeitraum hinzufügen",
  "libraryProfile.removeSpan": "Diesen Zeitraum entfernen",
  "libraryProfile.opens": "Öffnet",
  "libraryProfile.closes": "Schließt",
  "libraryProfile.closed": "Geschlossen",
  "libraryProfile.exceptionsTitle": "Feiertage und Schließtage",
  "libraryProfile.exceptionsExplain":
    "Ein hier eingetragenes Datum ersetzt seinen Wochentag. Daten, die mehr als 400 Tage zurückliegen, werden beim Speichern entfernt.",
  "libraryProfile.exceptionDate": "Datum",
  "libraryProfile.addException": "Datum hinzufügen",
  "libraryProfile.removeException": "Dieses Datum entfernen",
  "libraryProfile.closuresTitle": "Schließzeiten und jährliche Schließtage",
  "libraryProfile.closuresExplain":
    "Die Bibliothek ist vom ersten bis zum letzten Tag geschlossen; für einen einzelnen Tag bleibt der letzte leer. Eine jährliche Schließzeit gilt vom ersten Jahr an jedes Jahr an denselben Daten. Ein oben eingetragenes Datum öffnet oder verkürzt einen Tag darin.",
  "libraryProfile.closureFirst": "Von",
  "libraryProfile.closureLast": "Bis",
  "libraryProfile.closureYearly": "Jedes Jahr",
  "libraryProfile.addClosure": "Schließzeit hinzufügen",
  "libraryProfile.removeClosure": "Diese Schließzeit entfernen",
  "libraryProfile.faultClosureEndsFirst":
    "Diese Schließzeit endet, bevor sie beginnt.",
  "libraryProfile.faultClosureTooLong":
    "Eine Schließzeit umfasst höchstens 366 Tage.",
  "libraryProfile.preview": "So zeigt es ein Lesepult: {line}",
  "libraryProfile.faultClosesFirst":
    "Ein Zeitraum hier schließt, bevor er öffnet.",
  "libraryProfile.faultOverlap": "Zwei Zeiträume hier überschneiden sich.",
  "libraryProfile.faultRepeatedDay": "Dieses Datum steht zweimal da.",
  "libraryProfile.fixMarked":
    "Korrigiere die markierten Tage, um zu speichern.",
  "libraryProfile.refused":
    "Der Server hat diese Öffnungszeiten oder diese Zeitzone abgelehnt. Bitte die Seite neu laden und beides prüfen.",
  "libraryProfile.save": "Name und Öffnungszeiten speichern",
  "libraryProfile.moveOffer":
    "Die Bibliothek ist an {count} kommenden Tagen geschlossen. Ausleihen, die an diesen Tagen fällig sind, lassen sich auf den nächsten Öffnungstag verschieben.",
  "libraryProfile.moveOfferOne":
    "Die Bibliothek ist an einem kommenden Tag geschlossen. Ausleihen, die an diesem Tag fällig sind, lassen sich auf den nächsten Öffnungstag verschieben.",
  "libraryProfile.move": "Diese Ausleihen verschieben",
  "libraryProfile.moved":
    "{count} Ausleihen auf den nächsten Öffnungstag verschoben.",
  "libraryProfile.movedOne":
    "Eine Ausleihe auf den nächsten Öffnungstag verschoben.",
  "libraryProfile.movedNone": "An diesen Tagen war keine Ausleihe fällig.",
  "legal.imprint": "Impressum",
  "legal.privacy": "Datenschutzerklärung",
  "legal.accessibility": "Erklärung zur Barrierefreiheit",
  "legal.links": "Über diese Bibliothek",
  "legal.address": "Anschrift",
  "legal.unwritten": "Diese Seite ist noch nicht verfasst.",
  "legal.elsewhere": "Diese Seite steht unter {link}.",
  "legal.conformanceFull":
    "Diese Website ist mit den Anforderungen an die Barrierefreiheit vollständig vereinbar.",
  "legal.conformancePartial":
    "Diese Website ist mit den Anforderungen an die Barrierefreiheit teilweise vereinbar.",
  "legal.conformanceNone":
    "Diese Website ist mit den Anforderungen an die Barrierefreiheit nicht vereinbar.",
  "legalPages.title": "Rechtliche Seiten und Anschrift",
  "legalPages.explain":
    "Alle können sie lesen, solange der Bibliotheksmodus an ist: Der öffentliche Katalog, die Seiten zum Anmelden, Beitreten und Zurücksetzen des Passworts und das Lesepult verlinken sie. Eine Seite wird hier verfasst oder mit der Adresse angegeben, unter der die Bibliothek sie schon veröffentlicht. Eine Seite ohne beides wird nicht verlinkt.",
  "legalPages.address": "Postanschrift",
  "legalPages.addressHint": "Eine Zeile der Anschrift je Zeile.",
  "legalPages.text": "Text",
  "legalPages.textHint":
    "Klartext oder Markdown: Eine Überschrift beginnt mit #, ein Listenpunkt mit einem Bindestrich; **fett** und [Worte](https://...) gehen auch.",
  "legalPages.link": "Oder die Adresse, unter der sie veröffentlicht ist",
  "legalPages.linkHint":
    "Beginnt mit http:// oder https://. Ist sie angegeben, führt der Link dorthin statt zum Text.",
  "legalPages.conformance": "Stand der Vereinbarkeit",
  "legalPages.conformanceUnset": "Nicht angegeben",
  "legalPages.conformanceFull": "Vollständig vereinbar",
  "legalPages.conformancePartial": "Teilweise vereinbar",
  "legalPages.conformanceNone": "Nicht vereinbar",
  "legalPages.conformanceMissing":
    "Eine veröffentlichte Erklärung zur Barrierefreiheit muss den Stand der Vereinbarkeit nennen. Er wird gewählt, sobald eine Prüfung oder eine Selbstbewertung ihn ergibt.",
  "legalPages.refused":
    "Der Server hat diese Seiten abgelehnt. Ein Link beginnt mit http:// oder https://.",
  "legalPages.save": "Rechtliche Seiten speichern",
  "openingHours.openToday": "Heute geöffnet {spans}",
  "openingHours.closedToday": "Heute geschlossen",
  "openingHours.span": "{opens} bis {closes}",

  // ── Der Begrüßungsbildschirm des Lesepults ──────────────────────────────
  "settings.welcome.title": "Begrüßungsbildschirm",
  "settings.welcome.summary":
    "Was ein Lesepult zeigt, solange niemand es benutzt: bis zu fünf Bilder oder ein Muster mit der Uhrzeit.",
  "welcome.prompt": "Katalog durchsuchen",
  "welcomeSettings.public":
    "Wer diese Adresse erreicht, kann diese Bilder, den Namen der Bibliothek und die heutigen Öffnungszeiten sehen.",
  "welcomeSettings.imagesTitle": "Bilder",
  "welcomeSettings.imagesExplain":
    "Bis zu fünf, in dieser Reihenfolge. Ein Bild lässt sich durch Ziehen verschieben.",
  "welcomeSettings.add": "Bild hinzufügen",
  "welcomeSettings.full":
    "Mehr als fünf Bilder zeigt der Bildschirm nicht. Für ein weiteres muss eines gelöscht werden.",
  "welcomeSettings.reading": "Das Bild wird vorbereitet...",
  "welcomeSettings.unreadable":
    "Dieser Browser kann das Bild nicht lesen. Als JPEG oder PNG gespeichert lässt es sich erneut auswählen.",
  "welcomeSettings.tooLarge":
    "Das Bild ist selbst verkleinert zu groß zum Senden. Bitte in kleinerer Größe speichern und erneut auswählen, oder ein anderes wählen.",
  "welcomeSettings.picture": "Bild {number}",
  "welcomeSettings.editFraming": "Ausschnitt von Bild {number}",
  "welcomeSettings.moveUp": "Bild {number} nach oben",
  "welcomeSettings.moveDown": "Bild {number} nach unten",
  "welcomeSettings.delete": "Bild {number} löschen",
  "welcomeSettings.deleteConfirm":
    "Bild {number} löschen? Es verschwindet sofort vom Begrüßungsbildschirm und lässt sich nicht wiederherstellen.",
  "welcomeSettings.fit.fill": "Füllen",
  "welcomeSettings.fit.fit": "Einpassen",
  "welcomeSettings.fit.stretch": "Strecken",
  "welcomeSettings.fitLabel": "Wie das Bild den Bildschirm ausfüllt",
  "welcomeSettings.fitHint.fill":
    "Bedeckt den ganzen Bildschirm. Ein Tippen oder Ziehen auf einem der Rahmen wählt den Punkt, der sichtbar bleibt; die Pfeiltasten verschieben ihn ebenfalls.",
  "welcomeSettings.fitHint.fit":
    "Zeigt das ganze Bild, mit dem Muster daneben, wo die Formen abweichen.",
  "welcomeSettings.fitHint.stretch":
    "Zeigt das ganze Bild über den ganzen Bildschirm, verzerrt, wo die Formen abweichen.",
  "welcomeSettings.zoom": "Vergrößerung",
  "welcomeSettings.editorTitle": "Ausschnitt",
  "welcomeSettings.wide": "Auf einem Breitbildschirm",
  "welcomeSettings.tall": "Auf einem Hochformatbildschirm",
  "welcomeSettings.screenTitle": "Auf dem Bildschirm",
  "welcomeSettings.showName": "Der Name der Bibliothek",
  "welcomeSettings.showHours": "Die heutigen Öffnungszeiten",
  "welcomeSettings.showPrompt": "Die Einladung, den Katalog zu durchsuchen",
  "welcomeSettings.profileHint":
    "Name und Öffnungszeiten stehen unter Eigene Bibliothek.",
  "welcomeSettings.interval": "Sekunden pro Bild",
  "welcomeSettings.intervalHint":
    "Zwischen 15 und 600. Ein einzelnes Bild bleibt stehen, bis jemand den Bildschirm berührt.",
  "welcomeSettings.pattern": "Muster ohne Bild",
  "welcomeSettings.preview": "Vorschau",

  // ── Mehrere Exemplare desselben Buchs ───────────────────────────────────
  "copies.title": "Exemplare",
  "copies.count": "{count} Exemplare dieses Buchs",
  "copies.hint":
    "Ein zweites Exemplar ist ein zweiter Gegenstand: eigenes Regal, eigener Zustand, eigene Ausleihe.",
  "copies.thisOne": "Dieses hier",
  "copies.open": "Öffnen",
  "copies.noShelf": "Kein Regal erfasst",
  "copies.onLoan": "Verliehen",
  "copies.add": "Weiteres Exemplar hinzufügen",
  "copies.adding": "Wird hinzugefügt...",
  "copies.fromScanHint":
    "Ein Exemplar übernimmt Schlagwörter, Titelbild und die Sichtbarkeit von dem Buch, das schon da ist.",
  "copies.addFailed": "Dieses Exemplar konnte nicht hinzugefügt werden.",
  "copies.loadFailed":
    "Die anderen Exemplare dieses Buchs konnten nicht geladen werden.",
  "copies.badge": "{count} Exemplare",
  "copies.howMany": "Wie viele Exemplare hinzufügen",
  "copies.addSeveral": "{count} Exemplare hinzufügen",
  "copies.preset.heading": "Angaben für jedes neue Exemplar",
  "copies.preset.none":
    "Eine Lieferung erfassen? Sammlung, Lieferant, Preis und Datum einmal festlegen, und jedes hier hinzugefügte Exemplar erhält sie.",
  "copies.preset.applies": "Jedes hier hinzugefügte Exemplar erhält: {details}",
  "copies.preset.set": "Lieferangaben festlegen",
  "copies.preset.edit": "Ändern",
  "copies.preset.clear": "Leeren",

  // ── Weitere Bilder dieses Exemplars ─────────────────────────────────────
  "coverImages.title": "Weitere Bilder",
  "coverImages.hint":
    "Die Rückseite, der Buchrücken, ein Schutzumschlag: Bilder dieses Exemplars neben dem Titelbild, das das Regal zeigt.",
  "coverImages.alt": "Bild {number} von {title}",
  "coverImages.add": "Bild hinzufügen",
  "coverImages.adding": "Wird hinzugefügt...",
  "coverImages.shelve": "Als Titelbild verwenden",
  "coverImages.shelveFor": "Bild {number} als Titelbild verwenden",
  "coverImages.remove": "Entfernen",
  "coverImages.removeFor": "Bild {number} entfernen",
  "coverImages.removeConfirm":
    "Dieses Bild entfernen? Ein hochgeladenes Bild lässt sich nicht zurückholen.",
  "coverImages.loadFailed":
    "Die Bilder dieses Exemplars konnten nicht geladen werden.",
  "coverImages.failed": "Die Bilder konnten nicht geändert werden.",

  // ── Where this copy's files are, and a file held in another format ──────
  // The Files panel on the book page and the copy offer on the scan queue.
  "files.title": "Buchdateien",
  "files.hint":
    "Wo ein Browser die Dateien dieses Buchs zuletzt gemeldet hat. Endpaper speichert den Ort, nie die Datei.",
  "files.reported": "Zuletzt gemeldet am {date}",
  "files.missing": "Nicht gefunden seit {date}",
  "files.forget": "Vergessen",
  "files.forgetFor": "{path} vergessen",
  "files.forgetConfirm":
    "Vergessen, dass die Datei dieses Buchs unter {path} liegt? Wird der Ordner beim Scannen erneut gewählt, ist der Ort wieder erfasst.",
  "files.loadFailed":
    "Wo die Dateien dieses Buchs liegen, konnte nicht geladen werden.",
  "files.forgetFailed": "Dieser Ort konnte nicht vergessen werden.",
  "files.swept":
    "Die aus einem Ordner namens {root} gespeicherten Dateien wurden geprüft: {seen} noch vorhanden, {missing} nicht gefunden.",
  "files.sweptMoved":
    "{count} Dateien, die nicht am gespeicherten Ort lagen, wurden über den Fingerabdruck an anderer Stelle in diesem Ordner gefunden und sind nicht aufgeführt.",
  "files.sweptNotFound": "Nicht gefunden ({count})",
  "files.markMissing": "Als fehlend markieren",
  "files.markedMissing":
    "Beim jeweiligen Buch als fehlend markiert ({count}). Nichts wurde entfernt; wird der Ordner mit der Datei darin erneut gewählt, verschwindet die Markierung.",
  "files.sweptDifferent":
    "Keine der {count} aus einem Ordner namens {root} gespeicherten Dateien liegt in diesem, daher gilt er als anderer Ordner mit demselben Namen, und nichts wurde geprüft oder markiert.",
  "files.sweepFailed":
    "Die aus diesem Ordner gespeicherten Dateien konnten nicht alle geprüft oder markiert werden. Was bereits geschehen ist, bleibt.",
  "rapid.heldInAnotherFormat":
    "Schon in einer anderen Ausgabe in der Bibliothek, die Datei wurde deshalb nicht dort eingetragen.",
  "rapid.heldUnnamed":
    "Schon im Katalog, als mehr als ein Buch, und deshalb nicht hinzugefügt.",
  "rapid.recordDiffers":
    "Der Katalog führt diese ISBN unter einem anderen Titel, möglicherweise ein anderes Buch, es bleibt deshalb so, wie die Datei es beschreibt.",
  "rapid.keptTheFile": "Bleibt so, wie die Datei es beschreibt.",
  "rapid.theRecord": "Der Eintrag im Katalog: {record}",
  "rapid.keepTheFile": "Die Beschreibung der Datei behalten",
  "rapid.keepTheFileFor": "Die Beschreibung der Datei für {label} behalten",
  "rapid.addAsCopy": "Als eigenes Exemplar hinzufügen ({format})",
  "rapid.addAsCopyFor": "{label} als eigenes Exemplar hinzufügen",
  "format.filterAll": "Jede Ausgabe",

  // ── Herborgen und drüber reden ──────────────────────────────────────────
  "lending.label": "Verleihen",
  "lending.unset": "Nicht erfasst",
  "lending.filterAll": "Verleihen: beliebig",
  "lending.happy": "Borge ich gern her",
  "lending.in_use": "Brauche ich gerade selbst",
  "lending.never": "Wird nicht hergeborgt",
  "lending.neverWarning":
    'Dieses Buch ist als "wird nicht hergeborgt" markiert.',
  "lending.reservedWarning":
    "Dieses Buch gehört zum Präsenzbestand und ist nicht ausleihbar.",
  "lending.lendAnyway": "Trotzdem herborgen",
  "lending.damagedWarning":
    "Dieses Exemplar ist als beschädigt markiert. Vor dem Herborgen bitte ansehen.",
  "lending.lendDamaged": "Beschädigt herborgen",
  "lending.refusedDamaged":
    'Dieses Exemplar ist als beschädigt markiert. Wer es trotzdem herborgen will, kreuzt "Beschädigt herborgen" an und borgt es noch einmal her.',
  "lending.approvalWarning":
    "Dieses Exemplar wird nur mit Freigabe durch Admins ausgeliehen. Das Verleihen schickt eine Anfrage an die Admins; nach der Freigabe wird das Exemplar an der Ausleihe zur Abholung zurückgelegt.",
  "lending.refusedNotForLoan":
    'Dieses Buch ist nicht ausleihbar. Wer es trotzdem herborgen will, kreuzt "Trotzdem herborgen" an und borgt es noch einmal her.',
  "lending.refusedAlreadyRequested":
    "Für dieses Exemplar wartet bereits eine eigene Anfrage auf Freigabe durch Admins.",
  // Access requests: an ebook, or an audiobook carrying a digital reference, is
  // requested and granted rather than lent.
  "access.title": "Zugang zu diesem Exemplar",
  "access.explain":
    "Ein digitales Exemplar wird nicht verliehen, sondern auf Anfrage freigegeben. Endpaper speichert keine Datei, die Übergabe geschieht also außerhalb der App.",
  "access.request": "Zugang anfragen",
  "access.pending":
    "Zugang bei {holder} angefragt. Die Antwort steht noch aus.",
  "access.granted":
    "{holder} hat Zugang gewährt und gibt die Datei außerhalb der App weiter.",
  "access.declined": "{holder} hat abgelehnt. Eine neue Anfrage ist möglich.",
  "access.noHolder": "Niemand sonst hat dieses Exemplar.",
  "access.none": "Niemand hat um Zugang gebeten.",
  "access.waiting": "{name} wartet auf eine Antwort",
  "access.grantedTo": "Zugang gewährt für {name}",
  "access.declinedFor": "Abgelehnt für {name}",
  "access.grant": "Gewähren",
  "access.decline": "Ablehnen",
  "discuss.toggle": "Über dieses Buch rede ich gern, einfach danach fragen",
  "discuss.label": "Ansprechpartner",
  "discuss.badge": "Gesprächsstoff",
  "discuss.others": "{names} darauf ansprechen.",

  // ── Bibliothek übernehmen ───────────────────────────────────────────────
  "import.title": "Bibliothek übernehmen",
  "import.explain":
    "Ein CSV- oder TSV-Export aus Goodreads, LibraryThing, StoryGraph, Libib oder allem anderen mit einer Titelspalte. Die Spalten werden erkannt und angezeigt, bevor etwas gespeichert wird.",
  "import.chooseFile": "Datei auswählen",
  "import.reading": "Datei wird gelesen...",
  "import.importing": "Import läuft...",
  "import.confirm": "{count} Bücher importieren",
  "import.previewTitle": "{count} Zeilen gelesen. Gefundene Spalten:",
  "import.notFound": "In dieser Datei nicht gefunden: {fields}",
  "import.fieldTitle": "Titel",
  "import.fieldAuthor": "Autor",
  "import.fieldIsbn": "ISBN",
  "import.fieldStatus": "Lesestatus",
  "import.fieldRating": "Bewertung",
  "import.fieldDateRead": "Gelesen am",
  "import.fieldPublisher": "Verlag",
  "import.fieldYear": "Jahr",
  "import.fieldPages": "Seiten",
  "import.fieldFormat": "Format",
  "import.fieldTags": "Schlagwörter",
  "import.fieldBarcode": "Barcode",
  "import.fieldLocation": "Standort",
  "import.createMissing": "Bücher anlegen, die noch nicht im Katalog sind",
  "import.createMissingHint":
    "Diese Bücher kommen als nicht bestätigt an: ein Export sagt, was jemand gelesen hat, nicht, was im Regal steht.",
  "import.applyTags": "Schlagwörter mit übernehmen",
  "import.applyTagsHint":
    "Diese Datei enthält {count} verschiedene Schlagwörter. Angelegt werden sie hier für alle, unter Freie Schlagwörter, und lassen sich nur einzeln wieder entfernen.",
  "import.result":
    "{rowsRead} Zeilen gelesen, {matched} zugeordnet, {created} angelegt, {statusesUpdated} Lesestände aktualisiert.",
  "import.skipped":
    "{count} Zeilen hatten keinen Titel und wurden übersprungen.",
  "import.excluded":
    "{count} Zeilen sind in der Spalte {column} dieser Datei als gelöscht markiert und werden nicht importiert.",
  "import.excludedNoColumn":
    "Keine Spalte dieser Datei markiert Zeilen als gelöscht, es kommt also jede Zeile mit.",
  "import.descriptionsWithheld":
    "{count} Beschreibungen blieben unverändert. Jede gehört zu einem privaten Exemplar dieses Kontos und ist mit Exemplaren geteilt, die andere Mitglieder sehen können. Geändert werden sie an einem öffentlichen Exemplar, sofern es eines gibt.",
  "import.descriptionsWithheldOne":
    "1 Beschreibung blieb unverändert. Diese gehört zu einem privaten Exemplar dieses Kontos und ist mit Exemplaren geteilt, die andere Mitglieder sehen können. Geändert wird sie an einem öffentlichen Exemplar, sofern es eines gibt.",
  "import.excludedResult":
    "{count} Zeilen waren in dieser Datei als gelöscht markiert und wurden nicht importiert.",
  "import.readAs": "Als Export von {service} gelesen.",
  "import.readAsGeneric": "Als einfache Tabelle gelesen, die Spalten geraten.",
  "import.unmatched": "Nicht im Katalog gefunden:",
  "import.inTrash":
    "{count} Zeilen nennen ein Buch im Papierkorb, und für sie wurde nichts geschrieben. Wird es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht, lassen sie sich erneut importieren:",
  "import.ambiguous":
    "{count} Zeilen passen zu zwei oder mehr Büchern in diesem Regal, und für sie wurde nichts geschrieben, statt zwischen ihnen zu raten:",
  "import.copiesAdded":
    "{count} Exemplare wurden aus den Exemplardaten der Datei hinzugefügt. Jedes gehört der Bibliothek. Ein Barcode aus der Datei bleibt als bisherige Nummer erhalten.",
  "import.copiesAddedOne":
    "1 Exemplar wurde aus den Exemplardaten der Datei hinzugefügt. Es gehört der Bibliothek. Ein Barcode aus der Datei bleibt als bisherige Nummer erhalten.",
  "import.copiesNotAdded":
    "{count} Exemplare von Büchern, die schon im Katalog stehen, tragen keinen Barcode und wurden nicht hinzugefügt: ein erneuter Import der Datei hätte sie doppelt angelegt.",
  "import.copiesNotAddedOne":
    "1 Exemplar eines Buchs, das schon im Katalog steht, trägt keinen Barcode und wurde nicht hinzugefügt: ein erneuter Import der Datei hätte es doppelt angelegt.",
  "import.copiesWithheld":
    "{count} Exemplare eines privaten Buchs, dessen Beschreibung andere Exemplare teilen, wurden nicht hinzugefügt, wie auch die übrigen Angaben der Datei nicht übernommen wurden.",
  "import.copiesWithheldOne":
    "1 Exemplar eines privaten Buchs, dessen Beschreibung andere Exemplare teilen, wurde nicht hinzugefügt, wie auch die übrigen Angaben der Datei nicht übernommen wurden.",
  "import.copiesOverTheCap":
    "{count} Exemplare wurden nicht hinzugefügt, weil sie über der Höchstzahl an Exemplaren liegen, die ein Datensatz oder eine Datei anlegen darf.",
  "import.copiesOverTheCapOne":
    "1 Exemplar wurde nicht hinzugefügt, weil es über der Höchstzahl an Exemplaren liegt, die ein Datensatz oder eine Datei anlegen darf.",
  "import.items":
    "{count} Zeilen nennen ein Exemplar mit Barcode oder Standort. Der Import fügt sie als Exemplare der Bibliothek hinzu.",
  "import.copiesRefused":
    "{count} Exemplare wurden nicht hinzugefügt, weil ein anderes Exemplar denselben Barcode bereits trägt:",
  "import.barcodesDropped":
    "{count} Exemplare wurden ohne den bisherigen Barcode aus der Datei hinzugefügt, da er wie eine ISBN, ein Bibliotheksausweis oder ein eigenes Etikett dieser Bibliothek aussieht. Jedes braucht ein neues Etikett:",

  // ── MARC (Bibliotheksmodus) ─────────────────────────────────────────────
  "marc.title": "Einen Katalog übernehmen",
  "marc.explain":
    "Eine MARCXML- oder ISO-2709-Datei (.mrc), die eine andere Bibliothek exportiert hat. Datensätze werden über die ISBN zugeordnet, sonst über Verfasser und Titel zusammen, damit ein zweiter Import derselben Datei den Katalog nicht verdoppelt.",
  "marc.chooseFile": "MARC-Datei auswählen",
  "marc.reading": "Datei wird gelesen...",
  "marc.importing": "Wird importiert...",
  "marc.previewTitle":
    "{total} Datensätze in der Datei, {readable} davon kann diese App speichern.",
  "marc.alreadyHeld":
    "{count} davon stehen bereits in diesem Regal und werden ergänzt statt neu angelegt.",
  "marc.inTrash":
    "{count} tragen eine ISBN, die nur ein Buch im Papierkorb hat, und bleiben unangetastet, bis es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht ist.",
  "marc.ambiguous":
    "{count} passen zu zwei oder mehr Büchern in diesem Regal und bleiben unangetastet, statt zwischen ihnen zu raten.",
  "marc.skipped":
    "{count} Datensätze haben keinen Titel und bleiben unberücksichtigt.",
  "marc.items":
    "{count} Exemplare werden in den Datensätzen genannt. Der Import fügt sie als Exemplare der Bibliothek hinzu.",
  "marc.createMissing":
    "Die {count} Datensätze anlegen, die dieser Katalog nicht hat",
  "marc.createMissingHint":
    "Diese Datensätze werden als nicht bestätigt angelegt: der Datensatz einer anderen Bibliothek sagt, dass jene Bibliothek das Buch besitzt, nicht diese.",
  "marc.confirm": "{count} Datensätze importieren",
  "marc.confirmMatchedOnly": "{count} bereits vorhandene Datensätze ergänzen",
  "marc.result":
    "{rowsRead} Datensätze gelesen, {matched} zugeordnet, {created} angelegt.",
  "marc.resultSkipped":
    "{count} Datensätze blieben unberücksichtigt, weil sie keinen Titel haben.",
  "marc.resultInTrash":
    "{count} Datensätze tragen eine ISBN, die nur ein Buch im Papierkorb hat, und für sie wurde nichts geschrieben. Wird es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht, lassen sie sich erneut importieren:",
  "marc.resultAmbiguous":
    "{count} Datensätze passen zu zwei oder mehr Büchern in diesem Regal, und für sie wurde nichts geschrieben, statt zwischen ihnen zu raten:",

  // ── Undo an import ───────────────────────────────────────────────────
  "importBatches.title": "Einen Import zurücknehmen",
  "importBatches.explain":
    "Jeder CSV- oder MARC-Import, der Bücher hinzugefügt hat, der neueste zuerst. Wer einen in den Papierkorb legt, legt jedes Buch dorthin, das er hinzugefügt hat, und jedes lässt sich von dort zurückholen. Ein Buch, das er nur zugeordnet hat, war schon vorher da und bleibt. Ein Buch, das seither im Papierkorb liegt, mit einem anderen zusammengeführt oder privat gemacht wurde, zählt nicht als noch im Regal.",
  "importBatches.none": "Noch kein Import hat Bücher hinzugefügt.",
  "importBatches.row":
    "{origin} am {date} von {who}: {onShelf} von {added} Büchern noch im Regal",
  "importBatches.rowNobody":
    "{origin} am {date}: {onShelf} von {added} Büchern noch im Regal",
  "importBatches.trash": "Seine Bücher in den Papierkorb",
  "importBatches.confirmTitle": "Diesen Import in den Papierkorb legen?",
  "importBatches.confirmBody":
    "Die {count} Bücher dieses Imports, die noch im Regal stehen, kommen in den Papierkorb, auch eines, das seither bearbeitet, beschriftet oder aufgestellt wurde. Jedes lässt sich von dort zurückholen.",
  "importBatches.trashed": "{count} Bücher in den Papierkorb gelegt.",
  "importBatches.trashedSomeOut":
    "{updated} Bücher in den Papierkorb gelegt, {unchanged} wegen Ausleihe geblieben.",

  // ── Calibre library import ─────────────────────────────────────────
  "calibre.title": "Eine Calibre-Bibliothek übernehmen",
  "calibre.explain":
    "Calibre legt seinen Index in einer Datei namens metadata.db im Wurzelverzeichnis der Bibliothek ab. Darin steht, was der Feed nicht hat: die ISBN und jede weitere Kennung, die Reihe und die Position darin, und ob ein Buch eine Datei hat.",
  "calibre.safety":
    "Zuerst eine Kopie von metadata.db an einer anderen Stelle anlegen und diese Kopie wählen. Eine Calibre-Bibliothek hat genau einen Schreiber, und wer die Datei liest, während gerade geschrieben wird, bekommt eine halb geschriebene Kopie. Dafür nicht den Calibre-Desktop starten.",
  "calibre.chooseFile": "Eine Kopie von metadata.db wählen",
  "calibre.reading": "Bibliothek wird gelesen...",
  "calibre.previewTitle":
    "{total} Bücher in der Bibliothek, {importable} davon mit Titel.",
  "calibre.withIsbn": "{count} haben eine ISBN.",
  "calibre.withSeries": "{count} gehören zu einer Reihe.",
  "calibre.withFile": "{count} haben eine Datei in der Bibliothek.",
  "calibre.crossCheck": "Den Bibliotheksordner wählen",
  "calibre.crossCheckHint":
    "Optional. Den Bibliotheksordner wählen. Jede metadata.opf darin ergänzt, was der Index offen gelassen hat, und für jede Buchdatei, die der Index nennt, wird beim Buch gespeichert, wo sie liegt: der Dateiname, die Ordner darüber und ein Fingerabdruck, der hier aus bis zu 12 KiB der Datei berechnet wird, damit die Datei wiederzufinden ist. Alle, die das Buch sehen, sehen auch das. Keine Datei wird hochgeladen. Der Browser fragt nach, bevor er einen so großen Ordner freigibt. Wird der Ordner erneut gewählt, werden die aus jedem Ordner dieses Namens gespeicherten Dateien geprüft und die nicht gefundenen aufgeführt, um sie mit einem Knopfdruck als fehlend zu markieren; nichts wird entfernt.",
  "calibre.crossCheckResult":
    "Bei {checked} Büchern lag eine Datei daneben: {filled} Felder ergänzt, {disagreed} mit abweichendem Wert, bei denen der Index behalten wurde.",
  "calibre.progress": "{done} von {total}",
  "calibre.confirm": "{count} Bücher importieren",
  "calibre.importing": "Wird importiert...",
  "calibre.stop": "Anhalten",
  "calibre.result": "{added} Bücher hinzugefügt.",
  "calibre.resultStopped":
    "Angehalten. Vorher wurden {added} Bücher hinzugefügt.",
  "calibre.resultFailures": "{count} konnten nicht hinzugefügt werden:",
  "calibre.duplicate": "bereits im Katalog",
  "calibre.notAdded": "nicht hinzugefügt",
  "calibre.inTrash":
    "im Papierkorb und nicht selbst hinzugefügt; wird es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht, lässt es sich erneut importieren",
  "calibre.located":
    "Bei {count} liegen die Dateien im gewählten Ordner, und beim Buch wird gespeichert, wo jede Datei liegt.",
  "calibre.already":
    "{count} waren schon in der Bibliothek und wurden nicht noch einmal hinzugefügt. Wo die Dateien liegen, wurde gespeichert, außer wo der Ort schon bei einem anderen Buch gespeichert war.",
  "calibre.otherFormat":
    "{count} sind schon als ein anderes Exemplar in der Bibliothek, etwa als gedrucktes Buch, deshalb wurden weder das Buch noch der Ort seiner Dateien hinzugefügt. Den Bibliotheksordner auf der Seite Scannen wählen, um jedes als eigenes Exemplar hinzuzufügen.",
  "calibre.unreferenced":
    "{count} davon wurden hinzugefügt, ohne dass gespeichert wurde, wo alle Dateien liegen. Ein erneuter Import mit gewähltem Bibliotheksordner holt das nach.",
  "calibre.atCeiling":
    "{count} waren schon in der Bibliothek und haben bereits so viele Dateiorte, wie ein Buch haben kann. Wo einige der Dateien liegen, wurde deshalb nicht gespeichert.",
  "calibre.filesLeft":
    "Dateien, deren Ort schon bei einem anderen Buch der Bibliothek gespeichert ist und die deshalb dort blieben: {count}.",
  "calibre.heldUnnamed": "bereits im Katalog, als mehr als ein Buch",
  "calibre.failureNotADatabase": "Diese Datei ist keine SQLite-Datenbank.",
  "calibre.failureDamaged":
    "Diese Kopie ist beschädigt. So sieht eine Kopie aus, die entstand, während in die Bibliothek geschrieben wurde: bitte eine neue anlegen.",
  "calibre.failureTooLarge":
    "Diese Datei ist zu groß, um sie im Browser zu lesen.",
  "calibre.failureNoEngine":
    "Dieser Browser konnte den Leser für SQLite-Dateien nicht laden.",
  "calibre.failureNotCalibre": "Diese Datenbank ist keine Calibre-Bibliothek.",
  "calibre.failureEmpty": "Diese Calibre-Bibliothek enthält keine Bücher.",

  // ── Import von einem Gerät oder aus einem Shop ──────────────────────────
  "stores.title":
    "Eine Bibliothek von einem Gerät oder aus einem Shop übernehmen",
  "stores.explain":
    "Die Datei bleibt in diesem Browser. Gelesen wird daraus nur, was die Bücher über sich selbst angeben, und mehr erreicht die Bibliothek nicht. Keine Buchdatei wird hochgeladen. Es lassen sich mehrere Quellen wählen: was sich nicht lesen lässt, kostet diese eine Quelle und sonst nichts.",
  "stores.thenLookThemUp":
    'Ein Store übergibt dieser Bibliothek, was der Store weiß, und das ist oft ein Titel und eine Kennung. Bücher, die ohne ISBN ankommen, lassen sich danach unter "Bücher aus einem Store" weiter unten auf dieser Seite ergänzen.',
  "stores.kobo.name": "Kobo",
  "stores.kobo.explain":
    "Ein Kobo legt seine Bibliothek in einer Datei namens KoboReader.sqlite ab, in einem versteckten Ordner namens .kobo im Wurzelverzeichnis des Geräts. Das Gerät anschließen und diese Datei wählen.",
  "stores.kobo.choose": "KoboReader.sqlite wählen",
  "stores.kobo.tolino":
    "Ein tolino sollte hier ebenfalls funktionieren. Er läuft mit Kobos Software und legt dieselbe Datei an, und dieser Leser wurde aus dem Kobo-Treiber von calibre gebaut, der beide Geräte bedient. Getestet wurde er nie an einem tolino, deshalb sind zwei Beobachtungen eine Rückmeldung wert: nach dem Import fehlende Bücher, besonders die selbst auf das Gerät kopierten, und ein im tolino-Shop geliehenes Buch, das ankommt, als wäre es gekauft.",
  "stores.playBooks.name": "Google Play Books",
  "stores.playBooks.explain":
    "Bei Google Takeout einen Play-Books-Export anfordern und das erzeugte Zip wählen. Die Bücher darin werden hier geöffnet, um zu lesen, was sie über sich selbst angeben; die Buchdatei selbst verlässt den Browser nicht.",
  "stores.playBooks.choose": "Ein Takeout-Archiv wählen",
  "stores.appleBooks.name": "Apple Books",
  "stores.appleBooks.explain":
    "Apple Books legt seine Bibliothek in einer Datei ab, deren Name mit BKLibrary beginnt und auf .sqlite endet, unterhalb von Library/Containers auf dem Mac. Diese Datei herauskopieren und die Kopie wählen.",
  "stores.appleBooks.choose": "Eine BKLibrary-Datei wählen",
  "stores.appleBooks.sidecar":
    "Falls vorhanden, auch die Datei mit der Endung -wal mitkopieren und neben der Datenbank belassen. Apple Books schreibt die jüngsten Änderungen dorthin, und eine ohne sie kopierte Datenbank kann so gelesen werden, als wäre die Bibliothek leer.",
  "stores.kindle.name": "Kindle für PC",
  "stores.kindle.explain":
    "Kindle für PC führt ein Verzeichnis der eigenen Bibliothek in einer Datei namens KindleSyncMetadataCache.xml im Ordner der Anwendung. Diese Datei wählen. Es wird keine Buchdatei geöffnet und nichts kommt dem Kopierschutz einer solchen nahe.",
  "stores.kindle.choose": "KindleSyncMetadataCache.xml wählen",
  "stores.kindle.windowsOnly":
    "Nur Windows. Die Kindle-App für Mac legt diese Datei nicht an, eine Mac-Bibliothek lässt sich hier daher noch nicht lesen.",
  "stores.failureNotAnAppleBooksLibrary":
    "Diese Datenbank ist keine Apple-Books-Bibliothek.",
  "stores.failureNotAKindleLibrary": "Diese Datei ist kein Kindle-Verzeichnis.",
  "stores.adobe.name": "Adobe Digital Editions",
  "stores.adobe.explain":
    "Adobe Digital Editions legt zu jedem ausgelieferten Buch einen Eintrag als XML an. Ab Version 2 ist das eine Datei je Buch in einem Ordner namens Manifest innerhalb des Digital-Editions-Ordners, bei älteren Versionen eine einzelne manifest.xml.",
  "stores.adobe.choose": "Eine Katalogdatei wählen",
  "stores.adobe.oneBook":
    "Ab Version 2 wird hier ein Buch je gewählter Datei gelesen, weil der Katalog so geschrieben wird. Außerdem erfasst Adobe Digital Editions eine Ausleihe und einen Kauf auf dieselbe Weise, deshalb kommen Bücher von hier mit ungeklärtem Besitz an und nicht als Bücher im eigenen Bestand. Das lässt sich anschließend selbst setzen.",
  "stores.moonReader.name": "Moon+ Reader",
  "stores.moonReader.explain":
    "Moon+ Reader schreibt eine Sicherung der eigenen Bibliothek aus der App heraus, unter Optionen, Sichern und Wiederherstellen. Die erzeugte Sicherungsdatei wählen. Erfasst werden der Dateipfad, der Titel und der Autor; ISBN, Verlag und Jahr führt die App nicht.",
  "stores.moonReader.choose": "Eine Moon+-Sicherung wählen",
  "stores.failureNotADigitalEditionsCatalogue":
    "Diese Datei ist kein Adobe-Digital-Editions-Katalog.",
  "stores.failureNotAMoonReaderBackup":
    "Diese Datei ist keine Moon+-Reader-Sicherung.",
  "stores.reading": "{file} wird gelesen...",
  "stores.sourceRead": "{count} Bücher gelesen.",
  "stores.sourceSkipped":
    "{count} weitere Einträge waren keine Bücher dieses Kontos.",
  "stores.sourceRefused":
    "{count} Bücher waren benannt und ließen sich nicht öffnen.",
  "stores.sourceLost": "{store} wurde übersprungen: {reason}",
  "stores.previewTitle":
    "{total} Bücher insgesamt, {importable} davon mit Titel.",
  "stores.progress": "{done} von {total}",
  "stores.confirm": "{count} Bücher importieren",
  "stores.importing": "Wird importiert...",
  "stores.stop": "Anhalten",
  "stores.result": "{added} Bücher hinzugefügt.",
  "stores.resultStopped":
    "Angehalten. Vorher wurden {added} Bücher hinzugefügt.",
  "stores.resultFailures": "{count} konnten nicht hinzugefügt werden:",
  "stores.duplicate": "bereits im Katalog",
  "stores.notAdded": "nicht hinzugefügt",
  "stores.inTrash":
    "im Papierkorb und nicht selbst hinzugefügt; wird es zurückgelegt oder von dem Mitglied, das es hinzugefügt hat (oder von einem Admin, wenn es niemand hinzugefügt hat), endgültig gelöscht, lässt es sich erneut importieren",
  "stores.failureNotADatabase": "Diese Datei ist keine SQLite-Datenbank.",
  "stores.failureNotAKobo": "Diese Datenbank ist keine Kobo-Bibliothek.",
  "stores.failureNotAnArchive": "Diese Datei ist kein Zip-Archiv.",
  "stores.failureNotATakeout": "Dieses Archiv enthält kein Play-Books-Buch.",
  "stores.failureDamaged":
    "Diese Datei ist beschädigt und ließ sich nicht bis zum Ende lesen.",
  "stores.failureTooLarge":
    "Diese Datei ist zu groß, um sie im Browser zu lesen.",
  "stores.failureNoEngine":
    "Dieser Browser konnte den Leser für SQLite-Dateien nicht laden.",
  "stores.failureNoInflate": "Dieser Browser kann keine Zip-Archive entpacken.",
  "stores.failureProtected": "Dieses Archiv ist passwortgeschützt.",
  "stores.failureUnsupported":
    "Dieses Archiv ist auf eine Art gepackt, die hier nicht gelesen werden kann.",
  "stores.failureEmpty":
    "Diese Quelle enthält keine Bücher. Falls die Datei von einem Gerät kopiert wurde: bitte prüfen, ob alles daneben ebenfalls mitkopiert wurde.",

  // ── Sicherung ───────────────────────────────────────────────────────────
  "backup.title": "Sicherung",
  "backup.explain":
    "Eine vollständige Kopie der Bibliothek: alle Bücher, Konten, Notizen, Ausleihen, Lesestände und Cover. Der CSV-Export ist das nicht. Er enthält eine Zeile pro Buch und lässt den Rest weg.",
  "backup.download": "Sicherung herunterladen",
  "backup.downloadFailed": "Die Sicherung konnte nicht erstellt werden.",
  "backup.restoreTitle": "Aus einer Sicherung wiederherstellen",
  "backup.restoreWarning":
    "Beim Wiederherstellen wird alles in dieser Bibliothek ersetzt. Bücher, die nach der Sicherung dazugekommen sind, sind weg.",
  "backup.chooseFile": "Sicherungsdatei",
  "backup.restoreAction": "Aus {name} wiederherstellen",
  "backup.restoreConfirm":
    "Alle Bücher, Konten und Cover dieser Bibliothek durch die Sicherung ersetzen? Das lässt sich nicht rückgängig machen.",
  "backup.restoreFailed":
    "Diese Sicherung konnte nicht wiederhergestellt werden.",
  "backup.restored": "{books} Bücher und {covers} Cover wiederhergestellt.",
  "backup.scheduled":
    "Der Server hat seine tägliche Sicherung zuletzt am {date} erstellt.",
  "backup.scheduledNone":
    "Der Server hat seine tägliche Sicherung noch nicht erstellt.",
  "backup.scheduledStale":
    "Die Sicherung des Servers ist über zwei Tage alt, oder es gibt keine. Das Serverprotokoll nennt den Grund.",

  // ── Cover ───────────────────────────────────────────────────────────────
  "covers.title": "Cover",
  "covers.explain":
    "Cover werden einmal geholt und aus dieser Bibliothek ausgeliefert. Ein Buch behält sein Cover also auch dann, wenn der Bilddienst verschwindet, von dem es stammt. Bücher aus einem Import haben noch keines.",
  "covers.backfill": "Fehlende Cover holen",
  "covers.backfillFailed": "Die Cover konnten nicht geholt werden.",
  "covers.result":
    "{examined} Bücher geprüft und {stored} Cover gespeichert. Für {missing} hat kein Bilddienst eines.",
  "covers.unreachable":
    "Für {count} davon gibt es irgendwo ein Cover, das von hier aus nicht geladen werden konnte. Diese Bücher behalten ihren Link und werden beim nächsten Durchlauf durch die Bibliothek erneut abgerufen.",
  "covers.remaining":
    "Noch {remaining} Bücher offen. Noch einmal ausführen, um weiterzumachen.",
  "covers.allDone": "Jedes Buch, das ein Cover haben kann, hat eines.",

  // ── Store-Kennungen ─────────────────────────────────────────────────────
  "storeIdentifiers.title": "Bücher aus einem Store",
  "storeIdentifiers.explain":
    "Ein Google-Play-Books-Export benennt jedes Buch mit seiner Google-Books-Kennung und enthält keine ISBN. Solche Bücher kommen also mit einem Titel und sonst wenig an. Hier wird jedes über diese Kennung nachgeschlagen, und das ist eindeutig, wo ein Abgleich über den Titel geraten ist.",
  "storeIdentifiers.run": "Bücher anhand der Store-Kennung nachschlagen",
  "storeIdentifiers.failed":
    "Diese Bücher konnten nicht nachgeschlagen werden.",
  "storeIdentifiers.result":
    "{examined} Bücher geprüft und {enriched} ergänzt.",
  "storeIdentifiers.notFound":
    "Zu {count} davon hat Google keinen Eintrag. Diese Kennungen lösen sich auch bei weiteren Durchläufen nicht auf.",
  "storeIdentifiers.unavailable":
    "Für {count} davon hat Google nicht geantwortet. In ein paar Minuten noch einmal ausführen.",
  "storeIdentifiers.unresolvable":
    "{count} davon tragen etwas, das keine Google-Kennung ist. Danach wurde also gar nicht erst gefragt, und ein weiterer Durchlauf ändert daran nichts.",
  "storeIdentifiers.remaining":
    "Noch {remaining} Bücher offen. Noch einmal ausführen, um weiterzumachen.",
  "storeIdentifiers.allDone":
    "Jedes Buch, das über eine Google-Kennung ergänzt werden kann, wurde nachgeschlagen.",

  // ── Über ────────────────────────────────────────────────────────────────
  "about.title": "Über Endpaper",
  "about.versionLabel": "Version",
  "about.licenceLabel": "Lizenz",
  "about.sourceLabel": "Quelltext",
  "about.support":
    "Wer Endpaper mag und meine Arbeit unterstützen möchte, kann mir einen Kaffee spendieren. Er hilft, den öffentlichen Server zu finanzieren, der zwei Endpaper-Installationen miteinander verbindet. Alle Funktionen sind so oder so kostenlos.",
  "about.kofiAlt": "Endpaper auf Ko-fi unterstützen",

  // ── Gespeicherte Ansichten ──────────────────────────────────────────────
  "saved.saveThisView": "Ansicht speichern",
  "saved.nameLabel": "Name für diese Ansicht",
  "saved.namePlaceholder": "Ungelesen auf dem Dachboden",
  "saved.forget": "{name} vergessen",

  // ── Papierkorb ──────────────────────────────────────────────────────────
  "nav.trash": "Papierkorb",
  "trash.title": "Papierkorb",
  "trash.explain":
    "Gelöschte Bücher warten hier, bis der Papierkorb geleert wird. Von allein wird nichts entfernt.",
  "trash.empty": "Der Papierkorb ist leer",
  "trash.emptyHint":
    "Bücher, die gelöscht werden, landen hier, mit allem, was daran hängt.",
  "trash.deletedOn": "Gelöscht am {date}",
  "trash.restore": "Zurücklegen",
  "trash.restored": "Wieder im Regal.",
  "trash.deleteForever": "Endgültig löschen",
  "trash.deleteForeverConfirm":
    '"{title}" endgültig löschen? Das lässt sich nicht rückgängig machen.',
  "trash.emptyAll": "Papierkorb leeren",
  "trash.emptyAllConfirm":
    "Alle selbst hinzugefügten Bücher im Papierkorb endgültig löschen? Bücher anderer Mitglieder bleiben hier. Das lässt sich nicht rückgängig machen.",
  "trash.emptyAllConfirmAdmin":
    "Alle selbst hinzugefügten Bücher im Papierkorb endgültig löschen, und alle, bei denen niemand als hinzufügendes Mitglied verzeichnet ist? Bücher anderer Mitglieder bleiben hier. Das lässt sich nicht rückgängig machen.",
  "trash.emptied": "{count} Bücher endgültig gelöscht.",
  "trash.notYours":
    "Von einem anderen Mitglied hinzugefügt. Endgültig löschen kann es nur dieses Mitglied.",
  "trash.noAdder":
    "Niemand ist als hinzufügendes Mitglied verzeichnet. Endgültig löschen kann es nur ein Admin.",
  "trash.movedCount": "{count} Bücher in den Papierkorb verschoben.",
  "trash.open": "Papierkorb öffnen",

  // ── Wunschliste ─────────────────────────────────────────────────────────
  "nav.wishlist": "Wunschliste",
  "wishlist.title": "Wunschliste",
  "wishlist.empty": "Nichts auf der Wunschliste",
  "wishlist.emptyHint":
    "Ein Buch, das noch fehlt: als Wunsch und als nicht vorhanden markieren.",
  "wishlist.explain": "Gewünschte Bücher, die nicht im Regal stehen.",

  // ── Hilfe ───────────────────────────────────────────────────────────────
  "help.title": "Was ist das?",
  "help.aboutSearch": "Über die Buchsuche",
  "help.aboutEnrich": "Über zusätzliche Buchdetails",

  "help.googleBooks.title": "Google-Books-Abfrage",
  "help.googleBooks.what":
    "Google Books ergänzt Angaben, die ein Barcode nicht enthält: Seitenzahl, Sprache, Kategorien, Reihe und eine Beschreibung. Dafür braucht es einen kostenlosen API-Schlüssel, den ein Admin einmal für alle hier einrichtet.",
  "help.googleBooks.notConfigured":
    "Es ist noch kein Schlüssel hinterlegt, deshalb ist die Funktion aus. So kommt man an einen.",
  "help.googleBooks.step1": "In der Google-Cloud-Konsole ein Projekt anlegen.",
  "help.googleBooks.step2": "Die Books API für dieses Projekt aktivieren.",
  "help.googleBooks.step3": "Unter Anmeldedaten einen API-Schlüssel erstellen.",
  "help.googleBooks.step4":
    "Den Schlüssel hier in den Einstellungen eintragen und die Funktion einschalten.",
  "help.googleBooks.cost":
    "Die Books API ist kostenlos. Eine Kreditkarte ist nicht nötig, und das Tageskontingent reicht für eine private Bibliothek um ein Vielfaches.",
  "help.googleBooks.restrict":
    "Der Schlüssel liegt hier und wird nur von diesem Server aus verwendet, deshalb genügt es, ihn auf die Books API zu beschränken. Nach dem Speichern wird er nie wieder angezeigt.",
  "help.googleBooks.toSettings": "Einstellungen öffnen",
  "help.googleBooks.adminOnly":
    "Nur ein Admin kann den Schlüssel speichern. Wer keiner ist, kann einem Admin diese Seite schicken.",

  "help.disabledSearch":
    "Die Suche funktioniert ohne Schlüssel. Ein Schlüssel ergänzt Beschreibungen und Genres in den Treffern.",
  "help.disabledEnrich":
    "Zusätzliche Details funktionieren ohne Schlüssel. Ein Schlüssel ergänzt Beschreibungen und Genres.",

  // ── Maskierte Felder ────────────────────────────────────────────────────
  "field.show": "Anzeigen",
  "field.hide": "Verbergen",

  // ── Fehler ──────────────────────────────────────────────────────────────
  "error.404.code": "Fehler 404",
  "error.404.title": "Hier ist nichts",
  "error.404.message":
    "Diese Seite oder dieses Buch konnte nicht gefunden werden. Vielleicht wurde es aus dem Katalog entfernt.",
  "error.403.code": "Fehler 403",
  "error.403.title": "Nicht erlaubt",
  "error.403.message":
    "Dieses Konto hat darauf keinen Zugriff. Falls es das haben sollte, hilft die Person weiter, die die Bibliothek eingerichtet hat.",
  "error.500.code": "Fehler 500",
  "error.500.title": "Da ist etwas kaputt",
  "error.500.message":
    "Hier wurde nichts falsch gemacht, der Fehler liegt bei uns. Meistens hilft ein Neuladen.",
  "error.sessionEnded.code": "Fehler 401",
  "error.sessionEnded.title": "Die Sitzung ist beendet",
  "error.sessionEnded.message":
    "Das Anmeldeportal hat diese Sitzung beendet, und ein Neuladen hat sie nicht zurückgebracht. Bitte erneut anmelden.",
  "error.sessionEnded.action": "Erneut anmelden",
  "error.unloaded.code": "Nicht geladen",
  "error.unloaded.title": "Diese Ansicht wurde nicht geladen",
  "error.unloaded.message":
    "Die Verbindung ist abgebrochen, oder Endpaper wurde aktualisiert, nachdem dieser Tab geöffnet wurde. Neu laden holt die aktuelle Version.",
  "error.backToLibrary": "Zurück zur Bibliothek",
  "error.reload": "Seite neu laden",

  // ── Der veröffentlichte Katalog ─────────────────────────────────────────
  //
  // Wer diese Seiten liest, gehört nicht zum Haushalt. Früher wurde hier
  // gesiezt, während der Rest der Anwendung duzte; seit die ganze Datei ohne
  // Anrede auskommt, braucht dieser Abschnitt keine eigene Regel mehr.
  "public.title": "Katalog",
  "public.skipToContent": "Zum Katalog springen",
  "public.signIn": "Anmelden",
  "public.setUpDevice": "Dieses Gerät einrichten",
  "public.search": "In diesem Katalog suchen...",
  "public.onTheShelfNow": "Jetzt im Regal",
  "public.searchLabel": "In diesem Katalog suchen",
  "public.resultCount": "{count} Bücher",
  "public.resultCountOne": "1 Buch",
  "public.noResults": "Nichts gefunden",
  "public.noResultsHint":
    "Weniger Wörter, eine andere Schreibweise oder weniger Filter versuchen.",
  "public.emptyHint": "In diesem Katalog steht noch nichts.",
  "public.loadMore": "Mehr anzeigen",
  "public.backToCatalogue": "Zurück zum Katalog",
  "public.closedTitle": "Hier ist nichts",
  "public.closedHint": "Diese Bibliothek veröffentlicht ihren Katalog nicht.",
  "public.newArrivals.link": "Neu im Regal",
  "public.newArrivals.title": "Neu im Regal",
  "public.newArrivals.nothing": "Noch ist nichts aufgenommen.",
  "public.newArrivals.unpublished":
    "Diese Bibliothek listet ihre neuen Titel nicht.",
  "public.numbers.link": "Die Bibliothek in Zahlen",
  "public.numbers.title": "Die Bibliothek in Zahlen, {year}",
  "public.numbers.years": "Jahre",
  "public.numbers.noYear":
    "Für kein abgeschlossenes Jahr liegen Zahlen dieser Bibliothek vor.",
  "public.numbers.nothing": "Für dieses Jahr liegen noch keine Zahlen vor.",
  "public.numbers.unpublished": "Diese Bibliothek veröffentlicht keine Zahlen.",
  "public.numbers.atLeast": "mindestens {value}",
  "public.numbers.fewerThan": "weniger als {value}",
  "public.numbers.partialHint":
    "Eine Zahl mit „mindestens“ wurde nicht über das ganze Jahr gezählt.",
  "public.numbers.loans": "Ausleihen",
  "public.numbers.renewals": "Verlängerungen",
  "public.numbers.activeUsers": "Aktive Nutzer",
  "public.numbers.visits": "Besuche",
  "public.numbers.inHouseUse": "Präsenznutzung",
  "public.numbers.additions": "Zugänge",
  "public.numbers.withdrawals": "Abgänge",
  "public.numbers.stock": "Bestand am Jahresende",
  "public.classifications": "Klassifikation",
  "public.fact.isbn": "ISBN",
  "public.fact.publisher": "Verlag",
  "public.fact.year": "Jahr",
  "public.fact.language": "Sprache",
  "public.fact.pages": "Seiten",
  "public.fact.format": "Ausgabeform",
  "public.fact.series": "Reihe",
  "public.fact.location": "Standort",
  "public.fact.callNumber": "Signatur",
  "public.availability.on_shelf": "Im Regal",
  "public.availability.on_loan": "Ausgeliehen",
  "public.availability.not_for_loan": "Nicht ausleihbar",
  "public.request.ask": "An der Theke zurücklegen lassen",
  "public.request.joinQueue": "Vormerken",
  "public.request.asked": "Angefragt. Das Buch wird an der Theke zurückgelegt.",
  "public.request.askedReadingRoom":
    "Angefragt. Ein Exemplar wird an der Theke zurückgelegt, zum Lesen im Lesesaal am Tag der Abholung.",
  "public.request.queued":
    "Alle Exemplare sind ausgeliehen. Platz {position} in der Warteschlange; sobald ein Exemplar zurückkommt, wird es an der Theke zurückgelegt.",
  "public.request.leftQueue": "Aus der Warteschlange ausgetragen.",
  "public.request.withdraw": "Anfrage zurückziehen",
  "public.request.withdrawn":
    "Zurückgezogen. Das Exemplar ist wieder für andere da.",
  "public.request.withdrawnUnknown": "Anfrage zurückgezogen.",
  "public.request.refused.card_expired":
    "Der Bibliotheksausweis ist abgelaufen. Bitte an der Theke fragen.",
  "public.request.refused.fee_blocked":
    "Auf dem Ausweis sind Gebühren offen. Bitte an der Theke fragen.",
  "public.request.refused.patron_blocked":
    "Der Ausweis ist für Ausleihen gesperrt. Bitte an der Theke fragen.",
  "public.request.refused.request_limit":
    "Das Limit für offene Anfragen ist erreicht. Bitte an der Theke fragen.",
  "public.request.refused.already_requested":
    "Dieser Titel ist bereits angefragt.",
  "public.request.refused.already_has_it":
    "Dieser Titel ist auf diesem Ausweis bereits ausgeliehen.",
  "public.request.refused.not_holdable":
    "Dieser Titel wird nicht verliehen und lässt sich daher nicht anfragen.",
  "public.request.refused.no_copy_in":
    "Zurzeit lässt sich kein Exemplar dieses Titels zurücklegen.",
  "public.request.refused.other":
    "Die Anfrage ist nicht durchgegangen. Bitte erneut versuchen.",
  "public.list.add": "Auf die eigene Liste",
  "public.list.added": "Auf der eigenen Liste.",
  "public.list.remove": "Von der eigenen Liste entfernen",
  "public.list.removed": "Von der eigenen Liste entfernt.",
  "public.list.refused.list_full":
    "Die Liste ist voll. Für einen neuen Titel bitte zuerst einen entfernen.",
  "public.list.refused.other":
    "Die Liste hat sich nicht geändert. Bitte erneut versuchen.",
  "public.report.open": "Einen Fehler in dieser Aufnahme melden",
  "public.report.label": "Was stimmt an dieser Aufnahme nicht?",
  "public.report.send": "Senden",
  "public.report.thanks": "Danke, die Bibliothek ist informiert.",
  "public.report.failed":
    "Die Meldung ist nicht durchgegangen. Bitte erneut versuchen.",
  "origin.label": "Herkunft der Aufnahme",
  "origin.unknown": "Unbekannt",
  "origin.manual": "Von Hand erfasst",
  "origin.record_set": "Datensatzpaket eines Anbieters",
  "origin.file": "Aus der Datei des Buchs gelesen",
  "origin.csv_import": "Import einer Lesehistorie",
  "origin.marc_import": "MARC-Import",
  "origin.opds_import": "Import vom Bibliotheksserver",
  "origin.calibre_import": "Import einer Calibre-Bibliothek",
  "origin.store_import": "Import aus Shop oder Lesegerät",
  "origin.typed_catalogue": "Ein von dieser Bibliothek hinzugefügter Katalog",
  "origin.typed_catalogue_removed":
    "Ein von dieser Bibliothek hinzugefügter und inzwischen entfernter Katalog",
  "origin.modified.label": "Hier geändert",
  "origin.modified.yes": "Ja, seit der Übernahme",
  "origin.modified.no": "Nein",

  // Die Anbieterliste. Katalognamen sind Eigennamen und bleiben unübersetzt.
  "providers.title": "Woher die Buchdaten kommen",
  "providers.hint":
    "Diese Kataloge fragt diese Bibliothek zu einem Buch. Wer ausgeschaltet ist, wird gar nicht gefragt. Die Reihenfolge ist die Reihenfolge der Anfragen; sie entscheidet nicht, welchem Katalog geglaubt wird, wenn zwei sich beim selben Feld widersprechen.",
  "providers.costHint":
    "Die Titelsuche fragt alle eingeschalteten Kataloge gleichzeitig, ein weiterer kostet also nichts, außer er ist der langsamste. Beim Scannen einer ISBN werden die oberen beiden zusammen gefragt und der Rest einzeln, bis einer antwortet.",
  "providers.moveUp": "{name} nach oben schieben",
  "providers.moveDown": "{name} nach unten schieben",
  "providers.moved": "{name} steht jetzt an Position {position} von {total}.",
  "providers.test": "Testen",
  "providers.testLabel": "{name} testen",
  "providers.testing": "Wird getestet",
  "providers.testFailed": "Der Test konnte nicht ausgeführt werden.",
  "providers.disposition.answered":
    "Geantwortet: Der Katalog führt die ISBN {isbn}.",
  "providers.disposition.answered_nothing":
    "Geantwortet, aber ohne Datensatz zur ISBN {isbn}.",
  "providers.disposition.refused":
    "Abgelehnt: Auf die Frage nach der ISBN {isbn} kam eine Fehlermeldung.",
  "providers.disposition.unreachable":
    "Nicht erreichbar: Auf die Frage nach der ISBN {isbn} kam keine Antwort in der Zeit.",
  "providers.fork.bound":
    "Jede Anfrage an diesen Katalog wartet höchstens {timeout} Sekunden.",
  "providers.fork.edited": "Von dieser Bibliothek geändert.",
  "providers.fork.shipped": "Ausgeliefert: {timeout} Sekunden.",
  "providers.fork.noShipped": "Diese Version liefert für ihn keine Grenze aus.",
  "providers.fork.measured":
    "Gemessen: Neun von zehn Abfragen kamen innerhalb von {p90} Sekunden zurück.",
  "providers.fork.notMeasured": "Seine Antwortzeit wurde nicht gemessen.",
  "providers.fork.label":
    "Zeitgrenze für {name} in Sekunden, höchstens {ceiling}",
  "providers.fork.save": "Zeitgrenze setzen",
  "providers.fork.saveLabel": "Zeitgrenze für {name} setzen",
  "providers.fork.revert": "Zurück zur Auslieferung",
  "providers.fork.revertLabel":
    "{name} wieder mit der ausgelieferten Zeitgrenze abfragen",
  "providers.fork.failed": "Die Zeitgrenze konnte nicht geändert werden.",
  "providers.fork.notMeasuredList":
    "Diese Liste ist nicht mehr die ausgelieferte, daher wurden die Hinweise oben zu Reihenfolge und Dauer für sie nicht gemessen.",
  "providers.fork.reset": "Zurück zur gemessenen Voreinstellung",
  "providers.fork.resetConfirm":
    "Zur ausgelieferten Reihenfolge und Auswahl zurückkehren und jede Zeitgrenze verwerfen, die diese Bibliothek gesetzt hat? Ausgewählte Kataloge bleiben, wie sie sind.",
  "providers.history.title": "Änderungen an dieser Konfiguration",
  "providers.history.empty": "Bisher wurde nichts geändert.",
  "providers.history.failed": "Der Verlauf konnte nicht geladen werden.",
  "providers.history.forked":
    "{actor} hat die Zeitgrenze für {name} auf {after} Sekunden gesetzt.",
  "providers.history.fork_edited":
    "{actor} hat die Zeitgrenze für {name} von {before} auf {after} Sekunden geändert.",
  "providers.history.fork_reverted":
    "{actor} hat {name} wieder auf die ausgelieferte Zeitgrenze gesetzt.",
  "providers.history.list_reset":
    "{actor} ist zur gemessenen Voreinstellung der Liste zurückgekehrt.",
  "providers.history.plan_changed":
    "{actor} hat die Reihenfolge oder die Auswahl der Liste geändert.",
  "providers.history.picked": "{actor} hat {name} ausgewählt.",
  "providers.history.dropped": "{actor} hat {name} abgewählt.",
  "providers.history.added": "{actor} hat den Katalog {name} hinzugefügt.",
  "providers.history.removed": "{actor} hat den Katalog {name} entfernt.",
  "providers.history.enabled": "{actor} hat {name} eingeschaltet.",
  "providers.history.disabled": "{actor} hat {name} ausgeschaltet.",
  "providers.history.restored":
    "{actor} hat die Katalogkonfiguration aus einer Sicherung wiederhergestellt.",
  "providers.history.unknown":
    "{actor} hat etwas geändert, das diese Version nicht beschreiben kann.",
  "registry.title": "Weitere Kataloge",
  "registry.hint":
    "Nationalkataloge und Verbundkataloge, die diese Version mitliefert, jeder am angegebenen Datum als antwortend geprüft. Ein ausgewählter Katalog wird zuletzt gefragt: wenn ein Buch über seine ISBN gesucht wird und kein anderer Katalog geantwortet hat.",
  "registry.aged":
    "Diese Liste wurde am {date} geprüft und muss neu geprüft werden; ein Eintrag antwortet womöglich nicht mehr.",
  "registry.evidence": "{country}, {host}. Geprüft am {date}: {answer}",
  "catalogues.added.title": "Per Adresse hinzugefügte Kataloge",
  "catalogues.added.hint":
    "Ein Katalog, den dieses Release nicht mitliefert, über seine Adresse eingetragen. Gefragt wird er nur, wenn ein Buch über seine ISBN nachgeschlagen wird, und nur unter einer öffentlichen Internetadresse.",
  "catalogues.added.empty": "Noch kein Katalog hinzugefügt.",
  "catalogues.added.failed":
    "Die hinzugefügten Kataloge konnten nicht geladen werden.",
  "catalogues.added.summary":
    "{protocol} unter {address}. Hinzugefügt am {date}.",
  "catalogues.added.remove": "Entfernen",
  "catalogues.added.removeLabel": "{name} entfernen",
  "catalogues.added.removeConfirm":
    "{name} entfernen? Der Katalog wird nicht mehr gefragt, seine Einstellungen bleiben im Änderungsverlauf.",
  "catalogues.added.addTitle": "Katalog hinzufügen",
  "catalogues.added.label": "Name",
  "catalogues.added.address": "Adresse",
  "catalogues.added.protocol": "Protokoll",
  "catalogues.added.reader": "Datenformat",
  "catalogues.added.reader.marc_plain": "MARC 21",
  "catalogues.added.reader.marc_gnd": "MARC 21 mit GND-Normdatenverknüpfungen",
  "catalogues.added.reader.dublin_core_bare": "Dublin Core",
  "catalogues.added.reader.unimarc": "UNIMARC",
  "catalogues.added.isbnIndex": "ISBN-Index",
  "catalogues.added.timeout": "Zeitlimit in Sekunden",
  "catalogues.added.lookupRecords": "Gelesene Datensätze aus einer Antwort",
  "catalogues.added.retriesAsIsbn10":
    "Mit der zehnstelligen ISBN erneut fragen, wenn die dreizehnstellige nichts findet",
  "catalogues.added.sruVersion": "SRU-Version",
  "catalogues.added.queryLanguage": "Abfragesprache",
  "catalogues.added.recordSchema": "Datensatzschema",
  "catalogues.added.recordCharset": "Zeichensatz",
  "catalogues.added.add": "Katalog hinzufügen",
  "catalogues.added.adding": "Adresse wird geprüft...",
  "catalogues.added.addFailed": "Der Katalog konnte nicht hinzugefügt werden.",
  "catalogues.added.refused.unparseable":
    "Diese Adresse lässt sich nicht als ein einzelner Host lesen.",
  "catalogues.added.refused.scheme":
    "Eine Katalogadresse beginnt mit http:// oder https://.",
  "catalogues.added.refused.credentials":
    "Eine Katalogadresse enthält weder Benutzernamen noch Passwort.",
  "catalogues.added.refused.query":
    "Eine Katalogadresse enthält weder Abfrage noch Fragment; was gefragt wird, bestimmt der ISBN-Index.",
  "catalogues.added.refused.port":
    "Mit diesem Port verbindet sich der Server nicht. Erlaubt sind 80, 443, 210 sowie 1024 und höher.",
  "catalogues.added.refused.z3950_unmeasured":
    "Per Adresse hinzugefügte Z39.50-Kataloge bietet dieser Build noch nicht an.",
  "catalogues.added.refused.not_public":
    "Dieser Host antwortet unter einer Adresse, mit der sich der Server nicht verbindet. Jede Adresse, unter der er antwortet, muss eine öffentliche Internetadresse sein.",
  "catalogues.added.refused.unresolvable":
    "Für diesen Hostnamen antwortet niemand.",
  "catalogues.added.refused.row":
    "Mit diesen Einstellungen lässt sich kein Katalog fragen. ISBN-Index, SRU-Version und Datensatzschema prüfen.",
  "catalogues.added.refused.other":
    "Der Server hat diese Einstellungen abgelehnt.",
  "providers.name.open_library": "Open Library",
  "providers.name.google_books": "Google Books",
  "providers.name.dnb": "Deutsche Nationalbibliothek",
  "providers.name.k10plus": "K10plus",
  "providers.name.oenb": "Österreichische Nationalbibliothek",
  "providers.name.nlg": "Griechische Nationalbibliothek",
  "providers.name.nkp": "Tschechische Nationalbibliothek",
  "providers.name.bne": "Spanische Nationalbibliothek",
  "providers.name.bna": "Argentinische Nationalbibliothek",
  "providers.name.bnu": "Uruguayische Nationalbibliothek",
  "providers.name.bn_pl": "Polnische Nationalbibliothek",
  "providers.name.libris": "LIBRIS",
  "providers.name.kb_dk": "Dänische Königliche Bibliothek",
  "providers.name.bibsys": "BIBSYS",
  "providers.name.melinda": "Melinda",
  "providers.name.sbn": "Italienischer Nationaler Bibliotheksdienst",
  "providers.name.porbase": "PORBASE",
  "providers.name.oszk": "Ungarische Nationalbibliothek",
  "providers.name.snk": "Slowakische Nationalbibliothek",
  "providers.name.nls": "Schottische Nationalbibliothek",
  "providers.name.nli": "Israelische Nationalbibliothek",
  "providers.name.csic": "Bibliotheksnetz des CSIC",
  "providers.name.bnf": "Französische Nationalbibliothek",
  "providers.name.loc": "Library of Congress",
  "providers.status.needsKey":
    "Braucht einen API-Schlüssel oder Zugangsdaten für den Katalog. Unten hinterlegen, sonst kann dieser Katalog nichts beantworten.",
  "providers.status.switchedOffBelow":
    "Ein Schlüssel ist hinterlegt, dieser Katalog ist aber in seiner eigenen Karte weiter unten ausgeschaltet.",
  "providers.status.searchOnly":
    "Beantwortet nur Titelsuchen, die Position wirkt sich also nicht auf das Scannen aus.",
  "providers.status.lookupOnly":
    "Beantwortet nur Scans, die Position wirkt sich also nicht auf die Titelsuche aus.",
  "providers.status.askedFirst":
    "Wird bei jedem Scan gefragt, zusammen mit den anderen oben in dieser Liste.",
  "providers.status.askedAfter":
    "Wird nur gefragt, wenn die darüber nichts finden.",
  "providers.status.regional":
    "Wird nur gefragt, wenn die darüber nichts finden, und nur bei ISBNs, die mit {groups} beginnen.",
  "providers.status.lookupOnlyRegional":
    "Beantwortet nur Scans, und nur bei ISBNs, die mit {groups} beginnen, die Position wirkt sich also nicht auf die Titelsuche aus.",
  "providers.status.off": "Aus. Dieser Katalog wird nie gefragt.",
  "providers.slow":
    "Zu langsam für eine schnelle Suche. Wird nur gefragt, wenn jemand gründlicher sucht.",
  "providers.slowLegend":
    "Ein als langsam markierter Katalog kann eine Titelsuche nicht innerhalb der Frist beantworten, die die schnelle Suche zulässt. Er bleibt deshalb bei dieser außen vor und wird nur gefragt, wenn jemand danach verlangt. Einen Scan beantwortet er genauso wie die anderen.",
  "providers.how.sru": "SRU {version}",
  "providers.how.z3950": "Z39.50",
  "providers.how.bespoke": "Eigene JSON-Schnittstelle",
  "providers.how.schema": "Datensatzschema: {schema}",
  "providers.how.noSchema": "Kein Datensatzschema angegeben",
  "providers.how.encrypted": "Verschlüsselt",
  "providers.how.unencrypted": "Nicht verschlüsselt",
  "providers.how.apiKey": "Braucht einen API-Schlüssel",
  "providers.how.login": "Braucht eine Anmeldung",
  "providers.how.supplies": "Liefert {schemes}",
  "providers.scheme.ddc": "Dewey",
  "providers.scheme.lcc": "Library of Congress Classification",
  "providers.scheme.gnd": "GND",
  "providers.scheme.lcsh": "Library of Congress Subject Headings",
  "providers.confirm.lastSupplier":
    "Von den Katalogen, die antworten können, liefert nur {name} {schemes}. Bücher, die ab jetzt nachgeschlagen werden, bekommen sie nicht mehr. Trotzdem ausschalten?",
  "providers.confirm.allOff":
    "Danach ist kein Katalog mehr eingeschaltet, der antworten kann. Das Nachschlagen eines Buchs findet dann nichts, und jedes Buch wird von Hand katalogisiert. Trotzdem ausschalten?",
  // ── Highlights: marked on a reading device, imported from KOReader ──────
  "highlights.title": "Markierungen",
  "highlights.private": "Nur für mich sichtbar",
  "highlights.shared": "Geteilt",
  "highlights.share": "Teilen",
  "highlights.unshare": "Nicht mehr teilen",
  "highlights.tooLongToShare": "Zu lang zum Teilen",
  "highlights.deleteConfirm":
    "Diese Markierung löschen? Ein späterer Import bringt sie nicht zurück.",
  "highlights.outcomeLeftDeleted": "Als hier gelöscht ausgelassen: {count}.",
  "highlights.importTitle": "KOReader Markierungen",
  "highlights.importIntro":
    "Gewählt werden die Metadatendateien, die KOReader neben jedem Buch ablegt, etwa metadata.epub.lua im .sdr Ordner des Buchs. Jede wird über den Fingerabdruck, den KOReader speichert, dem Buch zugeordnet, das dieselbe Datei hält. Markierungen kommen privat an und werden auf der Seite des Buchs geteilt. Ein erneuter Lauf aktualisiert geänderte Markierungen und fügt neue hinzu. Eine in KOReader gelöschte Markierung wird hier nicht gelöscht, und eine auf der Seite des Buchs gelöschte bleibt gelöscht.",
  "highlights.importChoose": "Metadatendateien wählen",
  "highlights.importReading": "Wird gelesen und importiert...",
  "highlights.outcomeImported":
    "Neu: {created}. Aktualisiert: {updated}. Unverändert: {unchanged}.",
  "highlights.outcomeOversized":
    "Ausgelassen, weil zu lang oder mit einem Zeichen, das nicht gespeichert werden kann: {count}.",
  "highlights.outcomeUnmatched":
    "Kein sichtbares Buch hält diese Datei. Erst die Datei auf der Scan Seite hinzufügen, dann erneut importieren.",
  "highlights.outcomeAmbiguous":
    "Mehr als ein Buch hält diese Datei, deshalb wurde nichts importiert.",
  "highlights.outcomeUnreadable": "Keine KOReader Metadatendatei.",
  "highlights.outcomeTooLarge": "Zu groß zum Lesen.",
  "highlights.outcomeNoFingerprint":
    "Die Datei enthält keinen Fingerabdruck des Buchs und kann daher nicht zugeordnet werden.",
  "highlights.outcomeEmpty": "Die Datei enthält keine Markierungen.",
  "highlights.outcomeFailed": "Der Import dieser Datei ist fehlgeschlagen.",
  "harvest.title": "Einen anderen Katalog übernehmen",
  "harvest.explain":
    "Liest die Datensätze eines anderen Bibliothekssystems über OAI-PMH in diesen Katalog. Ein übernommenes Buch gehört niemandem und ist immer öffentlich; seine Schlagwörter kommen unbestätigt an, als Vorschläge.",
  "harvest.switchLabel": "Aus dem Repository unten übernehmen",
  "harvest.switchHint":
    "Ausschalten verhindert die nächste Übernahme. Bereits übernommene Bücher bleiben.",
  "harvest.needsAddress": "Zuerst unten die Adresse des Repositorys eingeben.",
  "harvest.addressLabel": "Adresse des Repositorys",
  "harvest.addressHint":
    "Dies ist die einzige Einstellung, mit der sich der Server mit einer eingetippten Adresse verbindet. Die Adresse darf im eigenen Netz liegen, über http oder https, ohne Benutzernamen, Passwort, Abfrage oder Fragment.",
  "harvest.addressSave": "Adresse speichern",
  "libraryCard.title": "Bibliotheksausweise",
  "libraryCard.explain":
    "Ein Ausweis trägt den Namen der Bibliothek, den Namen der Person und die Ausweisnummer als Strichcode, sonst nichts über die Person. Gedruckt wird er aus dem Register der Benutzer:innen.",
  "libraryCard.validUntil": "Ende der Anmeldung drucken",
  "libraryCard.validUntilHint":
    "Nur auf Ausweisen von Personen, die bis zu einem Datum angemeldet sind. Ein Ausweis wird über eine Verlängerung hinaus behalten, und ein gedrucktes Datum wirkt dann abgelaufen.",
  "patronLifecycle.title": "Lange inaktive Benutzer:innen",
  "patronLifecycle.explain":
    "Wer so viele Monate weder ausgeliehen noch sich angemeldet hat und nicht neu eingeschrieben wurde, wird gesperrt, dann anonymisiert, dann gelöscht. Wer noch etwas ausgeliehen hat oder Gebühren schuldet, selbst oder für ein Kind, für das die Person bürgt, wird übersprungen, bis das erledigt ist.",
  "patronLifecycle.enabled":
    "Lange inaktive Benutzer:innen sperren, anonymisieren und löschen",
  "patronLifecycle.enabledHint":
    "Aus, bis es eingeschaltet wird. Danach löscht der nächste stündliche Lauf alle, die schon über die letzte Stufe hinaus sind.",
  "patronLifecycle.lock": "Sperren nach (Monaten)",
  "patronLifecycle.anonymise": "Anonymisieren nach (Monaten)",
  "patronLifecycle.delete": "Löschen nach (Monaten)",
  "patronLifecycle.save": "Monate speichern",
  "patronLifecycle.confirmCounts":
    "Benutzer:innen, die es in den nächsten Stunden erfasst: {lock} gesperrt, {anonymise} anonymisiert, {delete} gelöscht. Eine Löschung lässt sich nicht rückgängig machen.",
  "patronLifecycle.confirm": "Einschalten",
  "patronLifecycle.confirmMonths": "Bestätigen und Monate speichern",
  "patronLifecycle.lockedOn":
    "Am {date} nach langer Zeit ohne Nutzung gesperrt: die Anmeldung wird abgewiesen.",
  "patronLifecycle.anonymisedOn":
    "Am {date} nach langer Zeit ohne Nutzung anonymisiert; gelöscht wird bei der letzten Stufe.",
  "patronLifecycle.unlock": "Entsperren",
  "patronLifecycle.couldNotUnlock":
    "Die Sperre konnte nicht aufgehoben werden.",
  "libraryAddress.title": "Webadresse der Bibliothek",
  "libraryAddress.explain":
    "Die Adresse, unter der Benutzer:innen diese Bibliothek erreichen, etwa https://bibliothek.example.org. Einladungsmail und Einladungszettel tragen einen Link, der daraus gebaut wird. Bleibt sie leer, tragen sie nur den Code.",
  "libraryAddress.label": "Webadresse",
  "libraryAddress.hint":
    "Eine https-Adresse ohne Benutzername, Passwort, Query oder Fragment.",
  "libraryAddress.save": "Adresse speichern",
  "lcp.title": "Readium LCP",
  "lcp.experimental":
    "Experimentell: nur gegen das Testprofil geprüft. Funktioniert mit einem Readium-LCP-Server; nicht zertifiziert.",
  "lcp.explain":
    "Der eigene License Server und Status Server der Bibliothek, die für jedes verliehene E-Book eine Lizenz ausstellen und verfolgen. LCP bleibt aus, bis jede Einstellung ausgefüllt ist.",
  "lcp.version": "Serverversion",
  "lcp.versionChoose": "Version wählen",
  "lcp.versionV1": "v1: ein License Server neben einem Status Server",
  "lcp.versionV2": "v2: ein Server für beides",
  "lcp.licenseServer": "Adresse des License Servers",
  "lcp.statusServer": "Adresse des Status Servers",
  "lcp.statusServerV2":
    "Ein v2-Server beantwortet Statusabfragen unter seiner eigenen Adresse.",
  "lcp.addressHint":
    "Eine http- oder https-Adresse ohne Benutzername, Query oder Fragment. Die Adresse darf im eigenen Netz liegen. Über http wird das Passwort unverschlüsselt übertragen, daher https verwenden, außer der Server läuft auf diesem Rechner oder in einem vertrauenswürdigen Netz.",
  "lcp.username": "Benutzername",
  "lcp.password": "Passwort",
  "lcp.passwordStored":
    "Ein Passwort ist gespeichert und wird nie angezeigt. Bleibt das Feld leer, wird es behalten.",
  "lcp.passwordNone": "Kein Passwort gespeichert.",
  "lcp.passwordPlaceholder": "Passwort eingeben",
  "lcp.passwordShow": "LCP-Passwort anzeigen",
  "lcp.passwordHide": "LCP-Passwort verbergen",
  "lcp.passwordSave": "Passwort speichern",
  "lcp.passwordRemove": "Gespeichertes Passwort entfernen",
  "lcp.provider": "Provider-URI",
  "lcp.providerHint":
    "Eine absolute URI, die die Bibliothek als Provider nennt, etwa https://bibliothek.example.org.",
  "lcp.save": "LCP-Einstellungen speichern",
  "lcp.configured": "Eingerichtet: jede Einstellung ist ausgefüllt.",
  "lcp.notConfigured":
    "Nicht eingerichtet: LCP bleibt aus, bis jede Einstellung ausgefüllt ist.",
  "lcp.test": "Server testen",
  "lcp.outcome.answered": "Jeder Server hat geantwortet.",
  "lcp.outcome.refused": "Ein Server hat Benutzername oder Passwort abgelehnt.",
  "lcp.outcome.unreachable": "Ein Server war nicht erreichbar.",
  "lcp.outcome.unexpected":
    "Ein Server hat etwas geantwortet, das Endpaper nicht lesen kann.",
  "openathens.title": "OpenAthens",
  "openathens.experimental":
    "Experimentell: nur gegen die Dokumentation von OpenAthens geprüft, nicht gegen ein echtes Konto.",
  "openathens.explain":
    "Lässt Leserinnen und Leser sich mit dem Bibliothekskonto bei den Datenbanken anmelden, die die Bibliothek über OpenAthens lizenziert. In OpenAthens eine API-Verbindung anlegen und diese Rückrufadresse eintragen: {callback}",
  "openathens.privacy":
    "OpenAthens erfährt einen Code, der für die Person steht und bei jeder Anmeldung derselbe ist, und den Namen der Leserkategorie. Nie einen Namen, eine Ausweisnummer oder eine Adresse. Der Code wird mit einem Schlüssel berechnet, der hier bleibt, sodass OpenAthens ihn nicht auf die Person zurückführen kann.",
  "openathens.pseudonymKeyUnreadable":
    "Der Schlüssel, mit dem die Codes der Lesenden berechnet werden, lässt sich hier nicht öffnen, nach einem Umzug ohne den Verschlüsselungsschlüssel. Das Speichern eines API-Schlüssels erzeugt einen neuen, und jede lesende Person kommt dann als neues Konto zu OpenAthens; was Verlage zum bisherigen Konto aufbewahren, geht verloren. Wenn möglich zuerst den Verschlüsselungsschlüssel wiederherstellen.",
  "openathens.connectionUri": "Connection URI",
  "openathens.connectionUriHint":
    "So, wie OpenAthens sie anzeigt: https://login.openathens.net/api/v1/.../local-auth/session.",
  "openathens.connectionId": "Connection ID",
  "openathens.apiKey": "API-Schlüssel",
  "openathens.apiKeyStored":
    "Ein API-Schlüssel ist gespeichert und wird nie angezeigt. Bleibt das Feld leer, wird er behalten.",
  "openathens.apiKeyNone": "Kein API-Schlüssel gespeichert.",
  "openathens.apiKeyPlaceholder": "API-Schlüssel eingeben",
  "openathens.apiKeyShow": "OpenAthens-API-Schlüssel anzeigen",
  "openathens.apiKeyHide": "OpenAthens-API-Schlüssel verbergen",
  "openathens.apiKeySave": "API-Schlüssel speichern",
  "openathens.apiKeyRemove": "Gespeicherten API-Schlüssel entfernen",
  "openathens.save": "OpenAthens-Einstellungen speichern",
  "openathens.configured":
    "Eingerichtet: Leserinnen und Leser können sich über OpenAthens anmelden.",
  "openathens.notConfigured":
    "Nicht eingerichtet: OpenAthens bleibt aus, bis jede Einstellung ausgefüllt ist.",
  "openathensSignIn.title": "Bei OpenAthens anmelden",
  "openathensSignIn.explain":
    "Mit dem Bibliothekskonto anmelden, um die Online-Angebote der Bibliothek zu erreichen.",
  "openathensSignIn.privacy":
    "OpenAthens erfährt einen Code, der für die angemeldete Person steht, und die Leserkategorie, nie den Namen oder die Ausweisnummer.",
  "openathensSignIn.nothing":
    "Hier gibt es nichts anzumelden. Bitte noch einmal bei dem gewünschten Online-Angebot beginnen.",
  "openathensSignIn.sending": "Weiter zu OpenAthens…",
  "openathensSignIn.expired":
    "Der Bibliotheksausweis ist abgelaufen. Die Bibliothek kann ihn verlängern.",
  "openathensSignIn.notOffered":
    "Diese Bibliothek bietet keine Anmeldung über OpenAthens an.",
  "openathensSignIn.notSent":
    "OpenAthens hat die Anmeldung nicht angenommen. Bitte später noch einmal versuchen oder bei der Bibliothek nachfragen.",
  "lcpPassphrase.title": "LCP-Passphrase",
  "lcpPassphrase.hint":
    "Eine Lese-App wie Thorium fragt diese Passphrase für jedes ausgeliehene geschützte E-Book einmal ab und zeigt den Hinweis neben der Frage. Gespeichert wird nur ein Fingerabdruck davon, und wer eine der eigenen Lizenzdateien hat, kann damit Vermutungen prüfen. Darum eine wählen, die nirgends sonst verwendet wird.",
  "lcpPassphrase.passphrase": "Passphrase",
  "lcpPassphrase.hintField": "Hinweis",
  "lcpPassphrase.hintFieldHelp":
    "Wird beim Abfragen gezeigt. Er darf die Passphrase nicht enthalten.",
  "lcpPassphrase.set": "Eine Passphrase ist gesetzt, mit dem Hinweis: {hint}",
  "lcpPassphrase.notSet":
    "Es ist keine Passphrase gesetzt, daher werden den Lese-Apps noch keine geschützten E-Books angeboten.",
  "lcpPassphrase.save": "Passphrase speichern",
  "lcpPassphrase.replace": "Passphrase ersetzen",
  "lcpPassphrase.replaceNote":
    "Eine bereits ausgestellte Lizenz behält die Passphrase, mit der sie ausgestellt wurde.",
  "lcpPassphrase.couldNotSave":
    "Die Passphrase konnte nicht gespeichert werden.",
  "origin.oai_harvest": "OAI-PMH-Abruf",
  "harvestRun.title": "Jetzt übernehmen",
  "harvestRun.explain":
    "Liest das oben genannte Repository und zeigt, was eine Übernahme anlegen und ergänzen würde. Geschrieben wird erst nach der Bestätigung.",
  "harvestRun.setLabel": "Teilmenge (optional)",
  "harvestRun.setHint":
    "Nur diese Teilmenge übernehmen, so geschrieben, wie das Repository sie nennt. Leer lassen für das ganze Repository.",
  "harvestRun.read": "Repository lesen",
  "harvestRun.reading": "Repository wird gelesen...",
  "harvestRun.repository": "Repository: {name}",
  "harvestRun.previewTitle":
    "{seen} Datensätze gelesen, {readable} davon kann diese App speichern.",
  "harvestRun.wouldAdd": "{count} davon sind hier neu und werden angelegt.",
  "harvestRun.deleted":
    "{count} Datensätze sind im Repository als gelöscht markiert. Für sie wird kein Buch entfernt.",
  "harvestRun.headingsPreview":
    "Die unten aufgeführten Datensätze enthalten {count} Schlagwörter und Notationen. Eine Übernahme schreibt keine davon. Vorgeschlagen werden sie an den Büchern, die diese Übernahme aus den Datensätzen anlegt, und an Büchern, die eine frühere Übernahme aus denselben Datensätzen angelegt hat; ein Admin bestätigt oder verwirft sie dort. Ein Buch, das über die ISBN oder über Autor und Titel erkannt wird, bekommt keine Vorschläge.",
  "harvestRun.addedBooks":
    "Die Bücher zeigen, die diese Übernahme angelegt hat",
  "harvestRun.readDublinCore":
    "Als Dublin Core gelesen, weil das Repository kein MARCXML anbietet, das diese App abfragen kann. Dublin Core enthält weniger: keine Schlagwörter oder Notationen, keine Reihe und keine Rollen der genannten Personen. Die angelegten Bücher enthalten also weniger Angaben.",
  "harvestRun.truncatedPreview":
    "Der Lauf hat vor dem Ende des Repositorys angehalten, an einer Grenze oder weil das Repository ausgelastet war, diese Zahlen umfassen also nur einen Teil davon. Ist dies übernommen, kann der nächste Lauf dort weitermachen, wo dieser angehalten hat.",
  "harvestRun.confirm": "{count} Datensätze übernehmen",
  "harvestRun.importing": "Wird übernommen...",
  "harvestRun.resultHeadings":
    "Vorgeschlagene Schlagwörter und Notationen, die an den Büchern darauf warten, dass ein Admin sie bestätigt oder verwirft: {count}.",
  "harvestRun.truncatedResult":
    "Die Übernahme hat vor dem Ende des Repositorys angehalten, an einer Grenze oder weil das Repository ausgelastet war. Was gelesen wurde, bleibt erhalten, und der nächste Lauf kann dort weitermachen, wo dieser angehalten hat.",
  "harvestRun.off":
    "Die Übernahme ist ausgeschaltet, oder es ist keine Adresse eines Repositorys gespeichert. Bitte oben einschalten und die Adresse speichern.",
  "harvestRun.running":
    "Es läuft bereits eine Übernahme. Bitte warten, bis sie abgeschlossen ist, und es dann erneut versuchen.",
  "harvestRun.lostRace":
    "Eine andere Änderung an denselben Büchern kam dieser Übernahme dazwischen, und es wurde nichts übernommen. Bitte erneut übernehmen.",
  "harvestRun.resumable":
    "Die Übernahme vom {date} hat vor dem Ende des Repositorys angehalten, nachdem sie in diesem Lauf {count} Datensätze gelesen hatte. Der nächste Lauf kann dort weitermachen, wo sie angehalten hat.",
  "harvestRun.resumableSet":
    "Die Teilmenge {set} wurde gelesen, und das Weitermachen liest dieselbe Teilmenge.",
  "harvestRun.carryOn": "Dort weitermachen, wo sie angehalten hat",
  "harvestRun.notResumable":
    "Dieser Lauf kann nicht mehr fortgesetzt werden: Das Repository wurde seitdem erneut übernommen, oder der Lauf wurde nicht vorzeitig beendet. Es wurde nichts übernommen.",
  "harvestRun.repositoryChanged":
    "Das gespeicherte Repository ist nicht das, das diese Seite gelesen hat, und es wurde nichts übernommen. Bitte das Repository erneut lesen.",
  // ── The circulation desk ────────────────────────────────────────────────
  "desk.title": "Ausleihtheke",
  "desk.mode.return": "Rückgabe",
  "desk.mode.renew": "Verlängern",
  "desk.mode.checkout": "Ausleihen",
  "desk.mode.lost": "Als verloren melden",
  "desk.mode.use": "Im Haus genutzt",
  "desk.lostTitle": "Die Ausleihe von {code} als verloren melden?",
  "desk.lostExplain":
    "Die Ausleihe dieses Exemplars wird als verloren geschlossen, und das Exemplar fehlt im Regal, bis es gefunden wird. Wo Gebühren gelten, wird die Ausleihe an Benutzer:innen mit dem Ersatz berechnet, den die Bibliothek festlegt; einen anderen Betrag setzen Admins stattdessen in der Ausleihliste oder in der Akte der Benutzer:in.",
  "desk.code": "Zugangsnummer oder ISBN",
  "desk.card": "Ausweisnummer",
  "desk.cardHeld": "Ausweis mit Endung {last}",
  "desk.dueDate": "Rückgabedatum, falls nicht das übliche",
  "desk.bookDrop":
    "Buchrückgabekasten: Rückgaben auf einen früheren Tag datieren",
  "desk.returnedOn": "Zurückgegeben am",
  "desk.bookDropFailed":
    "Der Tag für den Buchrückgabekasten konnte nicht gelesen werden, Rückgaben werden auf heute datiert.",
  "desk.cameraOn": "Kamera verwenden",
  "desk.cameraOff": "Kamera schließen",
  "desk.done": "Erledigt.",
  "desk.found": "Gefunden. Das Exemplar steht wieder im Regal.",
  "desk.used": "Nutzung erfasst. Das Exemplar kommt zurück ins Regal.",
  "desk.refundDue":
    "Darauf ist eine Erstattung aus den Gebühren der Person fällig.",
  "desk.atHardDueDate":
    "Fällig zum festen Rückgabedatum der Kategorie der Person.",
  "desk.held":
    "Das Exemplar zur Abholung zurücklegen: vorgemerkt für {surname}, {initial}.",
  "desk.heldOneName":
    "Das Exemplar zur Abholung zurücklegen: vorgemerkt für {surname}.",
  "desk.heldReadingRoom":
    "Es ist im Lesesaal zu lesen: bei Abholung für den Tag ausgeliehen.",
  "desk.requested":
    "Zur Freigabe an die Admins geschickt. Nach der Freigabe wird das Exemplar zur Abholung zurückgelegt.",
  "desk.choose":
    "Dieser Code passt auf mehrere Exemplare. Bitte das vorliegende auswählen.",
  "desk.pick": "Dieses",
  "desk.in": "Im Regal",
  "desk.reshelving": "Auf dem Weg ins Regal",
  "desk.out": "Ausgeliehen",
  "desk.copyAlert": "Hinweis: {alert}",
  "desk.materials": "Dazu gehört: {materials}",
  "desk.overdue": "Überfällig",
  "desk.failed": "Das hat nicht geklappt. Bitte erneut versuchen.",
  "desk.lendAnyway": "Trotzdem ausleihen",
  "desk.returnAndLend": "Zurückbuchen und jetzt ausleihen",
  "desk.askAnAdmin":
    "Nur ein Admin kann über das Ausleihlimit hinaus ausleihen.",
  "desk.refused.notOut": "Dieses Exemplar ist nicht ausgeliehen.",
  "desk.refused.returnedOn":
    "Eine Rückgabe kann auf heute oder bis zu 7 Tage zurück datiert werden.",
  "desk.refused.bookDropWaiting":
    "Der Tag für den Buchrückgabekasten lädt noch. Das Exemplar gleich noch einmal scannen.",
  "desk.refused.dueDate":
    "Dieses Rückgabedatum ist nicht möglich: Es liegt vor heute oder nach dem festen Rückgabedatum der Kategorie, oder das Exemplar wird für den Tag im Lesesaal verliehen.",
  "desk.refused.loanLimit":
    "Auf diesen Ausweis sind bereits so viele Medien ausgeliehen, wie die Ausleihregel erlaubt.",
  "desk.refused.cardWithdrawn":
    "Dieser Ausweis wurde ersetzt: ihn bitte aufbewahren und nach dem aktuellen fragen.",
  "desk.refused.renewalsExhausted":
    "Diese Ausleihe wurde so oft verlängert, wie die Ausleihregel erlaubt.",
  "desk.refused.tooSoon":
    "Diese Ausleihe kann noch nicht verlängert werden: die Ausleihregel erlaubt eine Verlängerung erst in den letzten Tagen vor der Rückgabe.",
  "desk.refused.readingRoom":
    "Eine Lesesaalausleihe gilt für den Tag und wird nicht verlängert.",
  "desk.refused.claimedReturned":
    "Diese Ausleihe ist als zurückgegeben gemeldet: vor dem Verlängern die Meldung zurücknehmen.",
  "desk.refused.wanted":
    "Jemand wartet auf diesen Titel, deshalb kann diese Ausleihe nicht verlängert werden.",
  "desk.refused.noLoanPeriod":
    "Die Ausleihregel legt keine Leihfrist fest, also gibt es nichts zu verlängern.",
  "desk.refused.notLendable":
    "Dieses Exemplar ist als nicht ausleihbar markiert.",
  "desk.refused.damaged":
    "Dieses Exemplar ist als beschädigt markiert. Bitte ansehen und, wenn es hinaus kann, trotzdem ausleihen.",
  "desk.refused.digitalCopy":
    "Ein digitales Exemplar wird nicht am Tresen ausgeliehen.",
  "desk.refused.reservedAtAStation":
    "Dieses Exemplar gehört zum Präsenzbestand und wird an einer Station nicht ausgeliehen.",
  "desk.refused.restricted":
    "Dieses Exemplar steht in einer Sammlung nur für Admins und wird nicht ausgeliehen.",
  "desk.refused.alreadyOut":
    "Dieses Exemplar ist noch ausgeliehen. Vor einer neuen Ausleihe zuerst zurückbuchen.",
  "desk.refused.heldForAnother":
    "Dieses Exemplar ist für eine andere Person zurückgelegt.",
  "desk.refused.waitedFor":
    "Eine andere Person wartet auf dieses Exemplar. Zurückbuchen, dann wird es für sie zurückgelegt.",
  "desk.refused.alreadyRequested":
    "Für dieses Exemplar wartet bereits eine Anfrage auf Freigabe durch Admins.",
  "desk.refused.approvalAtAStation":
    "Dieses Exemplar wird nur mit Freigabe durch Admins und nicht an einer Station ausgeliehen.",
  "desk.refused.notFound":
    "Kein Exemplar im Bestand trägt diesen Code, oder kein Ausweis hat diese Nummer.",
  "desk.refused.unreadable":
    "Dieser Code ist weder Zugangsnummer noch ISBN noch eine bisherige Nummer, die ein Exemplar tragen kann.",
  "desk.refused.cardHere": "Das ist ein Bibliotheksausweis.",
  "desk.refused.cardFirst": "Zuerst den Ausweis scannen.",
  "desk.refused.notYours":
    "Verlängert werden kann hier nur eine eigene Ausleihe.",
  "desk.refused.renewedJustNow":
    "Diese Ausleihe wurde gerade erst verlängert und daher nicht noch einmal.",
  "desk.refused.feesDue":
    "Auf dieser Karte sind Gebühren bis zur Grenze der Bibliothek offen. Trotzdem ausleihen erst nach Rückfrage.",
  "desk.refused.patronBlocked":
    "Diese Karte ist für Ausleihen gesperrt. Der Grund steht im Datensatz der Person.",
  "desk.fees.due": "Gebühren offen",
  "desk.fees.open": "Gebühren bezahlen",
  "desk.fees.panel": "Zahlung",
  "desk.fees.loading": "Die Rechnung wird geladen.",
  "desk.fees.failed":
    "Die Zahlung konnte nicht angenommen werden. Bitte erneut versuchen.",
  "desk.fees.billFailed":
    "Die Rechnung konnte nicht gelesen werden. Bitte erneut versuchen.",
  "desk.fees.owed": "Offen: {amount}",
  "desk.fees.amount": "Gezahlter Betrag",
  "desk.fees.method": "Zahlungsart",
  "desk.fees.method.cash": "Bar",
  "desk.fees.method.card": "Karte",
  "desk.fees.method.transfer": "Überweisung",
  "desk.fees.method.other": "Sonstige",
  "desk.fees.invalidAmount":
    "Ein Betrag über null, mit nicht mehr Nachkommastellen als die Währung hat.",
  "desk.fees.pay": "Zahlung annehmen",
  "desk.fees.cancel": "Abbrechen",
  "desk.hold.holding": "Die Person aus dem Datensatz bleibt hier bis {time}.",
  "desk.hold.letGo": "Loslassen",
  "desk.hold.ended":
    "Das Halten ist beendet. Bitte im Datensatz der Person einen neuen Code zeigen.",
  "desk.hold.refused":
    "Dieser Code wurde schon benutzt, ist abgelaufen oder existiert nicht. Bitte im Datensatz der Person einen neuen zeigen.",
  "desk.pickups": "Abholungen",
  "desk.pickupsWaiting": "Abholungen: {count} warten",
  "pickups.title": "Abholungen",
  "pickups.backToDesk": "Zurück zur Ausleihtheke",
  "pickups.tab.toFetch": "Zu holen",
  "pickups.tab.onTheCounter": "An der Theke",
  "pickups.tab.toPutBack": "Zurückzustellen",
  "pickups.tab.toFill": "Zu bedienen",
  "pickups.tabCount": "{label} ({count})",
  "pickups.sort.label": "Reihenfolge",
  "pickups.sort.shelf": "Nach Regal",
  "pickups.sort.surname": "Nach Nachname",
  "pickups.empty.toFetch": "Nichts zu holen.",
  "pickups.empty.onTheCounter": "An der Theke wartet nichts.",
  "pickups.empty.toPutBack": "Nichts zurückzustellen.",
  "pickups.empty.toFill": "Nichts zu bedienen.",
  "pickups.fillLoadFailed":
    "Die zu bedienenden Titel konnten nicht geladen werden.",
  "pickups.inLineSince": "In der Warteschlange seit {date}",
  "pickups.loadFailed": "Die Abholungen konnten nicht geladen werden.",
  "pickups.firstOf": "Die ersten {shown} von {total} werden angezeigt.",
  "pickups.actionFailed": "Das hat nicht geklappt. Bitte erneut versuchen.",
  "pickups.beingFetched": "Wird geholt",
  "pickups.noShelf": "Kein Regal erfasst",
  "pickups.accession": "Nr. {accession}",
  "pickups.card": "Ausweis {card}",
  "pickups.cardEnding": "Ausweis endet auf {digits}",
  "pickups.readyUntil": "Abholbereit bis {date}",
  "pickups.requestedOn": "Angefragt am {date}",
  "pickups.verb.fetch": "Holen",
  "pickups.verb.ready": "Bereit",
  "pickups.verb.notFound": "Nicht gefunden",
  "pickups.verb.cancel": "Stornieren",
  "pickups.verb.putBack": "Zurückstellen",
  "pickups.verb.fill": "Bedienen",
  "pickups.passedOn":
    "Nicht gefunden. Ein anderes Exemplar ist da und steht jetzt zum Holen an.",
  "pickups.nothingElseIn": "Nicht gefunden, und kein anderes Exemplar ist da.",
  "pickups.refused.notToFetch":
    "Dieses Exemplar wird schon geholt oder steht nicht mehr zum Holen an.",
  "pickups.refused.notLive": "Diese Abholung ist schon abgeschlossen.",
  "pickups.refused.nothingToPutBack":
    "Für dieses Exemplar ist nichts zurückzustellen.",
  "pickups.refused.nothingIn": "Von diesem Titel ist kein Exemplar mehr da.",
  "print.role.pickupSlip": "Abholzettel",
  "print.role.spineLabel": "Rückenetiketten",
  "print.role.itemLabel": "Exemplaretiketten",
  "print.role.libraryCard": "Bibliotheksausweise",
  "print.role.overdueNotice": "Mahnschreiben",
  "print.queue.title": "Druckwarteschlange",
  "print.queue.loadFailed":
    "Die Druckwarteschlange konnte nicht geladen werden.",
  "print.queue.markFailed":
    "Der Auftrag konnte nicht als gedruckt markiert werden. Bitte erneut versuchen.",
  "print.queue.gone":
    "Dieser Auftrag wartet nicht mehr: Jemand hat ihn zuerst gedruckt, oder es ist nichts mehr darin zu drucken.",
  "print.queue.itemsOne": "Ein Eintrag",
  "print.queue.items": "{count} Einträge",
  "print.queue.queuedAt": "Eingereiht {date}, {time}",
  "print.queue.due": "Wartet auf einen Drucker",
  "print.queue.claimed": "Ein Drucker hat ihn übernommen",
  "print.queue.waiting":
    "Wird zurückgehalten, um mit anderen auf einem Bogen zu drucken",
  "print.queue.strandedOne":
    "Ein Eintrag wartet, kein Drucker online für {role}",
  "print.queue.stranded":
    "{count} Einträge warten, kein Drucker online für {role}",
  "print.queue.markPrinted": "Als gedruckt markieren",
  "print.slip.print": "Abholzettel drucken",
  "print.slip.until": "Bereit bis",
  "print.slip.faceDown":
    "Ein Drucker, der die Blätter mit der Schrift nach unten ablegt, legt das erste zuunterst: Bitte den Stapel vor dem Schneiden umdrehen.",
  "print.slip.printFailed":
    "Die Abholzettel konnten nicht erstellt werden. Bitte erneut versuchen.",
  "print.slip.markPrinted": "Diese Abholzettel als gedruckt markieren",
  "print.slip.markFailed":
    "Die Abholzettel konnten nicht als gedruckt markiert werden. Bitte erneut versuchen.",
  "print.notice.print": "Briefe drucken",
  "print.notice.printFailed":
    "Die Briefe konnten nicht erstellt werden. Bitte erneut versuchen.",
  "print.slip.oldestOnly":
    "Gedruckt werden die ältesten {max} von {total} Zettelaufträgen. Diese als gedruckt markieren, dann für den Rest erneut drucken.",
  "print.slip.format": "Zettelformat",
  "print.slip.layout": "Zettelaufbau",
  "print.slip.automatic": "Für jede abgelegte Abholung einen Zettel einreihen",
  "print.slip.format.a4One": "A4, ein Zettel je Seite",
  "print.slip.format.a4TwoAcross": "A4 einmal quer geschnitten, zwei A5-Zettel",
  "print.slip.format.a4TwoStrips": "A4 einmal längs geschnitten, zwei Streifen",
  "print.slip.format.a4FourStrips": "A4 in vier lange Streifen geschnitten",
  "print.slip.format.a4Four":
    "A4 je einmal längs und quer geschnitten, vier A6-Zettel",
  "print.slip.format.a4Eight": "A4 in acht kurze Streifen geschnitten",
  "print.slip.format.a5TwoStrips": "A5 einmal längs geschnitten, zwei Streifen",
  "print.slip.format.a5Four":
    "A5 je einmal längs und quer geschnitten, vier Streifen",
  "print.slip.format.roll80": "80-mm-Rolle, ein Zettel nach dem anderen",
  "print.slip.format.roll58": "58-mm-Rolle, ein Zettel nach dem anderen",
  "print.slip.layout.tail": "Fuß: die Person unten",
  "print.slip.layout.flag": "Fahne: der Nachname längs am Fuß",
  "print.slip.layout.bothEnds": "Beide Enden: die Person auch oben",
  "print.slip.layout.card": "Karte: das Exemplar links, die Person rechts",
  "print.roles.title": "Druckaufgaben",
  "print.roles.hint":
    "Jede Aufgabe druckt auf ein Papierformat oder einen Etikettenbogen und lässt sich einem Drucker oder mehreren geben; der Drucker, der einen Auftrag zuerst übernimmt, druckt ihn.",
  "print.roles.loadFailed": "Die Druckaufgaben konnten nicht geladen werden.",
  "print.roles.writeFailed": "Diese Aufgabe konnte nicht geändert werden.",
  "print.roles.cardHint":
    "Bibliotheksausweise werden nur an einer Station gedruckt, die als Admin handelt.",
  "print.roles.nothingWaiting": "Nichts wartet.",
  "print.roles.waiting": "Wartend: {count}.",
  "print.roles.waitingNoneOnline": "Wartend: {count}, kein Drucker online.",
  "print.roles.layout": "{role} drucken auf",
  "print.roles.layoutNone": "Noch nicht gewählt",
  "print.automatic.title": "Drucken ohne Nachfrage",
  "print.automatic.labels":
    "Etiketten einreihen, wenn ein Exemplar eine Nummer erhält",
  "print.automatic.labelsHint":
    "Ein Rückenetikett und ein Exemplaretikett kommen in die Warteschlange, wenn ein Exemplar seine Zugangsnummer erhält.",
  "print.automatic.card":
    "Einen Ausweis einreihen, wenn eine Ausweisnummer vergeben wird",
  "print.automatic.cardHint":
    "Ein Ausweis kommt in die Warteschlange, wenn eine Person eine neue Ausweisnummer erhält, bei der Anmeldung oder als Ersatz.",
  "print.automatic.notices":
    "Ein Mahnschreiben einreihen, wenn eine Person keine E-Mail-Adresse hat",
  "print.automatic.noticesHint":
    "Wen die Mahnung nicht per E-Mail erreicht, erhält stattdessen einen Brief für ein Fensterkuvert in der Warteschlange, den ein Admin druckt. Nur solange die E-Mail an Benutzer:innen eingeschaltet ist, und nur mit einer Postanschrift im Eintrag.",
  "print.roles.layOutFirst":
    "Bitte erst wählen, worauf diese Aufgabe druckt, dann einen Drucker.",
  "print.roles.holder": "{printer} an {station}",
  "print.roles.offline": "Offline",
  "print.roles.letGoFor": "{role} von {printer} nehmen",
  "print.roles.noPrinter":
    "Kein Drucker an einer verbundenen Station ist damit bestückt. Drucker werden am Gerät angelegt.",
  "print.roles.holderPick": "Ein Drucker für {role}",
  "print.roles.give": "Aufgabe geben",
  "print.roles.refused.wrongKind":
    "Abholzettel werden in einem Zettelformat angelegt, alle anderen Aufgaben auf einem Etikettenbogen.",
  "print.roles.refused.layoutNotOffered":
    "Dieses Zettelformat nimmt diesen Aufbau nicht: Ein Streifen nimmt Fuß, Fahne oder Beide Enden, ein breiterer Zettel nimmt Karte.",
  "print.roles.refused.holdersDiffer":
    "Ein Drucker mit dieser Aufgabe ist anders bestückt. Bitte ihn erst umrüsten oder entfernen.",
  "print.roles.refused.stockMismatch":
    "Dieser Drucker ist mit etwas anderem bestückt, als diese Aufgabe druckt.",
  "print.roles.timing.when": "{role} gehen an den Drucker",
  "print.roles.timing.atOnce": "Sofort",
  "print.roles.timing.batched": "Gesammelt",
  "print.roles.timing.atOnceWastes":
    "Sofort druckt einen auf einen Bogen mit {count} Plätzen, der Rest des Bogens geht verloren.",
  "print.roles.timing.sheets": "Bogen je Sammlung",
  "print.roles.timing.waitOpen": "Minuten warten, solange geöffnet",
  "print.roles.timing.waitClosed": "Stunden warten, solange geschlossen",
  "print.roles.timing.save": "Zeitplan für {role} speichern",
  "scanModes.label": "Was ein Scan hier bewirkt",
  "scanModes.acquire": "Erwerben",
  "scanModes.circulate": "Ausleihtheke",
  "scanModes.maintain": "Pflegen",
  "scanModes.hint.acquire": "Ein Scan nimmt ein Buch in den Katalog auf.",
  "scanModes.hint.circulate": "Ein Scan verleiht und nimmt zurück.",
  "scanModes.hint.maintain": "Ein Scan öffnet den Datensatz.",
  "scanModes.stocktake": "Inventur",
  "scanModes.hint.stocktake": "Ein Scan prüft, was in einem Regal steht.",
  "stocktake.title": "Inventur",
  "stocktake.location": "Zu prüfendes Regal",
  "stocktake.chooseLocation": "Regal wählen",
  "stocktake.locations": "Standorte",
  "stocktake.collections": "Sammlungen",
  "stocktake.unnamedCollection": "Sammlung (nicht mehr angezeigt)",
  "stocktake.collectionNamed": "{name} (Sammlung)",
  "stocktake.markedReserved": "{name} (nicht ausleihbar)",
  "stocktake.markedRestricted": "{name} (nur für Admins)",
  "stocktake.markedBoth": "{name} (nicht ausleihbar, nur für Admins)",
  "stocktake.noLocations":
    "Noch kein Exemplar hat ein Regal oder eine Sammlung, also gibt es nichts zu prüfen.",
  "stocktake.start": "Prüfung beginnen",
  "stocktake.startFailed":
    "Die Inventur konnte nicht begonnen werden. Bitte erneut versuchen.",
  "stocktake.carryOn": "Prüfung fortsetzen",
  "stocktake.openEntry": "{location}, begonnen am {date}",
  "stocktake.checking": "Prüfung von {location}",
  "stocktake.checked": "{location}, geprüft am {date}",
  "stocktake.loadFailed": "Die Inventur konnte nicht geladen werden.",
  "stocktake.scanned": "Gescannt: {count}",
  "stocktake.waiting": "Noch nicht gesendet: {count}",
  "stocktake.sendFailed":
    "Die letzten Scans konnten nicht gesendet werden. Dieses Gerät behält sie, bis es gelingt.",
  "stocktake.refused.closed":
    "Diese Prüfung wurde auf einem anderen Gerät abgeschlossen. Nicht erfasste Scans: {count}.",
  "stocktake.refused.full":
    "Diese Prüfung fasst keine weiteren Scans. Nicht erfasste Scans: {count}. Bitte abschließen und den Rest des Regals in einer neuen Prüfung prüfen.",
  "stocktake.refused.gone":
    "Diese Prüfung gibt es nicht mehr. Nicht erfasste Scans: {count}.",
  "stocktake.refused.refused":
    "Der Server hat diese Scans abgelehnt. Nicht erfasste Scans: {count}.",
  "stocktake.sendAgain": "Erneut senden",
  "stocktake.close": "Abschließen und Ergebnis behalten",
  "stocktake.closeFailed":
    "Die Inventur konnte nicht abgeschlossen werden. Bitte erneut versuchen.",
  "stocktake.another": "Ein anderes Regal prüfen",
  "stocktake.list.missing": "Fehlt: hier erwartet und nicht gesehen",
  "stocktake.list.onLoan": "Nicht gesehen und ausgeliehen",
  "stocktake.list.unexpected": "Hier gesehen, aber anderswo eingestellt",
  "stocktake.list.seenWhileOut":
    "Hier gesehen, aber als ausgeliehen verzeichnet: eine nie erfasste Rückgabe",
  "stocktake.list.unknown": "Codes, die kein Exemplar dieses Katalogs trägt",
  "stocktake.none": "Keine.",
  "stocktake.shelvedAt": "Eingestellt in {location}",
  "stocktake.noShelf": "Kein Regal verzeichnet",
  "stocktake.fileHere": "Hier einstellen",
  "stocktake.fileWhich":
    "Exemplare ankreuzen, die in {location} eingestellt werden",
  "stocktake.fileWhichCollection":
    "Exemplare ankreuzen, die in die Sammlung {name} eingestellt werden",
  "stocktake.fileTicked": "Angekreuzte hier einstellen ({count})",
  "stocktake.matchedByIsbn":
    "Nur über die ISBN erkannt: Das kann ein anderes Exemplar dieses Titels sein.",
  "stocktake.foundBySearch": "Über die Suche gefunden",
  "stocktake.markedLost": "Als verloren markiert",
  "stocktake.foundAgain": "Wieder im Regal",
  "stocktake.returnNow.action": "Jetzt zurücknehmen",
  "stocktake.returnNow.done": "Zurückgenommen",
  "stocktake.returnNow.held":
    "Zurückgenommen und für eine Vormerkung zurückgelegt: bitte zu den Abholungen bringen",
  "stocktake.returnNow.byIsbn":
    "Über die ISBN zugeordnet, bitte das Etikett prüfen",
  "stocktake.returnNow.failed": "Die Rückgabe wurde nicht erfasst.",
  "stocktake.search.title": "Ein Exemplar ohne Code finden",
  "stocktake.search.label":
    "Ein Exemplar ohne Code: Titel, Autor, ISBN oder Inhalt",
  "stocktake.search.submit": "Suchen",
  "stocktake.search.failed":
    "Die Suche ist fehlgeschlagen. Bitte erneut versuchen.",
  "stocktake.search.none": "Kein eigenes Exemplar passt.",
  "stocktake.search.number": "Nummer {number}",
  "stocktake.search.unnumbered": "Noch ohne Nummer: die Auswahl vergibt eine",
  "stocktake.search.oldNumber": "Alte Nummer {number}",
  "stocktake.search.choose": "Auswählen",
  "stocktake.search.ticked": "Als hier gesehen abgehakt",
  "stocktake.search.tickFailed":
    "Dieses Exemplar konnte nicht abgehakt werden. Bitte erneut versuchen.",
  "stocktake.fileFailed":
    "Diese konnten hier nicht eingestellt werden. Bitte erneut versuchen.",
  "scan.labelInAcquisition":
    "Das ist ein Etikett: Dieses Exemplar ist schon im Katalog und wird nicht erneut nachgeschlagen.",
  "scan.openInMaintenance": "In der Pflege öffnen",
  "maintain.title": "Pflege",
  "maintain.tab.correct": "Korrigieren",
  "maintain.open": "Datensatz öffnen",
  "maintain.notFound": "Nicht in diesem Katalog.",
  "maintain.lookUpInstead": "Diese ISBN nachschlagen, um sie aufzunehmen",
  "maintain.choose":
    "Dieser Code passt auf mehrere Exemplare. Bitte das zu korrigierende auswählen.",
  "maintain.failed":
    "Der Datensatz konnte nicht geöffnet werden. Bitte erneut versuchen.",
  "maintain.reports.title": "Meldungen von Benutzer:innen",
  "maintain.reports.done": "Erledigt",
  "maintain.reports.failed": "Die Meldungen konnten nicht geladen werden.",
  "maintain.reports.doneFailed":
    "Die Meldung konnte nicht als erledigt markiert werden. Bitte erneut versuchen.",
  "maintain.suggestions.title": "Anschaffungsvorschläge",
  "maintain.suggestions.failed": "Die Vorschläge konnten nicht geladen werden.",
  "maintain.suggestions.decideFailed":
    "Über den Vorschlag konnte nicht entschieden werden. Bitte erneut versuchen.",
  "maintain.suggestions.accept": "Annehmen",
  "maintain.suggestions.order": "Bestellt",
  "maintain.suggestions.decline": "Ablehnen",
  "maintain.suggestions.accepted": "Angenommen",
  "maintain.backToScanning": "Zurück zum Scannen",
  "maintain.thisCopy": "Dieses Exemplar",
  "maintain.markDamaged": "Als beschädigt markieren",
  "maintain.markWithdrawn": "Aussondern",
  "maintain.reinstate": "Wieder ins Regal stellen",
  "maintain.returnFirst":
    "Dieses Exemplar ist verliehen. Bitte erst zurückbuchen, dann aussondern.",
  "maintain.refused.onLoan":
    "Dieses Exemplar ist verliehen und wurde nicht ausgesondert. Bitte erst zurückbuchen.",
  "maintain.refused.withdrawn":
    "Dieses Exemplar ist ausgesondert und wird nicht verliehen. Bitte erst wieder ins Regal stellen.",
  "settings.circulation.title": "Ausleihtheke",
  "settings.circulation.period":
    "Leihfrist in Tagen (leer für kein Fälligkeitsdatum)",
  "settings.circulation.renewals": "Erlaubte Verlängerungen",
  "settings.circulation.renewWait":
    "Verlängerung frühestens so viele Tage vor der Rückgabe (leer für jederzeit)",
  "settings.circulation.hardDue":
    "Festes Rückgabedatum: Theke und Verlängerungen kürzen ein Rückgabedatum auf den letzten Öffnungstag an oder vor diesem Datum (leer für keines)",
  "settings.circulation.autoRenews":
    "Ausleihen am Tag vor der Rückgabe automatisch verlängern, wo nichts dagegen spricht",
  "settings.circulation.hardDuePassed":
    "Dieses Datum ist vorbei: Es kürzt keine neue Ausleihe, und eine bis dahin fällige Ausleihe wird nicht weiter verlängert.",
  "settings.circulation.limit": "Ausleihen pro Person (leer für unbegrenzt)",
  "settings.circulation.requestLimit":
    "Offene Anfragen pro Person (leer für unbegrenzt)",
  "settings.circulation.overdueBlock":
    "Überfällige Ausleihen, ab denen eine Person nichts mehr ausleihen kann (leer für keine Sperre)",
  "settings.circulation.suspendRate":
    "Tage Ausleihsperre für jeden Tag, den eine Ausleihe zu spät zurückkommt (leer für Mahngebühren)",
  "settings.circulation.suspendCap":
    "Höchstens so viele Tage Sperre für eine verspätete Rückgabe (nötig mit den Tagen oben)",
  "settings.circulation.suspendsInstead":
    "Eine verspätete Rückgabe unter diesen Bedingungen sperrt das Ausleihen und kostet keine Mahngebühr.",
  "settings.circulation.saveRule": "Ausleihregel speichern",
  "settings.circulation.keptForever":
    "Zurückgegebene Ausleihen werden unbegrenzt aufbewahrt.",
  "settings.circulation.keptFor":
    "Zurückgegebene Ausleihen werden {days} Tage aufbewahrt.",
  "settings.circulation.keptForOne":
    "Zurückgegebene Ausleihen werden 1 Tag aufbewahrt.",
  "settings.circulation.byDefault": "Das ist die Voreinstellung dieses Modus.",
  "settings.circulation.notYetConfirmed":
    "Gelöscht wird erst, wenn hier ein Zeitraum übernommen wurde.",
  "settings.circulation.notScheduled":
    "Die stündliche Erinnerung an überfällige Bücher ist auf diesem Server aus, daher löscht nichts sie nach Zeitplan. Gelöscht werden können sie unten von Hand oder über einen geplanten Auftrag.",
  "settings.circulation.keepForever": "Alle zurückgegebenen Ausleihen behalten",
  "settings.circulation.days":
    "Tage, die eine zurückgegebene Ausleihe aufbewahrt wird",
  "settings.circulation.saveRetention": "Aufbewahrungsfrist speichern",
  "settings.circulation.confirmCount":
    "Zurückgegebene Ausleihen, die dieser Zeitraum löscht: {count}. Das lässt sich nicht rückgängig machen.",
  "settings.circulation.confirm": "Diesen Zeitraum übernehmen",
  "settings.circulation.failed":
    "Die Einstellungen der Ausleihtheke konnten nicht gespeichert werden.",
  "settings.circulation.pruneNow": "Abgelaufene Ausleihen jetzt löschen",
  "settings.circulation.pruned": "Gelöschte zurückgegebene Ausleihen: {count}",
  "settings.loanTerms.title": "Ausleihbedingungen je Kategorie",
  "settings.loanTerms.explain":
    "Eine Kategorie leiht nach der Ausleihregel der Ausleihtheke aus, solange sie keine eigenen Bedingungen hat. Eigene Bedingungen beginnen als Kopie dieser Regel; spätere Änderungen der Regel lassen sie unverändert.",
  "settings.loanTerms.none":
    "Noch keine Kategorien. Kategorien werden unter Bibliothek im Bereich Gebühren angelegt.",
  "settings.loanTerms.members": "Kategorie für Mitglieder und Admins",
  "settings.loanTerms.own": "Eigene Bedingungen",
  "settings.loanTerms.default": "Standardbedingungen",
  "settings.loanTerms.optIn": "Eigene Bedingungen festlegen",
  "settings.loanTerms.edit": "Bedingungen ändern",
  "settings.loanTerms.save": "Bedingungen speichern",
  "settings.loanTerms.clear": "Auf Standardbedingungen zurücksetzen",
  "settings.loanTerms.categoryGone":
    "Diese Kategorie gibt es nicht mehr. Nach dem Neuladen der Seite erscheint die aktuelle Liste.",
  "settings.loanTerms.unreadable":
    "Jedes Feld nimmt eine ganze Zahl, die Verlängerungen ab 0 und die übrigen ab 1.",
  "settings.loanTerms.changedMeanwhile":
    "Diese Bedingungen wurden inzwischen geändert und neu gelesen. Bitte prüfen und erneut speichern.",
  "settings.shelfTerms.title": "Ausleihbedingungen je Sammlung",
  "settings.shelfTerms.order":
    "Eine Ausleihe folgt den ersten festgelegten Bedingungen in dieser Reihenfolge: Kategorie der ausleihenden Person in der Sammlung des Exemplars, Sammlung für alle Ausleihenden, Kategorie der ausleihenden Person, Standard. Eine Sammlung legt nur Leihfrist und Verlängerungen fest; die Grenzen bleiben bei der Kategorie.",
  "settings.shelfTerms.none":
    "Noch keine Sammlungen. Jedes Exemplar wird nach der Kategorie oder dem Standard verliehen.",
  "settings.shelfTerms.key": "{collection}, {who}",
  "settings.shelfTerms.days": "{days} Tage, Verlängerungen: {renewals}",
  "settings.shelfTerms.oneDay": "1 Tag, Verlängerungen: {renewals}",
  "settings.shelfTerms.noDueDate":
    "Ohne Rückgabedatum, Verlängerungen: {renewals}",
  "settings.shelfTerms.fallsBack": "Aus {source}: {terms}",
  "settings.shelfTerms.collection": "Sammlung",
  "settings.shelfTerms.everyBorrower": "Alle Ausleihenden",
  "settings.shelfTerms.unreadable":
    "Diese Bedingungen konnten nicht gelesen werden. Die Sammlung wurde vielleicht entfernt; bitte die Seite neu laden.",
  "settings.shelfTerms.from.builtIn": "den eingebauten Bedingungen",
  "settings.shelfTerms.from.default": "den Standardbedingungen",
  "settings.shelfTerms.from.category": "den Bedingungen von {category}",
  "settings.shelfTerms.from.collection": "den Bedingungen von {collection}",
  "settings.shelfTerms.clear": "Eigene Bedingungen entfernen",
  "settings.circulationStatistics.title": "Ausleihstatistik",
  "settings.circulationStatistics.intro":
    "Was Ausleihen hinterlassen, wenn die Aufbewahrungsfrist oder ein endgültiges Löschen sie entfernt: Zahlen je Monat und Exemplar, ohne Entleiher und ohne Tag. Eine Ausleihe wird erst gezählt, wenn sie gelöscht ist, daher sind die letzten Jahre unvollständig; Ausleihen privater Exemplare werden nicht gezählt.",
  "settings.circulationStatistics.empty":
    "Noch nichts gezählt. Eine Ausleihe wird gezählt, wenn die Aufbewahrungsfrist oder ein endgültiges Löschen sie entfernt.",
  "settings.circulationStatistics.year": "Jahr",
  "settings.circulationStatistics.byMonth": "Nach Monat",
  "settings.circulationStatistics.byItem": "Meistgeliehene Exemplare",
  "settings.circulationStatistics.month": "Monat",
  "settings.circulationStatistics.item": "Exemplar",
  "settings.circulationStatistics.issued": "Ausleihen",
  "settings.circulationStatistics.renewed": "Verlängerungen",
  "settings.circulationStatistics.returnedLate": "Verspätet zurück",
  "settings.circulationStatistics.untitledItem":
    "Ein unbenanntes Exemplar (#{id})",
  "settings.circulationStatistics.failed":
    "Die Ausleihstatistik konnte nicht geladen werden.",
  "staffLog.title": "Protokoll der Mitarbeiteraktionen",
  "staffLog.intro":
    "Wer den Datensatz einer Benutzer:in angelegt oder geändert oder das Konto geschlossen hat, wer eine Ausleihe zurückgenommen, verlängert oder deren Rückgabedatum geändert hat und wer eine Einstellung geändert hat, und wann, zwölf Monate lang aufbewahrt. Benutzer:innen und Ausleihen werden mit der Nummer genannt. Bei einem Namen, einer Kontaktangabe, einer Ausweisnummer und den eigenen Feldern der Bibliothek steht nur, dass sie geändert wurden, nie der Wert; die Werte einer Einstellung stehen nur bei der allgemeinen Ausleihregel und der Aufbewahrungsfrist. Gebühren stehen im Gebührenprotokoll.",
  "staffLog.empty": "In den letzten zwölf Monaten nichts protokolliert.",
  "staffLog.failed":
    "Das Protokoll der Mitarbeiteraktionen konnte nicht geladen werden.",
  "staffLog.newer": "Neuere",
  "staffLog.older": "Ältere",
  "staffLog.dueDateEdited":
    "{by} hat das Rückgabedatum der Ausleihe {loan} von {before} auf {after} geändert.",
  "staffLog.patronEdited":
    "{by} hat {field} der Benutzer:in {patron} von {before} auf {after} geändert.",
  "staffLog.patronEditedWithheld":
    "{by} hat {field} der Benutzer:in {patron} geändert. Der Wert wird nicht aufbewahrt.",
  "staffLog.patronErased": "{by} hat die Benutzer:in {patron} gelöscht.",
  "staffLog.patronCreated": "{by} hat die Benutzer:in {patron} angemeldet.",
  "staffLog.accountClosed":
    "{by} hat das Konto der Benutzer:in {patron} geschlossen.",
  "staffLog.loanReturned": "{by} hat die Ausleihe {loan} zurückgenommen.",
  "staffLog.loanRenewed":
    "{by} hat die Ausleihe {loan} verlängert, das Rückgabedatum von {before} auf {after}.",
  "staffLog.settingChanged":
    "{by} hat die Einstellung {field} von {before} auf {after} geändert.",
  "staffLog.settingNamed":
    "{by} hat die Einstellung {field} geändert. Der Wert wird nicht aufbewahrt.",
  "staffLog.settingsRequest": "{by} hat Einstellungen geändert mit {field}.",
  "staffLog.unknown":
    "{by} hat etwas getan, das diese Version nicht anzeigen kann.",
  "staffLog.removedAccount": "Ein entferntes Konto",
  "staffLog.nothing": "nichts",
  "staffLog.on": "an",
  "staffLog.off": "aus",
  "staffLog.forEver": "für immer",
  // ── First run: household or library ─────────────────────────────────────
  "firstRun.title": "Diese Installation einrichten",
  "firstRun.intro":
    "Einmal festlegen, wie diese Installation genutzt wird. Jede Wahl lässt sich später in den Einstellungen ändern.",
  "firstRun.household": "Haushalt",
  "firstRun.householdHint":
    "Die Bücher eines Zuhauses, geteilt mit Familie und Freunden.",
  "firstRun.library": "Bibliothek",
  "firstRun.libraryHint":
    "Eine Sammlung, für Lesende katalogisiert und an Ausweisinhaber verliehen.",
  "firstRun.kindTitle": "Welche Art von Bibliothek?",
  "firstRun.kind.public": "Öffentliche Bibliothek",
  "firstRun.kind.publicHint": "Der Katalog ist für alle online.",
  "firstRun.kind.school": "Schule oder Einrichtung",
  "firstRun.kind.schoolHint":
    "Verleiht an die eigenen Mitglieder, und der Katalog bleibt intern.",
  "firstRun.kind.archive": "Archiv",
  "firstRun.kind.archiveHint": "Ein Lesesaal: nichts wird verliehen.",
  "firstRun.kind.private": "Privatsammlung",
  "firstRun.kind.privateHint":
    "Verleiht an wenige vertraute Personen, ohne Onlinekatalog.",
  "firstRun.optionsTitle": "Optionen",
  "firstRun.optionsHint":
    "Von der Art der Bibliothek vorbelegt. Jede lässt sich vor dem Abschluss ändern, und später auf der eigenen Seite.",
  "firstRun.option.public_catalogue_enabled": "Katalog online",
  "firstRun.option.public_catalogue_enabledHint":
    "Der Katalog ist ohne Konto durchsuchbar.",
  "firstRun.option.public_availability_enabled":
    "Im Regal oder verliehen anzeigen",
  "firstRun.option.public_availability_enabledHint":
    "Der Onlinekatalog zeigt, ob ein Exemplar da ist.",
  "firstRun.option.public_catalogue_indexing_enabled": "Suchmaschinen erlauben",
  "firstRun.option.public_catalogue_indexing_enabledHint":
    "Eine einmal von einer Suchmaschine erfasste Seite lässt sich nicht zurückholen.",
  "firstRun.option.overdue_patron_mail_enabled":
    "Ausweisinhaber per Mail erinnern",
  "firstRun.option.overdue_patron_mail_enabledHint":
    "Wer eine überfällige Ausleihe hat, bekommt eine Erinnerung.",
  "firstRun.publishTitle": "Katalog online stellen?",
  "firstRun.publishBody":
    "Dann lässt sich der Katalog dieser Bibliothek von überall im Internet durchsuchen.",
  "firstRun.publishConfirm": "Online stellen",
  "firstRun.householdTitle": "Als Haushalt betreiben?",
  "firstRun.householdBody":
    "Der Onlinekatalog geht vom Netz, und Ausweisinhaber können sich nicht mehr anmelden. Nichts wird gelöscht; ein Wechsel zurück stellt alles wieder her.",
  "firstRun.householdConfirm": "Als Haushalt betreiben",
  "firstRun.failed": "Die Auswahl konnte nicht gespeichert werden.",
  "settings.runSetup": "Einrichtung erneut ausführen",
  "patronValidation.title": "Prüfung von Ausweisen für EZproxy",
  "patronValidation.explain":
    "Ein Proxy wie EZproxy kann fragen, ob Ausweisnummer oder Benutzername und Passwort einer Person gültig sind, und erfährt nur Ja oder Nein. Ein abgelaufener Ausweis ergibt Nein. Jeder EZproxy-Server, der fragt, ist ein Aufrufer mit eigenem Geheimnis.",
  "patronValidation.switch": "Prüfungen von EZproxy beantworten",
  "patronValidation.switchHint":
    "Antwortet nur über HTTPS und nur, solange Konten für Lesende angeboten werden. Ausgeschaltet antwortet die Prüfadresse, als gäbe es sie nicht.",
  "patronValidation.sip2Switch": "Anfragen über SIP2 beantworten",
  "patronValidation.sip2SwitchHint":
    "Antwortet nur auf dem SIP2-Port, den der Betrieb des Servers einrichtet, und nur, solange Konten für Lesende angeboten werden. Ausgeschaltet wird jede Anmeldung über SIP2 abgelehnt. Anbieter melden sich als einer der Aufrufer unten an.",
  "patronValidation.none":
    "Noch kein Aufrufer: Bis einer hinzugefügt ist, wird jede Prüfung abgelehnt.",
  "patronValidation.added": "hinzugefügt am {date}",
  "patronValidation.lastAsked": "zuletzt gefragt am {date}",
  "patronValidation.neverAsked": "noch nie gefragt",
  "patronValidation.remove": "Zugang entziehen",
  "patronValidation.removeLabel": "{name} den Zugang entziehen",
  "patronValidation.removeConfirm":
    "{name} den Zugang entziehen? Das Geheimnis funktioniert sofort nicht mehr.",
  "patronValidation.nameLabel": "Name des neuen Aufrufers",
  "patronValidation.addButton": "Aufrufer hinzufügen",
  "patronValidation.shownOnce":
    "Das Geheimnis für {name} wird nur dieses eine Mal angezeigt und muss jetzt kopiert werden. Ein verlorenes Geheimnis lässt sich nicht wiederherstellen: Den Aufrufer entziehen und einen neuen hinzufügen.",
  "patronValidation.secret": "Geheimnis",
  "patronValidation.userTxt": "Zeile für user.txt",
  "patronValidation.keepIp":
    "ip=^i gehört in die Zeile: Ohne die Adresse der Person kann jemand, der sich auf der Anmeldeseite vertippt, die ganze Minute des Aufrufers aufbrauchen.",
  "patronValidation.nameTaken":
    "Ein anderer Aufrufer hat diesen Namen bereits.",
  "patronValidation.tooMany":
    "Es gibt bereits so viele Aufrufer wie erlaubt. Um einen hinzuzufügen, muss einer entzogen werden.",
  "patronValidation.couldNotLoad":
    "Die Einstellungen zur Prüfung von Ausweisen konnten nicht geladen werden.",
  "patronValidation.couldNotSave":
    "Die Einstellungen zur Prüfung von Ausweisen konnten nicht geändert werden.",
  "fees.title": "Mahngebühren",
  "fees.explain":
    "Gebühren für verspätet zurückgegebene Bücher, nach den hier festgelegten Regeln. Eine Ausleihe behält die Regel, unter der sie ausgeliehen oder zuletzt verlängert wurde.",
  "fees.inForce": "Mahngebühren werden berechnet.",
  "fees.notInForce": "Es werden keine Mahngebühren berechnet.",
  "fees.enabled": "Mahngebühren berechnen",
  "fees.enabledHint":
    "Dafür braucht es eine Währung und die Zeitzone der Bibliothek, die mit Name und Öffnungszeiten gespeichert wird. Eine Ausleihe, die beim Einschalten schon läuft, kostet nichts, bis sie verlängert wird.",
  "fees.currency": "Währung",
  "fees.currencyHint":
    "Ein dreibuchstabiger Code nach ISO 4217, etwa EUR. Er lässt sich nicht ändern, solange eine Regel oder die Ausleihgrenze einen Betrag trägt.",
  "fees.blockAt": "Ausleihgrenze in {currency}",
  "fees.blockAtHint":
    "Offene Gebühren ab diesem Betrag halten eine Ausleihe an der Theke an, bis jemand sie bestätigt. Leer für keine Grenze.",
  "fees.blockAtNeedsCurrency":
    "Zuerst eine Währung speichern: Die Ausleihgrenze und die Gebühren für verlorene Exemplare sind Beträge in dieser Währung.",
  "fees.lost.title": "Verlorene Exemplare",
  "fees.lost.replacement": "Standardersatz in {currency}",
  "fees.lost.replacementHint":
    "Berechnet für ein verlorenes Exemplar ohne Kaufpreis in dieser Währung. Leer berechnet nichts.",
  "fees.lost.processing": "Bearbeitungsgebühr in {currency}",
  "fees.lost.processingHint":
    "Berechnet zu jedem Ersatz und nie erstattet. Leer für keine.",
  "fees.lost.after":
    "Als verloren erklären nach so vielen Tagen Überfälligkeit",
  "fees.lost.afterHint":
    "Eine Ausleihe an Benutzer:innen, die so viele Tage überfällig ist, wird als verloren erklärt und wie oben berechnet. Leer für nie.",
  "fees.lost.unreadableDays":
    "Erlaubt ist eine ganze Zahl von Tagen von 1 bis {max}, oder ein leeres Feld.",
  "fees.unreadableAmount":
    "Dieser Betrag ist nicht lesbar. Erlaubt sind Ziffern, {separator} vor den Nachkommastellen und nicht mehr Nachkommastellen, als die Währung hat.",
  "fees.refused.settings":
    "Diese Einstellungen wurden abgelehnt. Bitte Währungscode und Grenze prüfen; Gebühren lassen sich nur mit Währung einschalten, und erst wenn die Zeitzone der Bibliothek mit Name und Öffnungszeiten gespeichert ist.",
  "fees.refused.currencyInUse":
    "Regeln, die Ausleihgrenze oder die Gebühren für ein verlorenes Exemplar tragen Beträge in der jetzigen Währung. Vor dem Wechsel müssen sie entfernt werden; um die Grenze zu löschen, zuerst die gespeicherte Währung wieder eintragen.",
  "fees.categories.title": "Kategorien für Benutzer:innen",
  "fees.categories.explain":
    "Eine Kategorie bestimmt, nach welchen Regeln jemand Gebühren zahlt, etwa Kinder oder Personal. Benutzer:innen sehen die Bedingungen, nie den Namen der Kategorie.",
  "fees.categories.none":
    "Noch keine Kategorien. Alle Benutzer:innen zahlen nach den Regeln für alle.",
  "fees.categories.patronsNone": "keine Benutzer:innen",
  "fees.categories.patronsOne": "1 Benutzer:in",
  "fees.categories.patrons": "{count} Benutzer:innen",
  "fees.categories.newLabel": "Neue Kategorie",
  "fees.categories.add": "Hinzufügen",
  "fees.categories.rename": "Umbenennen",
  "fees.categories.renameLabel": "Neuer Name für {name}",
  "fees.categories.retire": "Stilllegen",
  "fees.categories.retireConfirm":
    "{name} stilllegen? Die Regeln der Kategorie gelten dann nicht mehr, und sie kann niemandem mehr gegeben werden.",
  "fees.categories.inUseOne":
    "1 Benutzer:in ist in dieser Kategorie und muss zuerst in eine andere. Es wurde nichts geändert.",
  "fees.categories.inUse":
    "{count} Benutzer:innen sind in dieser Kategorie und müssen zuerst in eine andere. Es wurde nichts geändert.",
  "fees.categories.nameTaken":
    "Eine andere Kategorie trägt diesen Namen schon.",
  "fees.categories.retired": "Diese Kategorie ist stillgelegt.",
  "fees.categories.refused":
    "Dieser Name wurde abgelehnt. Erlaubt sind 1 bis 40 Zeichen.",
  "fees.categories.loanTerms":
    "Ausleihbedingungen je Kategorie stehen unter Ausleihe.",
  "fees.categories.forMembers":
    "Mitglieder und Admins leihen unter dieser Kategorie aus. Zuerst unter Ausleihe eine andere für sie festlegen; nichts wurde geändert.",
  "fees.rules.title": "Regeln",
  "fees.rules.explain":
    "Jede Zelle ist die Regel für eine Kategorie, die aus einer Sammlung leiht. Eine Zelle ohne eigene Regel wird wie die nächste berechnet: zuerst die der Kategorie, dann die der Sammlung, dann die Regel für alle Benutzer:innen.",
  "fees.rules.needsCurrency": "Vor der ersten Regel eine Währung speichern.",
  "fees.rules.everyPatron": "Alle Benutzer:innen",
  "fees.rules.everyCollection": "Alle Sammlungen",
  "fees.rules.key": "{patrons}, {collection}",
  "fees.rules.free": "Gebührenfrei",
  "fees.rules.nothing": "Keine Gebühr",
  "fees.rules.fallsThrough": "Wie {key}",
  "fees.rules.perDay": "{amount} pro Tag",
  "fees.rules.perWeek": "{amount} pro Woche",
  "fees.rules.graceOne": "erster Tag frei",
  "fees.rules.grace": "erste {count} Tage frei",
  "fees.rules.cap": "höchstens {amount}",
  "fees.rules.skipClosed": "Schließtage zählen nicht",
  "fees.rules.amount": "Betrag in {currency}",
  "fees.rules.per": "Berechnet",
  "fees.rules.day": "pro Verzugstag",
  "fees.rules.week": "pro angefangener Verzugswoche",
  "fees.rules.graceDays": "Freie Verzugstage",
  "fees.rules.capLabel": "Höchstens pro Ausleihe, in {currency}",
  "fees.rules.capNone": "Keine Obergrenze",
  "fees.rules.skipClosedDays":
    "Tage, an denen die Bibliothek geschlossen ist, nicht zählen",
  "fees.rules.freeOrRemove":
    "Gebührenfrei machen beendet die Suche bei dieser Zelle, sodass sie gebührenfrei ist, auch wo die nächste Regel etwas berechnet. Entfernen nimmt die Regel der Zelle weg, sodass sie wie die nächste berechnet wird.",
  "fees.rules.save": "Regel speichern",
  "fees.rules.makeFree": "Gebührenfrei machen",
  "fees.rules.remove": "Entfernen",
  "fees.rules.unreadable.amount":
    "Der Betrag ist nicht lesbar. Erlaubt sind Ziffern, {separator} vor den Nachkommastellen und nicht mehr Nachkommastellen, als die Währung hat.",
  "fees.rules.unreadable.grace":
    "Freie Verzugstage sind eine ganze Zahl von 0 bis 30.",
  "fees.rules.unreadable.cap":
    "Die Obergrenze ist nicht lesbar. Erlaubt sind Ziffern, {separator} vor den Nachkommastellen und nicht mehr Nachkommastellen, als die Währung hat.",
  "fees.rules.refused":
    "Diese Regel wurde abgelehnt: Ein Betrag, die Obergrenze oder die freien Tage liegen außerhalb dessen, was eine Regel tragen kann.",
  "fees.history.title": "Frühere Regeln",
  "fees.history.none": "Noch keine Regel wurde ersetzt oder entfernt.",
  "fees.history.row": "{key}: {terms}. Gültig vom {from} bis {to}.",
  "fees.history.goneCategory": "Eine nicht mehr geführte Kategorie",
  "fees.history.goneCollection": "Eine nicht mehr geführte Sammlung",

  "holds.queue.title": "Warteschlange für diesen Titel",
  "holds.queue.couldNotLoad": "Die Warteschlange konnte nicht geladen werden.",
  "holds.queue.couldNotCancel":
    "Die Vormerkung konnte nicht aufgehoben werden.",
  "holds.queue.entry": "{position}. {name}, {card}",
  "holds.queue.placed": "seit {date}",
  "holds.queue.cancel": "Vormerkung aufheben",
  "holds.queue.confirmCancel": "Vormerkung endgültig aufheben",
  "holds.place.title": "Vormerken",
  "holds.place.search": "Titel zum Vormerken suchen",
  "holds.place.searchPlaceholder": "Titel, Autor, ISBN oder Inhalt",
  "holds.place.couldNotFind": "Der Katalog konnte nicht durchsucht werden.",
  "holds.place.noMatch": "Kein Exemplar passt.",
  "holds.place.place": "Vormerken",
  "holds.place.anyway": "Trotzdem vormerken",
  "holds.place.couldNotPlace": "Die Vormerkung ist fehlgeschlagen.",
  "holds.place.queued":
    "In der Warteschlange für diesen Titel: Platz {position}.",
  "holds.place.queuedNoPlace": "In der Warteschlange für diesen Titel.",
  "holds.place.putAside":
    "Ein Exemplar war da und wird stattdessen zur Abholung zurückgelegt.",
  "holds.place.putAsideReadingRoom":
    "Ein Exemplar war da und wird stattdessen zur Abholung zurückgelegt, zum Lesen im Lesesaal.",
  "holds.refused.notHoldable":
    "Kein Exemplar dieses Titels ist ausleihbar, deshalb kann er nicht vorgemerkt werden.",
  "holds.refused.alreadyHasIt":
    "Diese Person hat schon ein Exemplar dieses Titels ausgeliehen oder zurückgelegt.",
  "holds.refused.alreadyWaiting":
    "Diese Person steht schon in der Warteschlange dieses Titels.",
  "holds.refused.patronBlocked":
    "Diese Person ist für Ausleihen gesperrt. Der Grund steht im Datensatz.",
  "holds.refused.requestLimit":
    "Diese Person hat so viele offene Anfragen, wie die Ausleihregel erlaubt.",
  "holds.refused.lostRace":
    "Eine andere Anfrage hat diesen Titel inzwischen geändert. Bitte erneut versuchen.",
  "holds.refused.notWaiting":
    "Diese Vormerkung wartet nicht mehr: bedient, aufgehoben oder abgelaufen.",
  "settings.mail.title": "Nachrichten",
  "settings.mail.summary":
    "Der Wortlaut jeder Mail und Meldung, die der Server versendet, in den Worten der Bibliothek.",
  "mailTexts.intro":
    "Jede Nachricht des Servers besteht aus Sätzen. Jeder davon lässt sich in die Worte der Bibliothek fassen; wo keiner gespeichert ist, geht der mitgelieferte Text hinaus.",
  "mailTexts.inForce": "{language}, in Gebrauch",
  "mailTexts.group.patrons": "Benutzer:innen",
  "mailTexts.group.security": "Konten und Sicherheit",
  "mailTexts.group.staff": "Personal",
  "mailTexts.group.shared": "Gemeinsame Wörter",
  "mailTexts.badge.shipped": "Mitgelieferter Text",
  "mailTexts.badge.library": "Wortlaut der Bibliothek",
  "mailTexts.badge.changed": "Mitgelieferter Text geändert",
  "mailTexts.badge.notInUse": "Nicht in Gebrauch",
  "mailTexts.channel.mail": "Mail",
  "mailTexts.channel.telegram": "Telegram",
  "mailTexts.channel.webhook": "Webhook",
  "mailTexts.webhookDigest":
    "Die Webhook-Übersicht trägt Daten und keine Sätze, daher wird hier nichts davon bearbeitet.",
  "mailTexts.sharedSummary":
    "Grüße, Daten und andere Wörter, die mehrere Nachrichten lesen",
  "mailTexts.edit": "Bearbeiten",
  "mailTexts.editFor": "{message} bearbeiten",
  "mailTexts.backToList": "Zurück zu allen Nachrichten",
  "mailTexts.readsShared":
    "Diese Nachricht liest auch die gemeinsamen Wörter, etwa den Gruß und das Datum.",
  "mailTexts.openShared": "Gemeinsame Wörter bearbeiten",
  "mailTexts.sharedHint":
    "Diese Wörter stehen in jeder Nachricht, die sie liest. Die Vorschau jeder Nachricht zeigt sie an ihrer Stelle.",
  "mailTexts.save": "Speichern",
  "mailTexts.resetMessage":
    "Mitgelieferten Text für die ganze Nachricht verwenden",
  "mailTexts.resetConfirm":
    "Für jeden Satz von {message} den mitgelieferten Text verwenden? Der Wortlaut der Bibliothek in dieser Sprache wird gelöscht.",
  "mailTexts.resetKeyConfirm":
    "Für {field} in {message} den mitgelieferten Text verwenden? Der Wortlaut der Bibliothek dafür wird gelöscht.",
  "mailTexts.resetKey": "Mitgelieferten Text verwenden",
  "mailTexts.writtenBy": "Geschrieben von {name}",
  "mailTexts.notInUseNotice":
    "Nicht in Gebrauch: Eine neue Version hat geändert, was dieser Satz nennen muss. Bis er angepasst ist, geht der mitgelieferte Text hinaus.",
  "mailTexts.changedNotice":
    "Der mitgelieferte Text hat sich geändert, seit die Bibliothek ihren eigenen geschrieben hat. Der Wortlaut der Bibliothek geht weiter hinaus.",
  "mailTexts.shippedThen": "Mitgeliefert, als die Bibliothek ihren schrieb",
  "mailTexts.shippedNow": "Jetzt mitgeliefert",
  "mailTexts.keepMine": "Eigenen behalten",
  "mailTexts.useNew": "Neuen Text verwenden",
  "mailTexts.preview": "Vorschau",
  "mailTexts.previewRefused":
    "Die Vorschau wartet, bis jeder Satz oben versendet werden kann.",
  "mailTexts.previewFailed": "Die Vorschau konnte nicht geschrieben werden.",
  "mailTexts.insert": "{name} einfügen",
  "mailTexts.required": "Jeder ist nötig: Er hält die Mail brauchbar.",
  "mailTexts.shipped": "Mitgeliefert:",
  "mailTexts.shippedBlank": "nichts",
  "mailTexts.form.one": "{label}, für eines",
  "mailTexts.form.other": "{label}, für mehrere",
  "mailTexts.role.subject": "Betreff",
  "mailTexts.role.greeting": "Gruß",
  "mailTexts.role.greetingUnnamed": "Gruß ohne Namen",
  "mailTexts.role.intro": "Einleitung",
  "mailTexts.role.entry": "Zeile je Buch",
  "mailTexts.role.entryReadingRoom": "Zeile je Buch, im Lesesaal entliehen",
  "mailTexts.role.ask": "Abschließende Bitte",
  "mailTexts.role.fee": "Gebühr",
  "mailTexts.role.closing": "Schlussabsatz",
  "mailTexts.role.body": "Text",
  "mailTexts.role.bodyNamed": "Text mit Namen der zahlenden Person",
  "mailTexts.role.record": "Wo es vermerkt ist",
  "mailTexts.role.text": "Text",
  "mailTexts.role.whereLink": "Wo, mit Link",
  "mailTexts.role.whereNoLink": "Wo, ohne Link",
  "mailTexts.role.ends": "Wann der Link endet",
  "mailTexts.role.endsInAnHour": "Code endet binnen einer Stunde",
  "mailTexts.role.endsOn": "Code endet an einem Datum",
  "mailTexts.role.more": "Ausgelassene Bücher",
  "mailTexts.role.noName": "Entleiher:in ohne Namen",
  "mailTexts.role.untitled": "Buch ohne Titel",
  "mailTexts.role.days": "Tage überfällig",
  "mailTexts.role.inbox": "Zahlen der Theke",
  "mailTexts.role.long": "Datum",
  "mailTexts.role.short": "Uhrzeit",
  "mailTexts.role.month": "Monat {number}",
  "mailTexts.message.patronOverdue": "Überfällige Bücher",
  "mailTexts.message.ready": "Zur Abholung bereit",
  "mailTexts.message.lapsing": "Bald abholen",
  "mailTexts.message.dueSoon": "Bald zurückzugeben",
  "mailTexts.message.autoRenewal": "Automatisch verlängerte Ausleihen",
  "mailTexts.message.expiry": "Anmeldung läuft bald ab",
  "mailTexts.message.fileLoan": "Link zur Dateiausleihe",
  "mailTexts.message.paidForYou": "Zahlung durch eine andere Person",
  "mailTexts.message.verify": "Adressprüfung",
  "mailTexts.message.invite": "Einladung zum Konto",
  "mailTexts.message.reset": "Passwort zurücksetzen",
  "mailTexts.message.passwordChanged": "Passwort geändert",
  "mailTexts.message.overdueDigest": "Übersicht überfälliger Bücher",
  "mailTexts.message.deskCounts": "Zahlen der Theke",
  "mailTexts.message.patronSignIn":
    "Gescheiterte Anmeldungen von Benutzer:innen",
  "mailTexts.message.patronResets": "Passwortrücksetzungen an ihrer Grenze",
  "mailTexts.message.printOutage": "Druckaufträge ohne Drucker online",
  "mailTexts.refusal.brace":
    "Eine geschweifte Klammer ist ohne Gegenstück. Zwei in Folge schreiben eine.",
  "mailTexts.refusal.unknownPlaceholder":
    "Der Satz nennt einen Platzhalter, den er nicht nimmt.",
  "mailTexts.refusal.missingPlaceholder":
    "Dem Satz fehlt ein Platzhalter, den er braucht.",
  "mailTexts.refusal.repeatedPlaceholder":
    "Der Satz nennt einen Platzhalter zweimal, den der Server mit einem seiner eigenen Texte füllt; einmal genügt.",
  "mailTexts.refusal.fieldAccess":
    "Ein Platzhalter steht mit Punkt oder eckiger Klammer, das kann keine Nachricht füllen.",
  "mailTexts.refusal.formatSpec":
    "Ein Platzhalter trägt einen Doppelpunkt oder ein Ausrufezeichen, das kann keine Nachricht füllen.",
  "mailTexts.refusal.empty": "Der Satz ist leer.",
  "mailTexts.refusal.control":
    "Der Satz enthält ein Zeichen, das keine Nachricht tragen kann; ein Betreff nimmt keinen Zeilenumbruch.",
  "mailTexts.refusal.tooLong":
    "Der Satz ist zu lang: 200 Zeichen für einen Betreff, sonst 2.000.",
  "mailTexts.refusal.other": "Dieser Satz kann so nicht versendet werden.",
  "book.vendorRecord":
    "Dieser Datensatz gehört dem Anbieter: Er kam mit einem Datensatzpaket, und die nächste Lieferung des Anbieters überschreibt jede Änderung hier. Leser erreichen das E-Book über seine Links.",
  "public.online.badge": "Online",
  "public.online.read": "Online lesen",
  "recordSets.title": "Datensatzpakete von Anbietern",
  "recordSets.linkHint":
    "E-Book-Pakete, die ein Anbieter als MARC-Datensätze liefert, jedes als ein Paket geladen, veröffentlicht und zurückgezogen.",
  "recordSets.libraryModeOnly":
    "Datensatzpakete gehören zum Bibliotheksmodus. Erst im Bibliotheksmodus lassen sich die Datensätze eines Anbieters laden.",
  "recordSets.couldNotLoad":
    "Die Datensatzpakete konnten nicht geladen werden.",
  "recordSets.homeTitle": "Startseite",
  "recordSets.homeLabel": "E-Books der Pakete auf der Startseite zeigen",
  "recordSets.homeHint":
    "Ausgeschaltet lässt die ungefilterte Liste der Startseite sie weg. Der Besitzfilter „Lizenziertes E-Book“ zeigt sie immer.",
  "recordSets.empty": "Noch keine Datensatzpakete.",
  "recordSets.createTitle": "Neues Datensatzpaket",
  "recordSets.name": "Name",
  "recordSets.vendor": "Anbieter",
  "recordSets.create": "Paket anlegen",
  "recordSets.counts": "Im Bestand: {books}. Zurückgezogen: {withdrawn}.",
  "recordSets.showBooks": "Lizenzierte E-Books zeigen",
  "recordSets.published": "Im öffentlichen Katalog",
  "recordSets.publishedHint":
    "Leser finden diese E-Books samt Links und dem Hinweis unten im veröffentlichten Katalog.",
  "recordSets.sru": "Über SRU",
  "recordSets.oai": "Über OAI",
  "recordSets.doorsHint":
    "SRU und OAI sind nur offen, solange das Paket im öffentlichen Katalog steht.",
  "recordSets.note": "Öffentlicher Hinweis",
  "recordSets.noteHint":
    "Steht bei jedem Datensatz des Pakets, etwa wer die E-Books lesen darf.",
  "recordSets.loadTitle": "Datensätze laden",
  "recordSets.kind": "Was die Datei enthält",
  "recordSets.kind.full":
    "Das ganze Paket: Ein Datensatz, der in der Datei fehlt, wird zurückgezogen",
  "recordSets.kind.delta":
    "Änderungen: neue und geänderte Datensätze sowie als gelöscht markierte",
  "recordSets.kind.deletes":
    "Löschungen: Jeder aufgeführte Datensatz wird zurückgezogen",
  "recordSets.pickFile": "MARC-Datei wählen",
  "recordSets.reading": "Datei wird gelesen...",
  "recordSets.folderFile": "Oder eine Datei im Paketordner",
  "recordSets.folderNone": "Datei wählen",
  "recordSets.preview":
    "Datensätze: {total}. Neu: {add}. Zu aktualisieren: {update}. Zurückzuziehen: {withdraw}. Abgelehnt: {refused}.",
  "recordSets.load": "Laden",
  "recordSets.loading": "Wird geladen...",
  "recordSets.progress": "Übernommene Datensätze: {done} von {total}.",
  "recordSets.progressUncounted": "Übernommene Datensätze: {done}.",
  "recordSets.unfinished":
    "Das Laden von {file} hat nach Datensatz {position} angehalten.",
  "recordSets.resume": "Weiterladen",
  "recordSets.lastLoad":
    "Zuletzt geladen, {file}. Neu: {added}. Aktualisiert: {updated}. Zurückgezogen: {withdrawn}. Abgelehnt: {refused}.",
  "recordSets.withdraw": "Alle E-Books zurückziehen",
  "recordSets.withdrawConfirm":
    "Alle E-Books von {name} kommen in den Papierkorb und verlassen den Katalog. Dieselben Datensätze erneut geladen holen sie zurück.",
  "recordSets.withdrawn": "Zurückgezogene E-Books: {count}.",
  "recordSets.purge": "Zurückgezogene E-Books endgültig löschen",
  "recordSets.purgeConfirm":
    "Die zurückgezogenen E-Books von {name} werden endgültig gelöscht. Das lässt sich nicht rückgängig machen.",
  "recordSets.purged": "Endgültig gelöschte E-Books: {count}.",
  "recordSets.delete": "Paket löschen",
  "recordSets.deleteConfirm": "{name} und sein Ladeverlauf werden gelöscht.",
};
