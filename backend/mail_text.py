"""The words of every message the server writes to a person, in each language the app speaks.

A mail, a Telegram message and a page to the admins are written in the instance's
`default_locale`, the default language an admin picks in Settings. A member's own
language never reaches here: one household digest has many readers, and a patron
has no setting of their own. A key one language lacks is written in English, so a
sentence added to `ENGLISH` alone still sends.

**The backend's own catalogue rather than `frontend/src/i18n/`**, because the image
ships the frontend built and the server has no `en.ts` to read at run time, and
because no string here is shown in the browser. The rules the frontend's catalogues
keep are kept here too, by `tests/test_mail_text.py`: both languages carry the same
keys and the same placeholders, no string uses a dash as punctuation, and German
addresses nobody.

Every value is a `str.format` template. `say` raises `KeyError` for a placeholder
it was not given, so a message cannot leave with one unfilled; a value is passed
as a field and never formatted itself, so a book titled `{count}` stays a title.

An admin may put the library's own wording in place of a shipped sentence. `say`
reads it from the `Voice` a sender builds once per send, and `refusal` is the one
rule such a text meets. `MESSAGES` and `SHARED` place every key on exactly one card
of the admin's screen, refused at import otherwise.
"""

import dataclasses
import logging
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Set
from datetime import date, datetime
from enum import StrEnum
from string import Formatter
from types import MappingProxyType
from typing import Final, Literal, NewType, TypedDict, Unpack, get_args, get_type_hints

from sqlalchemy import select
from sqlalchemy.orm import Session

import logs
import settings_store
from enums import Locale, SettingKey
from models import MailTextOverride
from money import exponent

logger = logging.getLogger("endpaper.mail_text")

ENGLISH: Final[Mapping[str, str]] = {
    "date.long": "{day} {month} {year}",
    "time.short": "{hour}:{minute} UTC",
    "month.1": "January",
    "month.2": "February",
    "month.3": "March",
    "month.4": "April",
    "month.5": "May",
    "month.6": "June",
    "month.7": "July",
    "month.8": "August",
    "month.9": "September",
    "month.10": "October",
    "month.11": "November",
    "month.12": "December",
    "overdue.subject.one": "{count} overdue book",
    "overdue.subject.other": "{count} overdue books",
    "overdue.days.one": "{count} day",
    "overdue.days.other": "{count} days",
    "overdue.untitled": "Untitled",
    "overdue.noName": "no name sent",
    "overdue.entry": "{title}: {borrower}, {days} overdue",
    "overdue.entryReadingRoom": "{title}: {borrower}, {days} overdue, Reading room",
    "overdue.more": "and {count} more.",
    "overdue.inbox": "At the desk: {to_fetch} to fetch, {to_fill} to fill.",
    "desk.subject": "{to_fetch} to fetch, {to_fill} to fill",
    "patron.greeting": "Hello {name},",
    "patron.greetingUnnamed": "Hello,",
    "patron.intro.one": "The library's records show this book you borrowed as overdue:",
    "patron.intro.other": "The library's records show these books you borrowed as overdue:",
    "patron.entry": "{title}: due {due}, {days} overdue",
    "patron.ask.one": "Please bring it back, or ask the library for more time.",
    "patron.ask.other": "Please bring them back, or ask the library for more time.",
    "patron.fee": "A fee of {amount} has built up so far.",
    "patron.closing": "",
    "ready.subject.one": "{count} book is ready to collect",
    "ready.subject.other": "{count} books are ready to collect",
    "ready.intro.one": "The library has put this book aside for you to collect:",
    "ready.intro.other": "The library has put these books aside for you to collect:",
    "ready.entry": "{title}: collect by {until}",
    "ready.ask.one": "Please collect it at the desk. After that day it goes back on the shelf.",
    "ready.ask.other": "Please collect them at the desk. After the day named, each goes back on the shelf.",
    "ready.closing": "",
    "lapsing.subject.one": "{count} book waiting for you goes back on the shelf soon",
    "lapsing.subject.other": "{count} books waiting for you go back on the shelf soon",
    "lapsing.intro.one": "A reminder: this book put aside for you has not been collected yet:",
    "lapsing.intro.other": "A reminder: these books put aside for you have not been collected yet:",
    "lapsing.ask.one": "Please collect it at the desk by that day, or it goes back on the shelf.",
    "lapsing.ask.other": "Please collect them at the desk by the day named, or each goes back on the shelf.",
    "lapsing.closing": "",
    "dueSoon.subject.one": "{count} book is due back soon",
    "dueSoon.subject.other": "{count} books are due back soon",
    "dueSoon.intro.one": "A reminder: this book you borrowed is due back soon:",
    "dueSoon.intro.other": "A reminder: these books you borrowed are due back soon:",
    "dueSoon.entry": "{title}: due {due}",
    "dueSoon.ask.one": "Please bring it back by then, or ask the library for more time.",
    "dueSoon.ask.other": "Please bring them back by then, or ask the library for more time.",
    "dueSoon.closing": "",
    "expiry.subject": "Your library registration ends soon",
    "expiry.intro": "Your registration with the library ends on {date}.",
    "expiry.ask": "To renew it, please ask at the desk.",
    "expiry.closing": "",
    "autoRenewal.subject.one": "Renewal of {count} book you borrowed",
    "autoRenewal.subject.other": "Renewal of {count} books you borrowed",
    "autoRenewal.intro.one": "The library renewed this book you borrowed before it falls due, or tried to:",
    "autoRenewal.intro.other": (
        "The library renewed these books you borrowed before they fall due, or tried to:"
    ),
    "autoRenewal.renewed": "{title}: renewed, now due {due}",
    "autoRenewal.wanted": "{title}: not renewed, as someone is waiting for it; due {due}",
    "autoRenewal.exhausted": "{title}: not renewed, as it was renewed as often as allowed; due {due}",
    "autoRenewal.hardDue": "{title}: not renewed, as the loan period ends; due {due}",
    "autoRenewal.blocked": "{title}: not renewed, please see the desk; due {due}",
    "autoRenewal.expired": "{title}: not renewed, as the library registration has ended; due {due}",
    "autoRenewal.locked": (
        "{title}: not renewed, as the library account is locked, please see the desk; due {due}"
    ),
    "autoRenewal.refused": "{title}: not renewed; due {due}",
    "autoRenewal.ask.one": "Please bring the book not renewed back by its date.",
    "autoRenewal.ask.other": "Please bring back each book not renewed by its date.",
    "autoRenewal.closing": "",
    "verify.subject": "Confirm your address",
    "verify.body": (
        "Someone asked to confirm this address for the account {username}.\n\n"
        "Your confirmation code is: {code}\n\n"
        "Enter it on the sign in screen. It stops working in {hours} hours.\n\n"
        "If this was not you, nothing has happened and you can ignore this."
    ),
    "invite.subject": "Your library account",
    "invite.body": (
        "The library has invited you to an account of your own, where you choose "
        "a username and a password.\n\n"
        "Your invite code is: {code}\n\n"
        "{where}\n\n"
        "The code stops working {ends}. If you did not expect this, you can ignore it."
    ),
    "invite.whereLink": (
        "Open this link to choose them:\n{link}\n\nOr type the code on the library's join page."
    ),
    "invite.whereNoLink": ("Type the code on the library's join page, which the library can point you to."),
    "reset.subject": "Your library password",
    "reset.body": (
        "A new password was asked for on your library account, {username}.\n\n"
        "Your reset code is: {code}\n\n"
        "{where}\n\n"
        "The code stops working {ends}. If you did not expect this, you can ignore it."
    ),
    "reset.whereLink": (
        "Open this link to choose a new one:\n{link}\n\n"
        "Or type the code on the library's password reset page."
    ),
    "reset.whereNoLink": (
        "Type the code on the library's password reset page, which the library can point you to."
    ),
    "code.endsInAnHour": "in an hour",
    "code.endsOn": "on {date}",
    "fileLoan.subject": "Your file loan",
    "fileLoan.body": (
        "You borrowed {title} until {until}.\n\n"
        "Sign in and open the book to download it:\n{link}\n\n"
        "The download works {downloads} times, until {ends}. "
        "The file carries a mark naming this loan, never your name."
    ),
    "fileLoan.ends": "{date}, {time}",
    "fileLoan.closing": "",
    "passwordChanged.subject": "Your library password was changed",
    "passwordChanged.body": (
        "The password of your library account, {username}, was just changed.\n\n"
        "If that was you, there is nothing to do. If it was not, ask at the library's desk "
        "for a reset straight away."
    ),
    "emailCode.subject": "Confirm your new email address",
    "emailCode.body": (
        "You asked the library to send its mail to this address from now on.\n\n"
        "Your code is: {code}\n\n"
        "Type it on your page at the library's website. It stops working {ends}. "
        "Until then your old address stays on your record. If you did not ask for this, "
        "you can ignore it."
    ),
    "emailChanged.subject": "Your email address at the library was changed",
    "emailChanged.body": (
        "The email address on your library record was changed to another one on {date} at "
        "{time}, with a code sent to the new address. The library mails this address no more.\n\n"
        "This mail never names the new address. If you did not make the change, tell the "
        "library's desk straight away."
    ),
    "emailChanged.closing": "",
    "contactChanged.subject": "Your contact details at the library were changed",
    "contactChanged.body": (
        "These contact details on your library record were changed on {date} at {time}:\n"
        "{fields}\n\n"
        "This mail names what changed and never the new details. If you did not make or ask "
        "for the change, tell the library's desk."
    ),
    "contactChanged.email": "email address",
    "contactChanged.phone": "phone number",
    "contactChanged.address": "postal address",
    "contactChanged.closing": "",
    "page.patronSignIn.subject": "Patron sign in: many failures",
    "page.patronSignIn.text": (
        "At least {page_after} patron sign ins, codes and proxy checks failed within an hour. "
        "Somebody may be trying common passwords over many names. Each name rests after "
        "{rest_after} wrong guesses and is held after {hold_after}."
    ),
    "page.patronResets.subject": "Patron password resets: the hour's ceiling",
    "page.patronResets.text": (
        "The forgotten password form sent {ceiling} reset mails within an hour, "
        "the most it sends; no more go until the hour is out. "
        "Somebody may be asking for resets over many names."
    ),
    "lecternRequest.subject": "A request made with your library card",
    "lecternRequest.filed": (
        "{title} was asked for with your library card at a Lectern in the library. "
        "The library will tell you when it is ready to collect."
    ),
    "lecternRequest.queued": (
        "{title} was asked for with your library card at a Lectern in the library. "
        "Every copy is out, so you are now in its queue, and the library will tell you "
        "when one is ready to collect."
    ),
    "lecternRequest.refused": (
        "{title} was asked for with your library card at a Lectern in the library, "
        "and the request could not be filed. Your library account shows why."
    ),
    "lecternRequest.notYou": "If this was not you, please tell the desk.",
    "paidForYou.subject": "A payment toward what you owe the library",
    "paidForYou.body": "Somebody paid {amount} toward what you owe the library, at the desk on {date}.",
    "paidForYou.bodyNamed": "{payer} paid {amount} toward what you owe the library, at the desk on {date}.",
    "paidForYou.record": "The payment is on your record. If you did not expect it, please tell the desk.",
    "paidForYou.closing": "",
    "page.lecternUnknownCards.subject": "A Lectern refused unknown card numbers",
    "page.lecternUnknownCards.text": (
        "A Lectern was given {count} card numbers no patron carries within an hour, "
        "so it takes no typed card number for the next hour. "
        "Somebody may be guessing card numbers there."
    ),
    "page.lecternFilings.subject": "A Lectern reached its typed card requests for the day",
    "page.lecternFilings.text": (
        "A Lectern took {count} requests by typed card numbers within a day, "
        "so it takes no typed card number until midnight. "
        "Somebody may be asking for titles in other people's names there."
    ),
    "page.printOutage.subject": "Print jobs waiting, no printer online",
    "page.printOutage.text": (
        "{count} things to print have waited a quarter of an hour, and no printer holding "
        "their role is online. The print queue under Pickups prints them by hand."
    ),
    "report.figure": "{tile}: {value}",
    "report.partial": "{value} (partial)",
    "report.withheld": "withheld",
    "report.tile.copies_held": "Copies held",
    "report.tile.titles_held": "Titles held",
    "report.tile.issues": "Loans issued",
    "report.tile.overdue_now": "Overdue now",
    "report.tile.valid_cards": "Valid library cards",
    "report.tile.processing_backlog": "Copies waiting to be processed",
    "report.tile.fees_outstanding": "Fees outstanding",
    "report.tile.visits": "Visits",
    "report.monthly.subject": "Library report for {month}",
    "report.monthly.month": "{month} {year}",
    "report.monthly.intro": (
        "The library's figures for {month}, beside the month before and the same month a year ago. "
        "A figure of the state now has nothing beside it."
    ),
    "report.monthly.compared": "{tile}: {value} (the month before {previous}, a year ago {year_ago})",
    "report.monthly.overdue": (
        "Overdue now, by days late: 1 to 7: {days_1_7}; 8 to 30: {days_8_30}; "
        "31 to 90: {days_31_90}; over 90: {days_over_90}."
    ),
    "report.monthly.fees": "Fees charged in the month: {charged}. Settled in the month: {settled}.",
    "report.monthly.topTitles": "The titles lent most in the month:",
    "report.monthly.topEntry": "{title}: {loans}",
    "report.monthly.noTopTitles": "No title the public catalogue shows was lent in the month.",
    "report.monthly.archive": "Last archive: {date}.",
    "report.monthly.noArchive": "No archive has been made.",
    "report.monthly.failing": "Chores whose last run failed: {chores}.",
    "report.monthly.storage": "The database and the covers take {megabytes} MB.",
    "report.weekly.subject": "Library week from {start}",
    "report.weekly.body": (
        "The week from {start} to {last}:\n"
        "Loans issued: {issues}\n"
        "Returns: {returns}\n\n"
        "Now:\n"
        "Pickups ready on the counter: {ready}\n"
        "Holds waiting: {holds}\n"
        "Overdue: {overdue}"
    ),
    "report.yearly.subject": "Yearly return for {year}",
    "report.yearly.intro": (
        "The yearly return for {year}, the German library statistics and the ISO 2789 core sheet, as "
        "Endpaper computed it. A line typed in already, or one nothing computes, is not listed. The "
        "same lines are attached as a spreadsheet."
    ),
    "report.yearly.line": "DBS {position}, {tile}: {value}",
    "report.yearly.isoLine": "ISO 2789, {tile}: {value}",
    "report.yearly.waiting": "Lines still without a value: {count}",
    "report.yearly.whereLink": "Check the return and type in the rest on its page:\n{link}",
    "report.yearly.whereNoLink": "Check the return and type in the rest under Statistics, Yearly return.",
    "report.yearly.csvSheet": "Sheet",
    "report.yearly.csvPosition": "Position",
    "report.yearly.csvLine": "Line",
    "report.yearly.csvValue": "Value",
    "report.yearly.csvCurrency": "Currency",
    "report.yearly.csvNote": "Note",
    "report.yearly.csvPartial": "partial",
    "report.line.yearly_hours": "Opening hours in the year",
    "report.line.visits": "Visits",
    "report.line.stock": "Physical stock",
    "report.line.loans": "Loans",
    "report.line.physical_loans": "Loans of physical media",
    "report.line.open_access": "Stock on open shelves",
    "report.line.open_access_loans": "Loans from open shelves and e media",
    "report.line.closed_stacks": "Stock in closed stacks",
    "report.line.print": "Print stock on open shelves",
    "report.line.print_loans": "Loans of print",
    "report.line.children": "Children's and youth books",
    "report.line.children_loans": "Loans of children's and youth books",
    "report.line.non_print": "Non print media on open shelves",
    "report.line.non_print_loans": "Loans of non print media",
    "report.line.additions": "Additions",
    "report.line.running_costs": "Running costs",
    "report.line.acquisitions": "Acquisitions spend",
    "report.line.total_costs": "Total costs",
    "report.line.own_funds": "Funds of the library's own body",
    "report.line.third_party_funds": "Third party funds",
    "report.line.fee_income": "Fee income",
    "report.line.staff_fte": "Staff in full time equivalents",
    "report.line.events": "Events, tours and exhibitions",
    "report.line.iso_loans": "Initial loans",
    "report.line.iso_renewals": "Renewals",
    "report.line.iso_active_users": "Active users",
    "report.line.iso_visits": "Visits",
    "report.line.iso_additions": "Additions",
    "report.line.iso_withdrawals": "Withdrawals",
    "report.line.iso_stock": "Collection",
}

GERMAN: Final[Mapping[str, str]] = {
    "date.long": "{day}. {month} {year}",
    "time.short": "{hour}:{minute} Uhr UTC",
    "month.1": "Januar",
    "month.2": "Februar",
    "month.3": "März",
    "month.4": "April",
    "month.5": "Mai",
    "month.6": "Juni",
    "month.7": "Juli",
    "month.8": "August",
    "month.9": "September",
    "month.10": "Oktober",
    "month.11": "November",
    "month.12": "Dezember",
    "overdue.subject.one": "{count} überfälliges Buch",
    "overdue.subject.other": "{count} überfällige Bücher",
    "overdue.days.one": "{count} Tag",
    "overdue.days.other": "{count} Tage",
    "overdue.untitled": "Ohne Titel",
    "overdue.noName": "kein Name übermittelt",
    "overdue.entry": "{title}: {borrower}, {days} überfällig",
    "overdue.entryReadingRoom": "{title}: {borrower}, {days} überfällig, Lesesaal",
    "overdue.more": "und {count} weitere.",
    "overdue.inbox": "An der Ausleihtheke: {to_fetch} zu holen, {to_fill} zu bedienen.",
    "desk.subject": "{to_fetch} zu holen, {to_fill} zu bedienen",
    "patron.greeting": "Guten Tag {name},",
    "patron.greetingUnnamed": "Guten Tag,",
    "patron.intro.one": "Laut den Unterlagen der Bibliothek ist dieses ausgeliehene Buch überfällig:",
    "patron.intro.other": "Laut den Unterlagen der Bibliothek sind diese ausgeliehenen Bücher überfällig:",
    "patron.entry": "{title}: fällig am {due}, {days} überfällig",
    "patron.ask.one": "Bitte das Buch zurückbringen oder die Bibliothek um eine Verlängerung bitten.",
    "patron.ask.other": "Bitte die Bücher zurückbringen oder die Bibliothek um eine Verlängerung bitten.",
    "patron.fee": "Bisher ist eine Gebühr von {amount} angefallen.",
    "patron.closing": "",
    "ready.subject.one": "{count} Buch liegt zur Abholung bereit",
    "ready.subject.other": "{count} Bücher liegen zur Abholung bereit",
    "ready.intro.one": "Die Bibliothek hat dieses Buch zur Abholung zurückgelegt:",
    "ready.intro.other": "Die Bibliothek hat diese Bücher zur Abholung zurückgelegt:",
    "ready.entry": "{title}: abholbar bis {until}",
    "ready.ask.one": "Bitte das Buch an der Ausleihe abholen. Nach diesem Tag geht es zurück ins Regal.",
    "ready.ask.other": (
        "Bitte die Bücher an der Ausleihe abholen. "
        "Nach dem jeweils genannten Tag geht jedes zurück ins Regal."
    ),
    "ready.closing": "",
    "lapsing.subject.one": "{count} zurückgelegtes Buch geht bald zurück ins Regal",
    "lapsing.subject.other": "{count} zurückgelegte Bücher gehen bald zurück ins Regal",
    "lapsing.intro.one": "Zur Erinnerung: Dieses zurückgelegte Buch wurde noch nicht abgeholt:",
    "lapsing.intro.other": "Zur Erinnerung: Diese zurückgelegten Bücher wurden noch nicht abgeholt:",
    "lapsing.ask.one": (
        "Bitte das Buch bis zu diesem Tag an der Ausleihe abholen, sonst geht es zurück ins Regal."
    ),
    "lapsing.ask.other": (
        "Bitte die Bücher bis zum jeweils genannten Tag an der Ausleihe abholen, "
        "sonst geht jedes zurück ins Regal."
    ),
    "lapsing.closing": "",
    "dueSoon.subject.one": "{count} Buch ist bald fällig",
    "dueSoon.subject.other": "{count} Bücher sind bald fällig",
    "dueSoon.intro.one": "Zur Erinnerung: Dieses ausgeliehene Buch ist bald fällig:",
    "dueSoon.intro.other": "Zur Erinnerung: Diese ausgeliehenen Bücher sind bald fällig:",
    "dueSoon.entry": "{title}: fällig am {due}",
    "dueSoon.ask.one": (
        "Bitte das Buch bis dahin zurückbringen oder die Bibliothek um eine Verlängerung bitten."
    ),
    "dueSoon.ask.other": (
        "Bitte die Bücher bis dahin zurückbringen oder die Bibliothek um eine Verlängerung bitten."
    ),
    "dueSoon.closing": "",
    "expiry.subject": "Die Anmeldung bei der Bibliothek läuft bald ab",
    "expiry.intro": "Die Anmeldung bei der Bibliothek läuft am {date} ab.",
    "expiry.ask": "Zum Verlängern bitte an der Ausleihe melden.",
    "expiry.closing": "",
    "autoRenewal.subject.one": "Verlängerung von {count} ausgeliehenem Buch",
    "autoRenewal.subject.other": "Verlängerung von {count} ausgeliehenen Büchern",
    "autoRenewal.intro.one": (
        "Die Bibliothek hat dieses ausgeliehene Buch vor dem Fälligkeitstag verlängert oder es versucht:"
    ),
    "autoRenewal.intro.other": (
        "Die Bibliothek hat diese ausgeliehenen Bücher vor dem Fälligkeitstag verlängert oder es versucht:"
    ),
    "autoRenewal.renewed": "{title}: verlängert, jetzt fällig am {due}",
    "autoRenewal.wanted": "{title}: nicht verlängert, da jemand darauf wartet; fällig am {due}",
    "autoRenewal.exhausted": "{title}: nicht verlängert, da so oft wie erlaubt verlängert; fällig am {due}",
    "autoRenewal.hardDue": "{title}: nicht verlängert, da die Leihfrist endet; fällig am {due}",
    "autoRenewal.blocked": "{title}: nicht verlängert, bitte an der Ausleihe melden; fällig am {due}",
    "autoRenewal.expired": (
        "{title}: nicht verlängert, da die Anmeldung bei der Bibliothek abgelaufen ist; fällig am {due}"
    ),
    "autoRenewal.locked": (
        "{title}: nicht verlängert, da das Konto bei der Bibliothek gesperrt ist, "
        "bitte an der Ausleihe melden; fällig am {due}"
    ),
    "autoRenewal.refused": "{title}: nicht verlängert; fällig am {due}",
    "autoRenewal.ask.one": "Bitte das nicht verlängerte Buch bis zu seinem Tag zurückbringen.",
    "autoRenewal.ask.other": "Bitte jedes nicht verlängerte Buch bis zu seinem Tag zurückbringen.",
    "autoRenewal.closing": "",
    "verify.subject": "Adresse bestätigen",
    "verify.body": (
        "Für das Konto {username} wurde angefragt, diese Adresse zu bestätigen.\n\n"
        "Der Bestätigungscode lautet: {code}\n\n"
        "Den Code bitte auf der Anmeldeseite eingeben. Er verliert nach {hours} Stunden "
        "seine Gültigkeit.\n\n"
        "Wer das nicht angefragt hat, kann diese Nachricht ignorieren; es ist nichts geschehen."
    ),
    "invite.subject": "Eigener Zugang zur Bibliothek",
    "invite.body": (
        "Die Bibliothek lädt zu einem eigenen Zugang ein, für den sich ein Benutzername "
        "und ein Passwort wählen lassen.\n\n"
        "Der Einladungscode lautet: {code}\n\n"
        "{where}\n\n"
        "Der Code verliert {ends} seine Gültigkeit. Wer diese Nachricht nicht "
        "erwartet hat, kann sie ignorieren."
    ),
    "invite.whereLink": (
        "Dieser Link öffnet die Seite dafür:\n{link}\n\n"
        "Alternativ den Code auf der Beitrittsseite der Bibliothek eingeben."
    ),
    "invite.whereNoLink": (
        "Den Code auf der Beitrittsseite der Bibliothek eingeben; die Bibliothek nennt "
        "deren Adresse auf Nachfrage."
    ),
    "reset.subject": "Passwort für den Bibliothekszugang",
    "reset.body": (
        "Für den Bibliothekszugang {username} wurde ein neues Passwort angefragt.\n\n"
        "Der Code zum Zurücksetzen lautet: {code}\n\n"
        "{where}\n\n"
        "Der Code verliert {ends} seine Gültigkeit. Wer diese Nachricht nicht "
        "erwartet hat, kann sie ignorieren."
    ),
    "reset.whereLink": (
        "Dieser Link öffnet die Seite für ein neues Passwort:\n{link}\n\n"
        "Alternativ den Code auf der Seite zum Zurücksetzen des Passworts eingeben."
    ),
    "reset.whereNoLink": (
        "Den Code auf der Seite zum Zurücksetzen des Passworts eingeben; die Bibliothek "
        "nennt deren Adresse auf Nachfrage."
    ),
    "code.endsInAnHour": "in einer Stunde",
    "code.endsOn": "am {date}",
    "fileLoan.subject": "Ausleihe einer Datei",
    "fileLoan.body": (
        "{title} ist bis zum {until} ausgeliehen.\n\n"
        "Nach der Anmeldung lässt sich die Datei auf der Seite des Buchs herunterladen:\n{link}\n\n"
        "Der Download funktioniert {downloads} Mal, bis zum {ends}. "
        "Die Datei trägt eine Markierung, die diese Ausleihe nennt, nie einen Namen."
    ),
    "fileLoan.ends": "{date}, {time}",
    "fileLoan.closing": "",
    "passwordChanged.subject": "Das Passwort des Bibliothekszugangs wurde geändert",
    "passwordChanged.body": (
        "Das Passwort des Bibliothekszugangs {username} wurde soeben geändert.\n\n"
        "War das eine eigene Änderung, ist nichts weiter zu tun. Andernfalls bitte sofort "
        "an der Ausleihtheke ein neues Passwort erfragen."
    ),
    "emailCode.subject": "Die neue E-Mail-Adresse bestätigen",
    "emailCode.body": (
        "Die Bibliothek soll ihre Mails ab jetzt an diese Adresse schicken.\n\n"
        "Der Code lautet: {code}\n\n"
        "Bitte auf der eigenen Seite auf der Website der Bibliothek eingeben. Er läuft "
        "{ends} ab. Bis dahin bleibt die alte Adresse im Datensatz. War das kein eigener "
        "Wunsch, kann diese Mail ignoriert werden."
    ),
    "emailChanged.subject": "Die E-Mail-Adresse bei der Bibliothek wurde geändert",
    "emailChanged.body": (
        "Die E-Mail-Adresse im Datensatz bei der Bibliothek wurde am {date} um {time} durch "
        "eine andere ersetzt, mit einem Code an die neue Adresse. Die Bibliothek schreibt "
        "an diese Adresse nicht mehr.\n\n"
        "Diese Mail nennt die neue Adresse nie. War die Änderung nicht gewünscht, bitte "
        "sofort an der Ausleihtheke Bescheid geben."
    ),
    "emailChanged.closing": "",
    "contactChanged.subject": "Die Kontaktdaten bei der Bibliothek wurden geändert",
    "contactChanged.body": (
        "Am {date} um {time} wurden diese Kontaktdaten im Datensatz bei der Bibliothek geändert:\n"
        "{fields}\n\n"
        "Diese Mail nennt, was sich geändert hat, nie die neuen Angaben. War die Änderung "
        "nicht gewünscht, bitte an der Ausleihtheke Bescheid geben."
    ),
    "contactChanged.email": "E-Mail-Adresse",
    "contactChanged.phone": "Telefonnummer",
    "contactChanged.address": "Postanschrift",
    "contactChanged.closing": "",
    "page.patronSignIn.subject": "Anmeldung von Benutzer:innen: viele Fehlversuche",
    "page.patronSignIn.text": (
        "Mindestens {page_after} Anmeldungen von Benutzer:innen, Codes und Proxyprüfungen sind "
        "innerhalb einer Stunde gescheitert. Möglicherweise werden gängige Passwörter über "
        "viele Namen hinweg ausprobiert. Jeder Name pausiert nach {rest_after} falschen "
        "Versuchen und wird nach {hold_after} gesperrt."
    ),
    "page.patronResets.subject": "Passwort zurücksetzen: Höchstzahl der Stunde erreicht",
    "page.patronResets.text": (
        "Das Formular für vergessene Passwörter hat innerhalb einer Stunde {ceiling} Mails "
        "zum Zurücksetzen versandt, so viele wie es höchstens versendet; bis die Stunde um "
        "ist, geht keine weitere hinaus. Möglicherweise werden Rücksetzungen für viele "
        "Namen angefragt."
    ),
    "lecternRequest.subject": "Bestellung am Lesepult",
    "lecternRequest.filed": (
        "{title} wurde an einem Lesepult in der Bibliothek mit diesem Bibliotheksausweis "
        "bestellt. Die Bibliothek gibt Bescheid, sobald es zur Abholung bereitliegt."
    ),
    "lecternRequest.queued": (
        "{title} wurde an einem Lesepult in der Bibliothek mit diesem Bibliotheksausweis "
        "bestellt. Alle Exemplare sind ausgeliehen, daher steht die Bestellung nun auf der "
        "Warteliste; die Bibliothek gibt Bescheid, sobald eines bereitliegt."
    ),
    "lecternRequest.refused": (
        "{title} wurde an einem Lesepult in der Bibliothek mit diesem Bibliotheksausweis "
        "bestellt, die Bestellung konnte aber nicht angenommen werden. Den Grund zeigt "
        "der Bibliothekszugang."
    ),
    "lecternRequest.notYou": "Wer diese Bestellung nicht aufgegeben hat, gibt bitte der Ausleihe Bescheid.",
    "paidForYou.subject": "Eine Zahlung auf die Gebühren bei der Bibliothek",
    "paidForYou.body": (
        "Am {date} wurden an der Ausleihtheke {amount} auf die offenen Gebühren bei der Bibliothek bezahlt."
    ),
    "paidForYou.bodyNamed": (
        "Am {date} hat {payer} an der Ausleihtheke {amount} auf die offenen Gebühren bei der "
        "Bibliothek bezahlt."
    ),
    "paidForYou.record": (
        "Die Zahlung steht im Datensatz bei der Bibliothek. War sie nicht erwartet, bitte an "
        "der Ausleihtheke Bescheid geben."
    ),
    "paidForYou.closing": "",
    "page.lecternUnknownCards.subject": "Ein Lesepult hat unbekannte Ausweisnummern abgewiesen",
    "page.lecternUnknownCards.text": (
        "An einem Lesepult wurden innerhalb einer Stunde {count} Ausweisnummern "
        "eingegeben, die niemand trägt; eine Stunde lang nimmt es keine "
        "eingetippte Ausweisnummer an. Möglicherweise werden dort Nummern erraten."
    ),
    "page.lecternFilings.subject": "Ein Lesepult hat seine Bestellungen für heute erreicht",
    "page.lecternFilings.text": (
        "An einem Lesepult wurden innerhalb eines Tages {count} Bestellungen mit "
        "eingetippten Ausweisnummern aufgegeben; bis Mitternacht nimmt es keine "
        "eingetippte Ausweisnummer mehr an. Möglicherweise wird dort im Namen anderer bestellt."
    ),
    "page.printOutage.subject": "Druckaufträge warten, kein Drucker online",
    "page.printOutage.text": (
        "Seit einer Viertelstunde warten {count} Dinge auf den Druck, und kein Drucker mit "
        "ihrer Aufgabe ist online. In der Druckwarteschlange unter den Abholungen lassen "
        "sie sich von Hand drucken."
    ),
    "report.figure": "{tile}: {value}",
    "report.partial": "{value} (unvollständig)",
    "report.withheld": "zurückgehalten",
    "report.tile.copies_held": "Exemplare im Bestand",
    "report.tile.titles_held": "Titel im Bestand",
    "report.tile.issues": "Ausleihen",
    "report.tile.overdue_now": "Jetzt überfällig",
    "report.tile.valid_cards": "Gültige Ausweise",
    "report.tile.processing_backlog": "Exemplare in der Bearbeitung",
    "report.tile.fees_outstanding": "Offene Gebühren",
    "report.tile.visits": "Besuche",
    "report.monthly.subject": "Bericht der Bibliothek für {month}",
    "report.monthly.month": "{month} {year}",
    "report.monthly.intro": (
        "Die Zahlen der Bibliothek für {month}, neben dem Vormonat und demselben Monat vor einem Jahr. "
        "Eine Zahl zum jetzigen Stand steht allein."
    ),
    "report.monthly.compared": "{tile}: {value} (Vormonat {previous}, vor einem Jahr {year_ago})",
    "report.monthly.overdue": (
        "Jetzt überfällig, nach Tagen: 1 bis 7: {days_1_7}; 8 bis 30: {days_8_30}; "
        "31 bis 90: {days_31_90}; über 90: {days_over_90}."
    ),
    "report.monthly.fees": "Im Monat berechnete Gebühren: {charged}. Im Monat beglichen: {settled}.",
    "report.monthly.topTitles": "Die im Monat meistgeliehenen Titel:",
    "report.monthly.topEntry": "{title}: {loans}",
    "report.monthly.noTopTitles": "Kein im öffentlichen Katalog sichtbarer Titel wurde im Monat ausgeliehen.",
    "report.monthly.archive": "Letzte Sicherung: {date}.",
    "report.monthly.noArchive": "Es wurde noch keine Sicherung erstellt.",
    "report.monthly.failing": "Aufgaben, deren letzter Lauf gescheitert ist: {chores}.",
    "report.monthly.storage": "Datenbank und Cover belegen {megabytes} MB.",
    "report.weekly.subject": "Woche der Bibliothek ab {start}",
    "report.weekly.body": (
        "Die Woche vom {start} bis {last}:\n"
        "Ausleihen: {issues}\n"
        "Rückgaben: {returns}\n\n"
        "Jetzt:\n"
        "Abholbereit an der Theke: {ready}\n"
        "Wartende Vormerkungen: {holds}\n"
        "Überfällig: {overdue}"
    ),
    "report.yearly.subject": "Jahresmeldung für {year}",
    "report.yearly.intro": (
        "Die Jahresmeldung für {year}, die Deutsche Bibliotheksstatistik und der Kernbogen nach "
        "ISO 2789, wie Endpaper sie berechnet hat. Eine schon eingetragene Zeile und eine, die nichts "
        "berechnet, fehlen hier. Dieselben Zeilen liegen als Tabelle bei."
    ),
    "report.yearly.line": "DBS {position}, {tile}: {value}",
    "report.yearly.isoLine": "ISO 2789, {tile}: {value}",
    "report.yearly.waiting": "Zeilen noch ohne Wert: {count}",
    "report.yearly.whereLink": (
        "Die Meldung prüfen und den Rest eintragen lässt sich auf ihrer Seite:\n{link}"
    ),
    "report.yearly.whereNoLink": (
        "Die Meldung prüfen und den Rest eintragen lässt sich unter Statistik, Jahresmeldung."
    ),
    "report.yearly.csvSheet": "Bogen",
    "report.yearly.csvPosition": "Position",
    "report.yearly.csvLine": "Zeile",
    "report.yearly.csvValue": "Wert",
    "report.yearly.csvCurrency": "Währung",
    "report.yearly.csvNote": "Hinweis",
    "report.yearly.csvPartial": "unvollständig",
    "report.line.yearly_hours": "Öffnungsstunden im Jahr",
    "report.line.visits": "Besuche",
    "report.line.stock": "Physische Medien",
    "report.line.loans": "Entleihungen",
    "report.line.physical_loans": "Entleihungen physischer Medien",
    "report.line.open_access": "Bestand in Freihand",
    "report.line.open_access_loans": "Entleihungen aus Freihand und E Medien",
    "report.line.closed_stacks": "Bestand im Magazin",
    "report.line.print": "Printmedien in Freihand",
    "report.line.print_loans": "Entleihungen von Printmedien",
    "report.line.children": "Kinder und Jugendliteratur",
    "report.line.children_loans": "Entleihungen von Kinder und Jugendliteratur",
    "report.line.non_print": "Non Prints in Freihand",
    "report.line.non_print_loans": "Entleihungen von Non Prints",
    "report.line.additions": "Zugang",
    "report.line.running_costs": "Laufende Ausgaben",
    "report.line.acquisitions": "Ausgaben für Erwerbung",
    "report.line.total_costs": "Gesamtausgaben",
    "report.line.own_funds": "Ausgaben des Trägers",
    "report.line.third_party_funds": "Drittmittel",
    "report.line.fee_income": "Einnahmen aus Gebühren",
    "report.line.staff_fte": "Personal in Vollzeitäquivalenten",
    "report.line.events": "Führungen, Veranstaltungen und Ausstellungen",
    "report.line.iso_loans": "Erstausleihen",
    "report.line.iso_renewals": "Verlängerungen",
    "report.line.iso_active_users": "Aktive Nutzer",
    "report.line.iso_visits": "Besuche",
    "report.line.iso_additions": "Zugang",
    "report.line.iso_withdrawals": "Abgang",
    "report.line.iso_stock": "Bestand",
}

#: One catalogue per language the app speaks. Refused at import when a `Locale`
#: has none, because `say` would otherwise raise on every send in that language.
CATALOGUES: Final[Mapping[Locale, Mapping[str, str]]] = {Locale.EN: ENGLISH, Locale.DE: GERMAN}

if set(CATALOGUES) != set(Locale):
    raise RuntimeError(f"mail_text has no catalogue for {sorted(set(Locale) - set(CATALOGUES))}")


# Every message the server sends, and the keys it reads. The admin screen edits a
# message's own keys on its card and the shared ones on a card of their own.


class Channel(StrEnum):
    """How a message travels. Each one carries plain text only."""

    MAIL = "mail"
    TELEGRAM = "telegram"
    WEBHOOK = "webhook"


@dataclasses.dataclass(frozen=True)
class Message:
    """One message: the keys only it reads, the shared keys it also reads, how it travels.

    `security` marks a mail a person needs to reach their account or a file. Its
    working parts, `{code}` and `{link}`, are the required placeholders `refusal`
    keeps, as it keeps every message's.
    """

    keys: frozenset[str]
    shared: frozenset[str]
    channels: frozenset[Channel]
    security: bool = False


def _pair(key: str) -> set[str]:
    return {f"{key}.one", f"{key}.other"}


_MAIL: Final = frozenset({Channel.MAIL})
_PAGED: Final = frozenset(Channel)
_GREETING: Final = frozenset({"patron.greeting", "patron.greetingUnnamed"})
_DATE: Final = frozenset({"date.long", *(f"month.{month}" for month in range(1, 13))})
_ENDS: Final = frozenset({"code.endsInAnHour", "code.endsOn"})
#: What the monthly report reads to set out the overview: how a figure is written and each
#: tile's name, keyed by its `StatisticsMetric` (`reports` refuses a tile it lacks).
_REPORT_FIGURES: Final = frozenset(
    {
        "report.figure",
        *(
            f"report.tile.{tile}"
            for tile in (
                "copies_held",
                "titles_held",
                "issues",
                "overdue_now",
                "valid_cards",
                "processing_backlog",
                "fees_outstanding",
                "visits",
            )
        ),
    }
)
#: The yearly report's CSV columns, and the name of each return line it may
#: set out: every line something computes (`reports` refuses one it lacks).
_CSV_COLUMNS: Final = (
    "csvSheet",
    "csvPosition",
    "csvLine",
    "csvValue",
    "csvCurrency",
    "csvNote",
    "csvPartial",
)
_RETURN_LINES: Final = (
    "yearly_hours",
    "visits",
    "stock",
    "loans",
    "physical_loans",
    "open_access",
    "open_access_loans",
    "closed_stacks",
    "print",
    "print_loans",
    "children",
    "children_loans",
    "non_print",
    "non_print_loans",
    "additions",
    "running_costs",
    "acquisitions",
    "total_costs",
    "own_funds",
    "third_party_funds",
    "fee_income",
    "staff_fte",
    "events",
    "iso_loans",
    "iso_renewals",
    "iso_active_users",
    "iso_visits",
    "iso_additions",
    "iso_withdrawals",
    "iso_stock",
)
#: How every report writes a figure it holds back or cannot give whole.
_REPORT_VALUES: Final = frozenset({"report.partial", "report.withheld"})

#: The keys more than one message reads.
SHARED: Final[frozenset[str]] = frozenset(
    {
        *_GREETING,
        *_DATE,
        *_ENDS,
        "time.short",
        "overdue.untitled",
        *_pair("overdue.days"),
        "ready.entry",
        "overdue.inbox",
        *_REPORT_VALUES,
    }
)


def _notice(name: str, *, own: frozenset[str] = frozenset(), shared: frozenset[str] = frozenset()) -> Message:
    keys = {*_pair(f"{name}.subject"), *_pair(f"{name}.intro"), *_pair(f"{name}.ask"), f"{name}.closing"}
    return Message(
        keys=frozenset(keys) | own,
        shared=_GREETING | _DATE | {"overdue.untitled"} | shared,
        channels=_MAIL,
    )


def _code_mail(name: str) -> Message:
    keys = {f"{name}.subject", f"{name}.body", f"{name}.whereLink", f"{name}.whereNoLink"}
    return Message(keys=frozenset(keys), shared=_DATE | _ENDS, channels=_MAIL, security=True)


def _page(name: str) -> Message:
    return Message(
        keys=frozenset({f"page.{name}.subject", f"page.{name}.text"}), shared=frozenset(), channels=_PAGED
    )


MESSAGES: Final[Mapping[str, Message]] = {
    "overdueDigest": Message(
        keys=frozenset(
            {
                *_pair("overdue.subject"),
                "overdue.noName",
                "overdue.entry",
                "overdue.entryReadingRoom",
                "overdue.more",
            }
        ),
        shared=frozenset({"overdue.untitled", *_pair("overdue.days"), "overdue.inbox"}),
        channels=frozenset({Channel.MAIL, Channel.TELEGRAM}),
    ),
    # The desk line alone, when no overdue digest carries it (owner, Q287).
    "deskCounts": Message(
        keys=frozenset({"desk.subject"}), shared=frozenset({"overdue.inbox"}), channels=_PAGED
    ),
    "patronOverdue": Message(
        keys=frozenset(
            {*_pair("patron.intro"), "patron.entry", *_pair("patron.ask"), "patron.fee", "patron.closing"}
        ),
        shared=_GREETING | _DATE | {"overdue.untitled", *_pair("overdue.days")},
        channels=_MAIL,
    ),
    "ready": _notice("ready", shared=frozenset({"ready.entry"})),
    "lapsing": _notice("lapsing", shared=frozenset({"ready.entry"})),
    "dueSoon": _notice("dueSoon", own=frozenset({"dueSoon.entry"})),
    # What the automatic renewal did, one line per loan (ticket 854).
    "autoRenewal": _notice(
        "autoRenewal",
        own=frozenset(
            {
                "autoRenewal.renewed",
                "autoRenewal.wanted",
                "autoRenewal.exhausted",
                "autoRenewal.hardDue",
                "autoRenewal.blocked",
                "autoRenewal.expired",
                "autoRenewal.locked",
                "autoRenewal.refused",
            }
        ),
    ),
    # A patron's registration nearing its end (ticket 877).
    "expiry": Message(
        keys=frozenset({"expiry.subject", "expiry.intro", "expiry.ask", "expiry.closing"}),
        shared=_GREETING | _DATE,
        channels=_MAIL,
    ),
    "verify": Message(
        keys=frozenset({"verify.subject", "verify.body"}), shared=frozenset(), channels=_MAIL, security=True
    ),
    "invite": _code_mail("invite"),
    "reset": _code_mail("reset"),
    "passwordChanged": Message(
        keys=frozenset({"passwordChanged.subject", "passwordChanged.body"}),
        shared=frozenset(),
        channels=_MAIL,
        security=True,
    ),
    "fileLoan": Message(
        keys=frozenset({"fileLoan.subject", "fileLoan.body", "fileLoan.ends", "fileLoan.closing"}),
        shared=_DATE | {"time.short"},
        channels=_MAIL,
        security=True,
    ),
    # The code a patron's new address must send back before it is theirs (825 phase 26).
    "emailCode": Message(
        keys=frozenset({"emailCode.subject", "emailCode.body"}),
        shared=frozenset({"code.endsInAnHour"}),
        channels=_MAIL,
        security=True,
    ),
    # Tells the address a patron's own change replaced, never the new one (Q134's rule).
    "emailChanged": Message(
        keys=frozenset({"emailChanged.subject", "emailChanged.body", "emailChanged.closing"}),
        shared=_DATE | {"time.short"},
        channels=_MAIL,
        security=True,
    ),
    # Names the contact fields an admin or the patron changed, never their values
    # (owner, Q134 and Q299).
    "contactChanged": Message(
        keys=frozenset(
            {
                "contactChanged.subject",
                "contactChanged.body",
                "contactChanged.email",
                "contactChanged.phone",
                "contactChanged.address",
                "contactChanged.closing",
            }
        ),
        shared=_DATE | {"time.short"},
        channels=_MAIL,
    ),
    "patronSignIn": _page("patronSignIn"),
    "patronResets": _page("patronResets"),
    # A card typed at a Lectern, to its holder (Q131): filed, queued or refused.
    "lecternRequest": Message(
        keys=frozenset(
            {
                "lecternRequest.subject",
                "lecternRequest.filed",
                "lecternRequest.queued",
                "lecternRequest.refused",
                "lecternRequest.notYou",
            }
        ),
        shared=_GREETING,
        channels=_MAIL,
    ),
    "lecternUnknownCards": _page("lecternUnknownCards"),
    "lecternFilings": _page("lecternFilings"),
    # Jobs waiting with no printer online, once per outage (ticket 825, Q123).
    "printOutage": _page("printOutage"),
    # Money another person brought to the desk for a patron, to that patron
    # (Q161): the amount and the day, the payer only where they agreed.
    "paidForYou": Message(
        keys=frozenset(
            {
                "paidForYou.subject",
                "paidForYou.body",
                "paidForYou.bodyNamed",
                "paidForYou.record",
                "paidForYou.closing",
            }
        ),
        shared=_GREETING | _DATE,
        channels=_MAIL,
    ),
    "monthlyReport": Message(
        keys=frozenset(
            {
                "report.monthly.subject",
                "report.monthly.month",
                "report.monthly.intro",
                "report.monthly.compared",
                "report.monthly.overdue",
                "report.monthly.fees",
                "report.monthly.topTitles",
                "report.monthly.topEntry",
                "report.monthly.noTopTitles",
                "report.monthly.archive",
                "report.monthly.noArchive",
                "report.monthly.failing",
                "report.monthly.storage",
                *_REPORT_FIGURES,
            }
        ),
        shared=_DATE | _REPORT_VALUES | {"overdue.untitled"},
        channels=_MAIL,
    ),
    "weeklyReport": Message(
        keys=frozenset({"report.weekly.subject", "report.weekly.body"}),
        shared=_DATE | _REPORT_VALUES,
        channels=_MAIL,
    ),
    "yearlyReport": Message(
        keys=frozenset(
            {
                "report.yearly.subject",
                "report.yearly.intro",
                "report.yearly.line",
                "report.yearly.isoLine",
                "report.yearly.waiting",
                "report.yearly.whereLink",
                "report.yearly.whereNoLink",
                *(f"report.yearly.{column}" for column in _CSV_COLUMNS),
                *(f"report.line.{label}" for label in _RETURN_LINES),
            }
        ),
        shared=_REPORT_VALUES,
        channels=_MAIL,
    ),
}


def partition_faults(
    keys: Iterable[str], messages: Mapping[str, Message], shared: frozenset[str]
) -> list[str]:
    """Each key of `keys` no group holds or two hold, or a group names that `keys` lacks.

    The groups are every message's own keys and `shared`. A key a message reads
    as shared and `shared` lacks is a fault too, or a card would show another's
    key. Empty when every key is editable in exactly one place.
    """
    groups = [*(message.keys for message in messages.values()), shared]
    held = Counter(key for group in groups for key in group)
    read_as_shared = {key for message in messages.values() for key in message.shared}
    named = read_as_shared | set(held)
    catalogued = set(keys)
    return sorted(
        [f"{key}: in no message" for key in catalogued - set(held)]
        + [f"{key}: in {count} groups" for key, count in held.items() if count > 1]
        + [f"{key}: not a key" for key in named - catalogued]
        + [f"{key}: shared but not in SHARED" for key in read_as_shared - shared]
    )


# Refused at import, as `book_columns.py` refuses a column: a key added to the
# catalogue and classified nowhere would be a sentence no admin can adapt.
if _faults := partition_faults(ENGLISH, MESSAGES, SHARED):
    raise RuntimeError(f"mail_text's messages do not partition the catalogue: {_faults}")


def placeholders(template: str) -> set[str]:
    """The field names `template` takes. The rule both catalogues keep and an override meets."""
    return {field for _, field, _, _ in Formatter().parse(template) if field is not None}


class Refusal(StrEnum):
    """Why `refusal` turns a library's text away."""

    UNKNOWN_KEY = "unknown_key"
    BRACE = "brace"
    UNKNOWN_PLACEHOLDER = "unknown_placeholder"
    MISSING_PLACEHOLDER = "missing_placeholder"
    REPEATED_PLACEHOLDER = "repeated_placeholder"
    FIELD_ACCESS = "field_access"
    FORMAT_SPEC = "format_spec"
    EMPTY = "empty"
    CONTROL = "control"
    TOO_LONG = "too_long"


#: A subject is a mail header line and a Telegram page's first line; a body
#: under 2,000 keeps the longest page under Telegram's 4,096 units.
SUBJECT_MAX: Final = 200
TEXT_MAX: Final = 2000

#: The one field a closing paragraph may name: the library's name from its profile.
CLOSING_FIELDS: Final = frozenset({"library"})


def refusal(key: str, text: str) -> Refusal | None:
    """Why `text` cannot stand for `key`, or None when `say` can send it.

    **Only what would break the send or reach past `str.format`'s fields**: the
    words themselves are the library's, so no house rule and no link check is
    applied (owner, Q281 and Q282). Every placeholder the shipped text takes is
    required, which is what keeps `{code}` and `{link}` in a security mail. A
    closing is the exception: shipped blank, it may stay blank, and it takes
    `{library}` and nothing else (owner, Q280).
    """
    if key not in ENGLISH:
        return Refusal.UNKNOWN_KEY
    if _is_closing(key):
        return _closing_refusal(key, text)
    allowed, required = fields(key)
    return _shape_refusal(key, text) or _field_refusal(text, allowed, required)


def fields(key: str) -> tuple[frozenset[str], frozenset[str]]:
    """The placeholders a text for `key` may take, and those it must: every one
    the shipped English takes, or `{library}` and none required for a closing."""
    if _is_closing(key):
        return CLOSING_FIELDS, frozenset()
    shipped_fields = frozenset(placeholders(ENGLISH[key]))
    return shipped_fields, shipped_fields


def _is_closing(key: str) -> bool:
    return key.split(".")[-1] == "closing"


def _closing_refusal(key: str, text: str) -> Refusal | None:
    # Blank is the shipped closing and means none is sent, so `empty` does not apply.
    if not text.strip():
        return None
    allowed, required = fields(key)
    return _shape_refusal(key, text) or _field_refusal(text, allowed, required)


def _is_subject(key: str) -> bool:
    return "subject" in key.split(".")


def _shape_refusal(key: str, text: str) -> Refusal | None:
    subject = _is_subject(key)
    # A blank greeting would open a mail on an empty line.
    if not text.strip():
        return Refusal.EMPTY
    # A line break in a header makes `EmailMessage` raise, so the mail never leaves.
    # It splits with `str.splitlines`, which breaks on U+2028 and U+2029 as well
    # as on control characters: a word processor pastes either.
    refused = {"Cc", "Zl", "Zp"} if subject else {"Cc"}
    allowed = "" if subject else "\n"
    if any(unicodedata.category(char) in refused and char not in allowed for char in text):
        return Refusal.CONTROL
    if len(text) > (SUBJECT_MAX if subject else TEXT_MAX):
        return Refusal.TOO_LONG
    return None


def _field_refusal(text: str, allowed: Set[str], required: Set[str]) -> Refusal | None:
    try:
        fields = [
            (field, spec, conversion)
            for _, field, spec, conversion in Formatter().parse(text)
            if field is not None
        ]
    except ValueError:
        return Refusal.BRACE
    for field, spec, conversion in fields:
        if found := _one_field_refusal(field, spec, conversion, allowed):
            return found
    return _count_refusal([field for field, _, _ in fields], required)


def _count_refusal(named: list[str], required: Set[str]) -> Refusal | None:
    if _repeats_a_text(named):
        return Refusal.REPEATED_PLACEHOLDER
    if required - set(named):
        return Refusal.MISSING_PLACEHOLDER
    return None


def _repeats_a_text(named: list[str]) -> bool:
    # A field holding a text this module wrote (`{date}` holds `{month}`, `{ends}`
    # holds `{date}`) named n times at each of four levels repeats the innermost
    # n**4 times: four 2,000 character drafts reach tens of gigabytes in one
    # `str.format`. So such a field is named once. A field in `REPEATABLE` holds a
    # record value or a number, which no text of the library's can lengthen, so a
    # text naming it k times renders to at most its own length plus k copies of a
    # value the send fixed: one level of repetition, never a product. A fieldless
    # text such as `{month}` is not in it, since its length is the library's to
    # choose, which a repeat would multiply. Removing the `REPEATABLE` test refuses
    # a leaf twice again; removing the count lets the product back in.
    counts = Counter(named)
    return any(counts[field] > 1 for field in counts.keys() - REPEATABLE)


def _one_field_refusal(
    field: str, spec: str | None, conversion: str | None, allowed: Set[str]
) -> Refusal | None:
    # An attribute or an index walks the object passed; a spec such as
    # `:>99999999` is a memory bomb. No shipped text uses either.
    if "." in field or "[" in field:
        return Refusal.FIELD_ACCESS
    if spec or conversion:
        return Refusal.FORMAT_SPEC
    if field not in allowed:
        return Refusal.UNKNOWN_PLACEHOLDER
    return None


#: A text this module wrote: what `say` and its helpers return, and the one type a
#: send takes, so mypy refuses a string written anywhere else on its way out.
#: Constructed here alone, which `test_house_rules` holds.
class Said(str):
    # A class rather than a `NewType`, so a text keeps its kind at run time: `datum`
    # and a `Datum` cast return the very object, and so does a value typed `Any`,
    # which is how `_said` still finds a text sent into a field that may repeat.
    __slots__ = ()


#: One line of a message: a text this module wrote, or the blank between paragraphs.
Line = Said | Literal[""]

#: A value from a record, such as a title or a username, filled into a text as it is.
#: Built by `datum`, which `test_house_rules` holds to no word of its own.
Datum = NewType("Datum", str)

#: An address for a `{link}` field. Built by `link`, which refuses whitespace.
Link = NewType("Link", str)


#: A value a report fills in: a number, an amount or a count of a record, or a text this module wrote
#: where the figure is withheld or partial. It may hold a text, so none repeats in a message.
ReportValue = Datum | Said | int


class Fields(TypedDict, total=False):
    """Every field a text takes, and what a send fills it with.

    A bare `str` is not among them, so a word written in code, a `strftime`
    month included, is refused by mypy before it is sent. A field typed without
    `Said` never holds a text this module wrote, which is what `REPEATABLE` is
    derived from. mypy holds each `say` call's argument types to these, but
    not a value typed `Any`, nor a text wrapped by `datum` or cast to `Datum`;
    `_said` refuses those at run time.
    """

    amount: Datum
    before: ReportValue
    before_year: int
    borrower: Datum | Said
    charged: ReportValue
    chores: Datum
    ceiling: int
    code: Datum
    count: int
    date: Said
    days_1_7: int
    days_31_90: int
    days_8_30: int
    days_over_90: int
    day: int
    days: Said
    downloads: int
    due: Said
    ends: Said
    fields: Said
    hold_after: int
    holds: int
    hour: Datum
    hours: int
    issues: ReportValue
    last: Said
    loans: int
    megabytes: int
    library: Datum
    link: Link
    minute: Datum
    month: Said
    name: Datum
    overdue: int
    page_after: int
    payer: Datum
    position: Datum
    previous: ReportValue
    ready: int
    rest_after: int
    returns: ReportValue
    settled: ReportValue
    start: Said
    time: Said
    tile: Said
    title: Datum | Said
    to_fetch: int
    to_fill: int
    until: Said
    username: Datum
    value: ReportValue
    where: Said
    year: int
    year_ago: ReportValue


def _holds_a_text(hint: object) -> bool:
    return Said in (get_args(hint) or (hint,))


#: The fields a text may name more than once: those a send fills from a record
#: or a number, never from another text (`refusal`, `_repeats_a_text`).
REPEATABLE: Final = frozenset(
    name for name, hint in get_type_hints(Fields).items() if not _holds_a_text(hint)
)


def datum(value: str) -> Datum:
    """`value`, read from a record, as a field: a title, a name, a code."""
    return Datum(value)


def link(url: str) -> Link:
    """`url` as a `{link}` field. Raises `ValueError` on whitespace.

    An address holds none, and a sentence cannot be written without it, so no
    word reaches a mail as part of a link.
    """
    if any(char.isspace() for char in url):
        raise ValueError("A link holds no whitespace.")
    return Link(url)


def lines(parts: Iterable[Line]) -> Said:
    """`parts` as one text, a line each."""
    return Said("\n".join(parts))


def stopped(text: Said) -> Said:
    """`text` ended with a full stop, as a header line is."""
    return Said(f"{text}.")


def head(text: Said, length: int) -> Said:
    """The first `length` code points of `text`, for a channel with a ceiling."""
    return Said(text[:length])


@dataclasses.dataclass(frozen=True)
class Voice:
    """The language a message is written in and the library's own texts in it.

    Built once per run by `voice` and passed down, so a run of many mails reads
    the settings once and a subject and its body come from one read.
    `overrides` holds this language's texts only, each already passed by `refusal`.
    `library` is the name a closing paragraph may sign with.
    """

    locale: Locale
    overrides: Mapping[str, str] = dataclasses.field(default_factory=lambda: MappingProxyType({}))
    library: str = ""


def voice(db: Session) -> Voice:
    """The instance's default language and the library's texts in it.

    The default language because one household digest has many readers and a
    patron has no setting. A text saved for another language stays dormant
    until that language is in force (owner, Q283).
    """
    return voice_in(db, settings_store.get_locale(db, SettingKey.DEFAULT_LOCALE))


def voice_in(db: Session, locale: Locale, drafts: Mapping[str, str] = MappingProxyType({})) -> Voice:
    """The voice a send would have were `locale` in force, `drafts` over the library's saved texts.

    The admin's preview passes a language and unsaved drafts, each already
    passed by `refusal`; a send passes neither, through `voice`. One
    construction, so the preview cannot read the library's texts another way.
    """
    return Voice(
        locale,
        overrides=MappingProxyType({**_in_use(db, locale), **drafts}),
        library=settings_store.get_raw(db, SettingKey.LIBRARY_NAME).strip(),
    )


def _in_use(db: Session, locale: Locale) -> dict[str, str]:
    """The library's texts in `locale` that `refusal` passes today.

    Checked again at every load, not only at save: a release that adds a
    placeholder to a key, or a hand edited archive, would otherwise make `say`
    raise on every send of that message or drop the fact the release added. A
    row refused here sends the shipped text instead. The record names the key
    and the refusal, never the text, which is the library's prose.
    """
    rows = db.scalars(select(MailTextOverride).where(MailTextOverride.locale == locale.value))
    kept: dict[str, str] = {}
    for row in rows:
        if found := refusal(row.key, row.text):
            logger.warning(
                "The library's text for %s is not sent: %s",
                row.key,
                found,
                extra=logs.event("mail_text_override.skipped", key=row.key, locale=locale, refusal=found),
            )
            continue
        kept[row.key] = row.text
    return kept


def shipped(locale: Locale, key: str) -> str:
    """The text this release sends for `key` in `locale`: that language's, else English."""
    return CATALOGUES[locale].get(key, ENGLISH[key])


def say(voice: Voice, key: str, /, **fields: Unpack[Fields]) -> Said:
    """The `key` sentence, filled from `fields`.

    The library's text in the voice's language first, then the shipped text in
    that language, then shipped English: an English override never stands in for
    a sentence German lacks. Raises `KeyError` for a key English lacks and for a
    placeholder not given.
    """
    return _said(voice, key, fields)


def _said(voice: Voice, key: str, fields: Mapping[str, object]) -> Said:
    _refuse_a_text_where_one_may_repeat(fields)
    return Said(_template(voice, key).format(**fields))


def _refuse_a_text_where_one_may_repeat(fields: Mapping[str, object]) -> None:
    # `refusal` lets a `REPEATABLE` field repeat because its value is fixed by the
    # send. A text in one would let a library's text multiply another's at every
    # level, the product `_repeats_a_text` exists to stop. mypy misses a text
    # typed `Any` or wrapped by `datum`, so this is the check that holds.
    misrouted = sorted(
        name for name, value in fields.items() if name in REPEATABLE and isinstance(value, Said)
    )
    if misrouted:
        raise TypeError(f"a text in a field that may repeat: {', '.join(misrouted)}")


def _template(voice: Voice, key: str) -> str:
    return voice.overrides.get(key, shipped(voice.locale, key))


def counted(voice: Voice, key: str, count: int, /, **fields: Unpack[Fields]) -> Said:
    """`say` of `key.one` for one and `key.other` otherwise, with `count` filled.

    The two forms both languages have. A language with more would add its own rule here.
    """
    form = "one" if count == 1 else "other"
    return _said(voice, f"{key}.{form}", {**fields, "count": count})


def long_date(voice: Voice, value: date) -> Said:
    """`value` as a reader in the voice's language writes a date out: 30 November 2026, 30. November 2026.

    From the catalogue rather than `strftime("%B")`, which names the month in the
    process's C locale, English whatever the library speaks.
    """
    month = say(voice, f"month.{value.month}")
    return say(voice, "date.long", day=value.day, month=month, year=value.year)


def short_time(voice: Voice, value: datetime) -> Said:
    """`value`'s hour and minute as a reader in the voice's language writes them, in UTC: 14:05 UTC."""
    return say(voice, "time.short", hour=Datum(f"{value.hour:02}"), minute=Datum(f"{value.minute:02}"))


def closing(voice: Voice, message: str) -> list[Line]:
    """The library's closing paragraph for `message` and the blank line before it, or nothing.

    `message` is the key family, `patron` for `patron.closing`. Shipped blank in
    every language, so a mail gains one only where the library wrote it. Nothing
    too for a closing naming `{library}` on an instance with no library name,
    which would otherwise end the mail on a sentence missing its last word.
    """
    key = f"{message}.closing"
    if not voice.library and "library" in placeholders(_template(voice, key)):
        return []
    text = say(voice, key, library=Datum(voice.library))
    return ["", text] if text.strip() else []


def amount(voice: Voice, minor: int, currency: str) -> Datum:
    """`minor` units of `currency` as a reader in the voice's language writes them: 2.50 EUR, 2,50 EUR.

    The code rather than a symbol, after the amount in either language; the
    screens write English as `EUR 2.50`, so the two differ there. No
    grouping of thousands: a fee a notice names is a few late days, and a
    separator the reader's language does not use would read as the decimal one.
    Integer arithmetic, not a float, so no amount is ever a cent off.
    """
    digits = exponent(currency)
    whole, part = divmod(minor, 10**digits)
    point = "," if voice.locale is Locale.DE else "."
    units = f"{whole}{point}{part:0{digits}d}" if digits else str(whole)
    return Datum(f"{units} {currency}")
