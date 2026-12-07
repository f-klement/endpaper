# Accession number conformance cases

`cases/accession.json`, against `schema/accession.schema.json`, run by
`backend/tests/conformance/test_accession.py` and
`frontend/tests/conformance/accession.test.ts`.

[`README.md`](README.md) holds the directory's argument and the rules every domain
obeys. This file holds what is the accession number's alone. Why the code has the
shape it has is in `backend/accession.py`.

## What a case is

The ISBN shape: one operation, one input, one literal answer, and a `why`. `mint`
takes a row id, every other a string.

| field | what |
|---|---|
| `id` | Lowercase and hyphens, unique in the file. It is what a failure is named after. |
| `op` | `mint`, `is-accession`, `classify`, `typed-code`, `existing-number` or `is-mistyped-card`. Each runner maps it onto its own naming in an explicit table. |
| `input` | A row id for `mint`, a string otherwise. |
| `expect` | What every implementation must answer. |
| `why` | Why the case is here. A measurement or a rule, never an opinion. |

## The symbologies, and the guard between printing and reading

**The file also names every symbology a label may carry**, `symbologies` at its top.
The server will print a label and the browser's camera will read it, and the two are
decided in different places. A label in a symbology the camera does not read never
decodes, which looks like a lighting problem rather than an error (ticket 26). So each
side declares its half, held to this list:

| side | constant | runner |
|---|---|---|
| what a label printer must print from | `accession.LABEL_SYMBOLOGIES` | `test_accession.py` |
| what a label reader must read | `ACCESSION_FORMATS` in `BarcodeScanner.tsx` | `accession.test.ts` |

**Both constants are read**: `labels.py` draws only the symbologies the first names and
refuses at import when its drawing table differs from it, and the desk's label reader
takes its formats from the second. So this guard holds a printer to a camera.

A label may print either, by label stock (owner, 2026-11-22), so the camera reads both.

## What each case pins

Dropping each guard in turn, derived from the two implementations as written:

| guard dropped | cases that catch it |
|---|---|
| the check digit test | `is-accession-refuses-a-single-digit-error`, `is-accession-refuses-an-adjacent-transposition`, `classify-refuses-a-mistyped-code` |
| the lead digit | `is-accession-refuses-another-lead-digit` |
| the exact length | `is-accession-refuses-eight-digits`, `is-accession-refuses-ten-digits` |
| server ASCII digits | `is-accession-refuses-arabic-indic-digits` |
| the strip before classifying | `classify-strips-a-wedges-newline`, `classify-strips-a-group-separator` |
| the pinned strip set, for either language's default | `classify-keeps-a-no-break-space`, and for `trim()` also `classify-strips-a-group-separator` and `classify-keeps-a-byte-order-mark` |
| the zero padding of the serial | `mint-the-first-row`, `mint-pads-the-row-id`, `mint-a-six-digit-id` |
| the card's check digit | `classify-refuses-a-mistyped-card` |
| the card's lead digit | `classify-refuses-a-card-with-another-lead-digit` |
| the card reading in classify | `classify-reads-an-issued-card`, `classify-reads-a-scanned-card` |
| an existing number's label shape, whatever its check | `existing-number-refuses-a-mistyped-label` |
| an existing number's card shape, whatever its check | `existing-number-refuses-a-mistyped-card` |
| an existing number's ISBN shape, whatever its check | `existing-number-refuses-a-mistyped-isbn-13`, `existing-number-refuses-a-mistyped-hyphenated-isbn-10` |
| the Bookland prefix in that ISBN shape | `existing-number-takes-thirteen-digits-outside-bookland` |
| a mistyped card's check digit | `is-mistyped-card-passes-an-issued-card` |
| a mistyped card's shape | `is-mistyped-card-passes-a-legacy-number`, `is-mistyped-card-passes-another-lead-digit`, `is-mistyped-card-passes-ten-digits` |
| the strip before a mistyped card | `is-mistyped-card-strips-a-wedges-newline` |
