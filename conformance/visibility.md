# Visibility conformance cases

`cases/visibility.json`, against `schema/visibility.schema.json`, run by
`backend/tests/conformance/test_visibility.py`.

[`README.md`](README.md) holds the directory's argument and the rules every domain
obeys. This file holds what is visibility's alone. The rule itself is
[`docs/data-model.md`](../docs/data-model.md), *The privacy rule*, and its code is
`models.visible_to`, `models.in_trash_for` and `backend/shelf.py`.

## What a case is

One book, one viewer, one view, and whether the viewer sees the book there. The
library every case runs in holds three accounts, `alice` and `bob`, two members, and
`admin`, an admin, and nothing else but the case's book.

| field | what |
|---|---|
| `id` | Lowercase and hyphens, unique in the file. It is what a failure is named after. |
| `mode` | `household` or `library`. |
| `viewer` | `kind` and, for a `member` or a `station`, the `account` looking or the account the station is joined for. A public reader and a Lectern name none. |
| `view` | `shelf` or `trash`. A public reader and a Lectern have no trash. |
| `book` | `added_by`, an account or null for no recorded adder; `private`; `trashed`; and `collection`, the access mark of the collection it is filed in, absent for none. |
| `expect` | Whether the book is in that view for that viewer. |
| `why` | Why the case is here. A measurement or a rule, never an opinion. |

**A case names no row and no table**: the accounts are names and the book is four
facts. Each runner builds them its own way, so the file stays the pure function the
README asks for while the Python runner answers it through a real query.

**The viewer kinds and what reads them**:

| kind | the rows it sees |
|---|---|
| `member` | public books on the shelf and the member's own private ones; in the trash, the same with the deleted test turned over. An admin is a member here. |
| `station` | its member's rule with every private book left out, on the shelf and in the trash |
| `public` | public books on the shelf, with no ownership arm at all |
| `lectern` | the public reader's rows, whoever is signed in |

**The doors are not in these cases.** Whether anything is served at all, the publish
switch for a public reader and library mode for a Lectern, is a route's question, and
the schema allows those two kinds in library mode alone so that no case reads as if
the rows answered it.

## Two implementations, one of them not yet written

**The TypeScript side runs none of these cases**, because the browser holds no
visibility rule: a private book is never sent, so there is nothing for a client to
hide. `frontend/tests/conformance/visibility.test.ts` validates the file against its
schema, as every domain's TypeScript runner does, and that is all it does. The
implementation this file is written for is a client that decides visibility without
a server, which is not built.

**Until then the two implementations are both Python**, and the runner asks both on
every case: the `Shelf` constructor the viewer kind maps to, and `visible_to` or
`in_trash_for` over a bare query. Where a viewer sees only public rows, the second is
asked for an id no account holds, which leaves the public rows exactly. A
disagreement between the two fails as a wrong answer does.

**For a member the two are not independent.** `Shelf.seen_by` and `Shelf.trashed_by`
compose `visible_to` and `in_trash_for` with the station narrowing and nothing else, so
a defect in the predicate moves both sides together and only the expectation catches
it; the pair catches what the Shelf adds. For a station, a public reader and a Lectern
the Shelf's reading is its own, and the pair is two readings of one rule.

## What each case pins

Dropping each guard in turn, measured by planting the defect in a copy and reading
which cases went red:

| guard dropped | cases that catch it |
|---|---|
| `visible_to`'s deleted test | `own-trashed-is-off-the-shelf`, `another-members-trashed-public-is-off-the-shelf`, and through the predicate side `the-public-does-not-see-a-trashed-book` and `a-lectern-does-not-see-a-trashed-book` |
| `visible_to`'s ownership arm | `own-private-is-on-the-shelf`, `library-mode-keeps-own-private-on-the-shelf`, `an-admin-sees-their-own-private` |
| `visible_to`'s privacy test | `another-members-private-is-absent`, `a-private-book-with-no-adder-is-seen-by-nobody`, `library-mode-hides-another-members-private`, `an-admin-does-not-see-a-members-private-in-a-household`, `a-reserved-collection-opens-no-private-book`, `a-station-does-not-see-another-members-private`, `the-public-does-not-see-a-private-book`, `a-lectern-does-not-see-a-private-book`, `an-admin-does-not-see-a-members-private-in-library-mode`, `an-open-collection-opens-no-private-book`, `a-station-leaves-out-its-members-own-private` |
| `in_trash_for`'s privacy test | `another-members-trashed-private-is-not-in-the-trash`, `an-admin-does-not-see-a-members-trashed-private`, `a-stations-trash-leaves-out-its-members-own-private` |
| `in_trash_for`'s deleted test turned over | `own-trashed-is-in-the-trash`, `own-trashed-private-is-in-the-trash`, `another-members-trashed-public-is-in-the-trash`, `a-book-on-the-shelf-is-not-in-the-trash`, `a-stations-trash-shows-a-trashed-public-book` |
| a joined station's narrowing | `a-station-leaves-out-its-members-own-private`, `a-stations-trash-leaves-out-its-members-own-private` |
| the public rule's privacy test | `the-public-does-not-see-a-private-book`, `a-lectern-does-not-see-a-private-book` |
| the public rule's deleted test | `the-public-does-not-see-a-trashed-book`, `a-lectern-does-not-see-a-trashed-book` |
| no admin arm on a member's shelf | `an-admin-does-not-see-a-members-private-in-a-household`, `an-admin-does-not-see-a-members-private-in-library-mode`, `a-private-book-with-no-adder-is-seen-by-nobody` |
| no mode reaching the shelf | `library-mode-hides-another-members-private`, `an-admin-does-not-see-a-members-private-in-library-mode`, `a-reserved-collection-opens-no-private-book`, `an-open-collection-opens-no-private-book` |
| no admin arm on the trash for books with no adder | `an-admin-does-not-see-a-trashed-private-book-with-no-adder` |

The last three rows are defects no current code has: an admin arm and a mode test
planted on `Shelf.seen_by`, and on `Shelf.trashed_by` an arm adding every trashed
book with no recorded adder, the set an admin may delete for good. The predicate
side does not move under any of them, so those cases fail as a disagreement between
the two implementations.
