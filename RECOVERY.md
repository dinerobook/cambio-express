# Recovery — Rebuilding the Render Stack

Use this when the `dinerobook` web service or `dinerobook-db` database on
Render has been deleted or is otherwise unreachable. The repo is the
source of truth; `render.yaml` declares the full stack and Render can
recreate it from scratch via Blueprint.

---

## Scenario A — Only the web service is gone, DB is intact

This is the easy case. Data is safe; recreate the service and it will
relink to the existing DB.

### Steps

1. Render Dashboard → **New +** → **Blueprint**.
2. Connect to `dinerobook/cambio-express`, branch `main`.
3. Render reads `render.yaml` and proposes:
   - web service `dinerobook`
   - database `dinerobook-db` (should say *"already exists, will link"*)
4. Click **Apply**.
5. Enter the `sync: false` secrets when Render prompts (see list below).
6. Wait 3–5 min for the first deploy. The app runs `alembic upgrade head`
   at boot; on an up-to-date database that does nothing.
7. The service answers at `https://dinerobook.onrender.com`; once the
   custom domain is attached again, at `https://www.dinerobook.com`.
8. A Blueprint also creates the two crons. They were suspended by hand
   (as of 2026-12-21): suspend them again unless the owner wants them on.
9. **Bring back `CHECK_PII_KEY` and `SECRET_KEY`.** Render makes new ones
   for a new service. With a new `CHECK_PII_KEY` the saved SSN / ITIN
   values cannot be read; with a new `SECRET_KEY` everyone signs in again.

### Post-deploy verification

- Log in as `superadmin` and confirm stores/users are present (proves
  the DB relink worked).
- Stripe webhook endpoint: it should be
  `https://www.dinerobook.com/webhooks/stripe` (with `www`; a redirect
  counts as a failed delivery). If the signing secret rotated, update `STRIPE_WEBHOOK_SECRET` in Render env.
- Custom domain: if one was attached to the old service, re-add it under
  **Settings → Custom Domains** and confirm DNS still points at
  `dinerobook.onrender.com`.

---

## Scenario B — Database is also gone

**Do not create a fresh empty `dinerobook-db` first.** Recover or restore
before running the Blueprint, otherwise the app boots against an empty
schema and seeds a fresh superadmin on top of nothing.

### Recovery path, in order of preference

1. **Render backup** — the database is on a paid plan (`starter`); restore
   the most recent backup Render offers into a new DB named
   `dinerobook-db`.
2. **Render "recently deleted"** — check the dashboard, or ask Render
   support, as soon as possible.
3. **Local `pg_dump`** — if neither of the above works, restore from the
   newest `cambio-backup-*.sql` or equivalent dump you've kept offline:
   ```bash
   psql "$DINERO_URL" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
   psql "$DINERO_URL" < cambio-backup-YYYY-MM-DD-HHMM.sql
   ```

Only after the DB is restored, run Scenario A's Blueprint steps.

---

## Secrets that must be re-entered

`render.yaml` marks these `sync: false` — Render prompts for them on
Blueprint apply and does not read them from the repo. Have them ready:

| Key | Where to find it |
|---|---|
| `STRIPE_SECRET_KEY` | Stripe → Developers → API keys |
| `STRIPE_PUBLISHABLE_KEY` | Same page (`pk_…`); bank connections need it |
| `STRIPE_WEBHOOK_SECRET` | Stripe → Developers → Webhooks → endpoint → Signing secret |
| `STRIPE_BASIC_PRICE_ID` | Stripe → Products → Basic → Pricing |
| `STRIPE_PRO_PRICE_ID` | Stripe → Products → Pro → Pricing |
| `STRIPE_BASIC_YEARLY_PRICE_ID`, `STRIPE_PRO_YEARLY_PRICE_ID` | Same Stripe products, yearly price |
| `SMTP_HOST` | e.g. `smtp.gmail.com` |
| `SMTP_USER` | mailbox login |
| `SMTP_PASS` | app password (Gmail: 16-char app password, not the login password) |
| `SMTP_FROM` | from-address shown on password-reset emails |

`SUPERADMIN_PASSWORD` has a first-boot value in `render.yaml` that anyone
can read. It matters only when the database has no superadmin: then set a
strong one in the dashboard before the first deploy.

---

## What NOT to do

- ❌ Do not hand-create a web service outside the Blueprint flow. It
  will drift from `render.yaml` and future deploys won't be reproducible.
- ❌ Do not rename the service or database. `render.yaml`'s
  `fromDatabase: name: dinerobook-db` assumes those exact names.
- ❌ Do not point the new service at the decommissioned `cambio-db` (see
  CLAUDE.md — decommissioned, do not reference).
- ❌ Do not skip restoring the DB before first boot; empty-schema boots
  seed a fresh superadmin on top of nothing.
