"""A library forks a seeded catalogue, types its own, and keeps a history of both.

Revision ID: 6fb3d106f322
Revises: fa51feae1ebc
Create Date: 2026-11-25

**`catalogue_targets` gains a second kind of row.** A typed row (`is_seeded =
0`, key `added_` plus eight lower hex) is a catalogue an admin added; its
address is read off the row at runtime and rides the typed door. Three columns
serve it: `label` and `added_at`, NULL exactly on a seeded row, and `enabled`,
always true on a seeded row (owner, Q218: a restored typed row arrives off).
`ck_catalogue_targets_kind` couples the key to `is_seeded`, and
`ck_catalogue_targets_typed` holds what a typed row may be. `models.py` gives
the reasons at each constraint.

**`catalogue_target_forks`** is a library's edit of one seeded source, an
overlay with no address column (owner, Q213 and Q214). **`catalogue_roster_events`**
is the append only history of every source configuration change (owner, Q215).

**What this does to existing rows.** No writer has ever cleared `is_seeded` or
written an `added_` key, but an archive could have done either, and the kind
rule would then refuse the table rebuild. So the upgrade first sets
`is_seeded` on every row and deletes any `added_` key, then installs the rules.
`enabled` arrives true by its server default, which is what a seeded row holds.

Downgrade deletes every typed row first, because the narrower table has no
label to hold and no rule telling the two kinds apart, then drops both tables,
the two rules and the three columns.

**Every literal written out here, never imported**: a revision must keep
installing what it installed, whatever the application's code becomes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from dialect import AddedRule, DialectSQL

revision: str = "6fb3d106f322"
down_revision: str | Sequence[str] | None = "fa51feae1ebc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The two rules this revision adds to `catalogue_targets`.
_ADDED: tuple[AddedRule, ...] = (
    AddedRule(
        "catalogue_targets",
        "ck_catalogue_targets_kind",
        "instr(source, char(0)) = 0 AND length(source) BETWEEN 1 AND 32 "
        "AND source NOT GLOB '*[^a-z0-9_-]*' AND CASE "
        "WHEN is_seeded = 1 THEN source NOT GLOB 'added_*' "
        "AND label IS NULL AND added_at IS NULL AND enabled = 1 "
        "WHEN is_seeded = 0 THEN source GLOB "
        "'added_[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]' "
        "AND label IS NOT NULL AND added_at IS NOT NULL "
        "ELSE 0 END",
        "length(source) BETWEEN 1 AND 32 AND (source COLLATE \"C\") !~ '[^a-z0-9_-]' AND CASE "
        "WHEN is_seeded THEN (source COLLATE \"C\") !~ '^added_' "
        "AND label IS NULL AND added_at IS NULL AND enabled "
        "WHEN NOT is_seeded THEN (source COLLATE \"C\") ~ '^added_[0-9a-f]{8}$' "
        "AND label IS NOT NULL AND added_at IS NOT NULL "
        "ELSE false END",
    ),
    AddedRule(
        "catalogue_targets",
        "ck_catalogue_targets_typed",
        "instr(record_schema, char(0)) = 0 AND instr(label, char(0)) = 0 AND CASE "
        "WHEN is_seeded = 0 THEN transport <> 'bespoke' "
        "AND answers_lookup = 1 AND answers_search = 0 AND metered = 0 "
        "AND needs_key = 0 AND requires_isbn_claim = 1 "
        "AND reads_author_identifiers = 0 AND timeout_seconds IS NOT NULL "
        "AND lookup_records BETWEEN 1 AND 5 AND title_index = '' "
        "AND title_query_shape IS NULL AND search_multiplier = 0 AND search_cap = 0 "
        "AND record_schema NOT GLOB '*[^A-Za-z0-9._-]*' "
        "AND length(CAST(record_schema AS BLOB)) <= 32 "
        "AND length(label) BETWEEN 1 AND 80 "
        "AND length(CAST(label AS BLOB)) <= 320 "
        "ELSE 1 END",
        "CASE "
        "WHEN NOT is_seeded THEN transport <> 'bespoke' "
        "AND answers_lookup AND NOT answers_search AND NOT metered "
        "AND NOT needs_key AND requires_isbn_claim "
        "AND NOT reads_author_identifiers AND timeout_seconds IS NOT NULL "
        "AND lookup_records BETWEEN 1 AND 5 AND title_index = '' "
        "AND title_query_shape IS NULL AND search_multiplier = 0 AND search_cap = 0 "
        "AND (record_schema COLLATE \"C\") !~ '[^A-Za-z0-9._-]' "
        "AND octet_length(record_schema) <= 32 "
        "AND length(label) BETWEEN 1 AND 80 "
        "AND octet_length(label) <= 320 "
        "ELSE true END",
    ),
)

_TARGETS = sa.table(
    "catalogue_targets",
    sa.column("source", sa.String()),
    sa.column("is_seeded", sa.Boolean()),
)

#: A typed key's first six characters. `substr` rather than `LIKE`, because
#: `_` is a `LIKE` wildcard and the escape is spelled differently per engine.
_TYPED_PREFIX = sa.func.substr(_TARGETS.c.source, 1, 6) == "added_"


def upgrade() -> None:
    op.execute(sa.delete(_TARGETS).where(_TYPED_PREFIX))
    op.execute(sa.update(_TARGETS).values(is_seeded=True))
    # One batch, so SQLite rebuilds the table once. Batch mode reflects every
    # other rule and index, for the reason `d5e1b93a7c62` records.
    with op.batch_alter_table("catalogue_targets") as batch:
        batch.add_column(sa.Column("label", sa.String(80), nullable=True))
        batch.add_column(sa.Column("added_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("enabled", sa.Boolean(), nullable=False, server_default="1"))
        for added in _ADDED:
            batch.create_check_constraint(
                added.constraint, DialectSQL(sqlite=added.sqlite, postgresql=added.postgresql)
            )
    op.create_table(
        "catalogue_target_forks",
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("timeout_seconds", sa.Float(), nullable=False),
        sa.Column("forked_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("source"),
        sa.CheckConstraint(
            "timeout_seconds IS NULL OR (timeout_seconds > 0 AND timeout_seconds <= 10.0)",
            name="ck_catalogue_target_forks_timeout",
        ),
        sa.CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(source) BETWEEN 1 AND 32 AND instr(source, char(0)) = 0 "
                    "AND source NOT GLOB '*[^a-z0-9_-]*'"
                ),
                postgresql="length(source) BETWEEN 1 AND 32 AND (source COLLATE \"C\") !~ '[^a-z0-9_-]'",
            ),
            name="ck_catalogue_target_forks_source",
        ),
    )
    op.create_table(
        "catalogue_roster_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("changed_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_name", sa.String(50), nullable=False),
        sa.Column("action", sa.String(20), nullable=True),
        sa.Column("subject", sa.String(32), nullable=True),
        sa.Column("before_json", sa.Text(), nullable=True),
        sa.Column("after_json", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(before_json, char(0)) = 0 "
                    "AND length(CAST(before_json AS BLOB)) <= 8192 "
                    "AND instr(after_json, char(0)) = 0 "
                    "AND length(CAST(after_json AS BLOB)) <= 8192"
                ),
                postgresql="octet_length(before_json) <= 8192 AND octet_length(after_json) <= 8192",
            ),
            name="ck_catalogue_roster_events_snapshots",
        ),
        sa.CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(actor_name, char(0)) = 0 "
                    "AND length(actor_name) BETWEEN 1 AND 50 "
                    "AND length(CAST(actor_name AS BLOB)) <= 200 "
                    "AND instr(subject, char(0)) = 0 AND length(subject) BETWEEN 1 AND 32 "
                    "AND subject NOT GLOB '*[^a-z0-9_-]*'"
                ),
                postgresql=(
                    "length(actor_name) BETWEEN 1 AND 50 "
                    "AND octet_length(actor_name) <= 200 "
                    "AND length(subject) BETWEEN 1 AND 32 AND (subject COLLATE \"C\") !~ '[^a-z0-9_-]'"
                ),
            ),
            name="ck_catalogue_roster_events_names",
        ),
    )


def downgrade() -> None:
    op.drop_table("catalogue_roster_events")
    op.drop_table("catalogue_target_forks")
    op.execute(sa.delete(_TARGETS).where(_TARGETS.c.is_seeded.is_(False)))
    with op.batch_alter_table("catalogue_targets") as batch:
        for added in _ADDED:
            batch.drop_constraint(added.constraint, type_="check")
        batch.drop_column("enabled")
        batch.drop_column("added_at")
        batch.drop_column("label")
