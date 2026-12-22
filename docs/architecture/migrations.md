# Database migrations workflow

> Last updated: 2026-12-21
> The binding rules are in [`alembic/CLAUDE.md`](../../alembic/CLAUDE.md);
> this page is the how-to. Background:
> [ADR-004](ADR-004-alembic-adoption.md).

Alembic is the only thing that changes the schema. `init_db()` runs
`alembic upgrade head` every time the app boots, so a merged revision is
applied by the next deploy. There is no `db.create_all()`, no
`_ADDED_COLUMNS` list and no separate pre-deploy step.

## Making a change

1. Change the model in `api/Modules/<Module>/Models/`.
2. Generate a revision against a **scratch** database, never one you
   care about:
   ```bash
   export DATABASE_URL=sqlite:///scratch.db
   alembic upgrade head
   alembic revision --autogenerate -m "add foo.bar"
   ```
3. Read and edit every line of the file. Autogenerate misses backfills,
   index renames and SQLite batch-mode quirks.
4. New columns are nullable or have a server default. Check that the
   column or table is missing before adding it, so a replay is harmless.
5. Write names out in full. A migration never imports application code.
6. A new table takes its area prefix (`MODULE_PREFIX`,
   `api/Core/Schema.py`); run `python -m scripts.dump_schema_doc` and
   commit `docs/SCHEMA.md`. A per-store table also joins
   `_STORE_OWNED_MODELS`.
7. Run `alembic upgrade head` and the tests.

## One head, always

Two branches that each add a revision on the same parent both pass CI,
and leave two heads once both are merged. The app then refuses to boot
and the live site answers 502 (it happened on 2026-12-18, fixed in
#1167). So before merging a branch with a revision:

1. merge `origin/main` into it;
2. run `alembic heads`. If it lists two, set your revision's
   `down_revision` to the other one, or join them with
   `alembic merge -m "join heads" <rev-a> <rev-b>`.

`tests/Core/test_alembic_single_head.py` catches it only once both
revisions are on the same branch.

## Backfills and drops

- Fill a new column in its own revision after the one that adds it.
- Never drop a column from a running database in the same step that
  stops using it: stop using it, deploy, copy what matters, drop later.
- A data fix that takes minutes on a big table belongs in a script under
  `scripts/`, not in a revision: the app does not serve until the
  upgrade finishes.

## Rolling back

Go forward: ship a PR that reverts the code and **keeps the migration
file**. Additive migrations mean the reverted code runs on the newer
schema. Never delete a revision that has reached production, and never
redeploy a commit from before it: that code does not know the revision
in the database, and `upgrade head` at boot stops at "Can't locate
revision". `alembic downgrade -1` is for your own computer.

## Postgres and SQLite

Production is Postgres; the tests use SQLite, where `ALTER TABLE` is
limited (`alembic/env.py` turns on batch mode). If a revision needs to
differ, branch on `op.get_context().dialect.name`. For anything that
depends on foreign keys or locking, try it on Postgres
(`docker compose up -d`).
